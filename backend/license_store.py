"""Transactional stores + TxLicenseWebhook for license_webhook (Python).

Same schema and semantics as stores.mjs / async.mjs, so a SQLite file or Postgres database written by the
Node version is readable here and vice versa. Standard library only; Postgres takes an injected psycopg2 pool.

Why this exists: license_webhook.LicenseWebhook keeps state in one JSON file, which is lost on ephemeral
disks and can race across worker processes. These stores make the event claim, the key issue and the outbox
write ONE transaction: exactly-once under concurrency, and a failure rolls everything back so Stripe's retry works.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Callable, Optional

from license_webhook import _mask_email, generate_key, hash_key, verify_stripe_signature

_LIC_COLS = ("tier", "status", "created", "customer", "subscription", "email_masked", "session", "revoked", "reason")

SCHEMA = """
CREATE TABLE IF NOT EXISTS license_events (id TEXT PRIMARY KEY, type TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS licenses (
  hash TEXT PRIMARY KEY, tier TEXT NOT NULL, status TEXT NOT NULL, created TEXT NOT NULL,
  customer TEXT, subscription TEXT, email_masked TEXT, session TEXT, revoked TEXT, reason TEXT);
CREATE INDEX IF NOT EXISTS licenses_subscription ON licenses(subscription);
CREATE INDEX IF NOT EXISTS licenses_customer ON licenses(customer);
CREATE TABLE IF NOT EXISTS license_outbox (
  hash TEXT PRIMARY KEY, tier TEXT NOT NULL, status TEXT NOT NULL, key TEXT, email TEXT,
  created TEXT, delivered_at TEXT, approver TEXT);
"""


def _lic(values):
    if values is None:
        return None
    return {c: v for c, v in zip(_LIC_COLS, values) if v is not None}


def _iso(ms: int) -> str:
    # Matches JS Date.toISOString(): millisecond precision with a trailing Z.
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class _SqlTx:
    """Shared logic; subclasses set the placeholder style and execute helpers."""
    ph = "?"

    def _x(self, sql, params=()):
        raise NotImplementedError

    def _one(self, sql, params=()):
        raise NotImplementedError

    def _all(self, sql, params=()):
        raise NotImplementedError

    def claim_event(self, event_id, etype, at) -> bool:
        return self._x(self._claim_sql, (event_id, etype, at)) == 1

    def put_license(self, h, l):
        p = self.ph
        self._x(self._upsert_license_sql,
                (h, l["tier"], l["status"], l["created"], l.get("customer"), l.get("subscription"),
                 l.get("email_masked"), l.get("session"), l.get("revoked"), l.get("reason")))

    def get_license(self, h):
        return _lic(self._one(f"SELECT {','.join(_LIC_COLS)} FROM licenses WHERE hash={self.ph}", (h,)))

    def revoke_matching(self, subscription, customer, reason, at) -> int:
        p = self.ph
        return self._x(
            f"UPDATE licenses SET status='revoked', revoked={p}, reason={p} WHERE status='active' "
            f"AND ((subscription IS NOT NULL AND subscription={p}) OR (customer IS NOT NULL AND customer={p}))",
            (at, reason, subscription, customer))

    def put_outbox(self, h, e):
        self._x(self._upsert_outbox_sql,
                (h, e["tier"], e["status"], e.get("key"), e.get("email"), e.get("created"), e.get("delivered_at"), e.get("approver")))

    def list_pending(self):
        rows = self._all("SELECT hash,tier,email,key FROM license_outbox WHERE status='pending_delivery'")
        return [{"hash": r[0], "tier": r[1], "email": r[2], "key": r[3]} for r in rows]

    def mark_delivered(self, h, approver, at):
        p = self.ph
        n = self._x(f"UPDATE license_outbox SET status='delivered', key=NULL, email=NULL, delivered_at={p}, approver={p} WHERE hash={p}",
                    (at, approver, h))
        if n == 0:
            raise KeyError("unknown outbox entry")


class _SqliteTx(_SqlTx):
    ph = "?"
    _claim_sql = "INSERT OR IGNORE INTO license_events(id,type,at) VALUES(?,?,?)"
    _upsert_license_sql = ("INSERT OR REPLACE INTO licenses(hash,tier,status,created,customer,subscription,email_masked,session,revoked,reason) "
                           "VALUES(?,?,?,?,?,?,?,?,?,?)")
    _upsert_outbox_sql = ("INSERT OR REPLACE INTO license_outbox(hash,tier,status,key,email,created,delivered_at,approver) "
                          "VALUES(?,?,?,?,?,?,?,?)")

    def __init__(self, conn):
        self.c = conn

    def _x(self, sql, params=()):
        return self.c.execute(sql, params).rowcount

    def _one(self, sql, params=()):
        return self.c.execute(sql, params).fetchone()

    def _all(self, sql, params=()):
        return self.c.execute(sql, params).fetchall()


class SqliteStore:
    """SQLite (stdlib). Durable with a persistent disk; multi-process safe via BEGIN IMMEDIATE + busy timeout.
    Not for ephemeral/serverless disks (use PostgresStore there)."""

    def __init__(self, path: str = ":memory:"):
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=5)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA busy_timeout=5000")
        for stmt in [s.strip() for s in SCHEMA.split(";") if s.strip()]:
            self._conn.execute(stmt)
        if path != ":memory:":
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
        self._lock = threading.RLock()

    @contextmanager
    def transaction(self):
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield _SqliteTx(self._conn)
                self._conn.execute("COMMIT")
            except BaseException:
                try:
                    self._conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise

    def close(self):
        self._conn.close()


class _PgTx(_SqlTx):
    ph = "%s"
    _claim_sql = "INSERT INTO license_events(id,type,at) VALUES(%s,%s,%s) ON CONFLICT (id) DO NOTHING"
    _upsert_license_sql = (
        "INSERT INTO licenses(hash,tier,status,created,customer,subscription,email_masked,session,revoked,reason) "
        "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (hash) DO UPDATE SET tier=EXCLUDED.tier,status=EXCLUDED.status,"
        "created=EXCLUDED.created,customer=EXCLUDED.customer,subscription=EXCLUDED.subscription,email_masked=EXCLUDED.email_masked,"
        "session=EXCLUDED.session,revoked=EXCLUDED.revoked,reason=EXCLUDED.reason")
    _upsert_outbox_sql = (
        "INSERT INTO license_outbox(hash,tier,status,key,email,created,delivered_at,approver) VALUES(%s,%s,%s,%s,%s,%s,%s,%s) "
        "ON CONFLICT (hash) DO UPDATE SET tier=EXCLUDED.tier,status=EXCLUDED.status,key=EXCLUDED.key,email=EXCLUDED.email,"
        "created=EXCLUDED.created,delivered_at=EXCLUDED.delivered_at,approver=EXCLUDED.approver")

    def __init__(self, cur):
        self.cur = cur

    def _x(self, sql, params=()):
        self.cur.execute(sql, params)
        return self.cur.rowcount

    def _one(self, sql, params=()):
        self.cur.execute(sql, params)
        return self.cur.fetchone()

    def _all(self, sql, params=()):
        self.cur.execute(sql, params)
        return self.cur.fetchall()


class PostgresStore:
    """Postgres via an injected psycopg2 pool (e.g. psycopg2.pool.ThreadedConnectionPool). Right for serverless/multi-instance.
    Blocks (instead of raising PoolError) when all pooled connections are busy. Call ensure_schema() once."""

    def __init__(self, pool, max_concurrency: Optional[int] = None):
        if not (hasattr(pool, "getconn") and hasattr(pool, "putconn")):
            raise ValueError("pool with getconn()/putconn() required")
        self.pool = pool
        self._sem = threading.BoundedSemaphore(max_concurrency or getattr(pool, "maxconn", 5))

    def ensure_schema(self):
        with self.transaction() as tx:
            tx.cur.execute(SCHEMA)

    @contextmanager
    def transaction(self):
        with self._sem:
            conn = self.pool.getconn()
            try:
                conn.autocommit = False
                cur = conn.cursor()
                try:
                    yield _PgTx(cur)
                finally:
                    cur.close()
                conn.commit()
            except BaseException:
                try:
                    conn.rollback()
                except Exception:
                    pass
                raise
            finally:
                self.pool.putconn(conn)


class TxLicenseWebhook:
    """handle(raw_body, signature_header) -> (status, body). Same behavior as LicenseWebhook, but over a transactional store."""

    def __init__(self, secret, price_tiers, store, audit: Optional[Callable] = None, now: Optional[Callable[[], int]] = None):
        if store is None or not hasattr(store, "transaction"):
            raise ValueError("store with transaction() required")
        self.secret = secret
        self.price_tiers = dict(price_tiers or {})
        self.store = store
        self.audit = audit or (lambda rec: None)
        self.now = now or (lambda: int(time.time() * 1000))

    def handle(self, raw_body, signature_header):
        v = verify_stripe_signature(raw_body, signature_header, self.secret, now_ms=self.now())
        if not v["ok"]:
            self.audit({"type": "webhook_rejected", "reason": v["reason"]})
            return 400, {"error": v["reason"]}
        try:
            text = raw_body.decode() if isinstance(raw_body, (bytes, bytearray)) else raw_body
            event = json.loads(text)
        except (ValueError, UnicodeDecodeError):
            return 400, {"error": "invalid_json"}
        if not isinstance(event, dict) or not isinstance(event.get("id"), str) or not isinstance(event.get("type"), str):
            return 400, {"error": "invalid_event"}

        obj = (event.get("data") or {}).get("object") or {}
        et = event["type"]
        at = _iso(self.now())
        with self.store.transaction() as tx:
            # Claim first: any exception below rolls the whole transaction back so Stripe's retry can succeed.
            if not tx.claim_event(event["id"], et, at):
                return 200, {"received": True, "duplicate": True}
            result: dict = {"handled": False}
            if et == "checkout.session.completed":
                paid = obj.get("payment_status") in ("paid", "no_payment_required")
                price_id = (obj.get("metadata") or {}).get("price_id") or obj.get("price_id")
                tier = self.price_tiers.get(price_id) if price_id else None  # tier ONLY from the server-side map
                if not paid:
                    result = {"handled": False, "reason": "not_paid"}
                elif not tier:
                    result = {"handled": False, "reason": "unknown_price"}
                else:
                    key = generate_key(tier)
                    h = hash_key(key)
                    email = (obj.get("customer_details") or {}).get("email")
                    tx.put_license(h, {"tier": tier, "status": "active", "created": at, "customer": obj.get("customer"),
                                       "subscription": obj.get("subscription"), "email_masked": _mask_email(email), "session": obj.get("id")})
                    tx.put_outbox(h, {"key": key, "tier": tier, "email": email, "status": "pending_delivery", "created": at})
                    result = {"handled": True, "action": "issued", "tier": tier}
            elif et in ("customer.subscription.deleted", "invoice.payment_failed", "charge.refunded"):
                n = tx.revoke_matching(obj.get("subscription") or obj.get("id"), obj.get("customer"), et, at)
                result = {"handled": n > 0, "action": "revoked", "count": n}
        self.audit({"type": "webhook_processed", "event": event["id"], "event_type": et,
                    "result": {k: result.get(k) for k in ("handled", "action", "reason", "tier")}})
        return 200, {"received": True, "handled": result["handled"]}

    def validate(self, key):
        if not key or not isinstance(key, str):
            return {"valid": False}
        with self.store.transaction() as tx:
            lic = tx.get_license(hash_key(key))
        return {"valid": True, "tier": lic["tier"]} if lic and lic.get("status") == "active" else {"valid": False}

    def pending_deliveries(self):
        with self.store.transaction() as tx:
            return tx.list_pending()

    def mark_delivered(self, key_hash, approver):
        if not approver or not isinstance(approver, str):
            raise ValueError("approver required")
        with self.store.transaction() as tx:
            tx.mark_delivered(key_hash, approver, _iso(self.now()))
        self.audit({"type": "key_delivered", "hash": key_hash, "approver": approver})
        return True


def store_from_env(env=None):
    """Fail closed: raises if nothing is configured (callers should answer 503/deny, never allow).
    LICENSE_DATABASE_URL=postgres://...  -> PostgresStore (needs psycopg2; for serverless/multi-instance)
    LICENSE_DB=/data/licenses.sqlite     -> SqliteStore   (persistent disk only)"""
    env = os.environ if env is None else env
    url = env.get("LICENSE_DATABASE_URL")
    if url:
        try:
            from psycopg2.pool import ThreadedConnectionPool
        except ImportError as e:  # pragma: no cover
            raise RuntimeError('LICENSE_DATABASE_URL is set but "psycopg2" is not installed') from e
        store = PostgresStore(ThreadedConnectionPool(1, int(env.get("LICENSE_DB_POOL_MAX", "5")), url))
        store.ensure_schema()
        return store
    path = env.get("LICENSE_DB")
    if not path:
        raise RuntimeError("license store not configured: set LICENSE_DATABASE_URL (Postgres) or LICENSE_DB (sqlite path)")
    if path.endswith(".json"):
        raise RuntimeError("LICENSE_DB must be a .sqlite path for the transactional store; import the old JSON with migrate_from_legacy_json()")
    return SqliteStore(path)


def migrate_from_legacy_json(file, store):
    """Import a legacy JSON DB (license_webhook.JsonStore format) into any store. Idempotent; existing keys stay valid."""
    try:
        with open(file, "r", encoding="utf8") as f:
            db = json.load(f)
    except FileNotFoundError:
        return {"licenses": 0, "outbox": 0, "events": 0}
    c = {"licenses": 0, "outbox": 0, "events": 0}
    now = _iso(int(time.time() * 1000))
    with store.transaction() as tx:
        for i, e in (db.get("events") or {}).items():
            tx.claim_event(i, e.get("type", "unknown"), e.get("at", now)); c["events"] += 1
        for h, l in (db.get("licenses") or {}).items():
            tx.put_license(h, l); c["licenses"] += 1
        for h, o in (db.get("outbox") or {}).items():
            tx.put_outbox(h, o); c["outbox"] += 1
    return c
