"""license_webhook: verified Stripe webhook -> license key issuance (Python port).

Same semantics and the same JSON store format as index.mjs, so a DB file is
interchangeable between the Node and Python versions. Standard library only.
It never sends email and never calls Stripe; it verifies, records and queues
keys for a human-approved delivery step.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import tempfile
import threading
import time
from datetime import datetime, timezone
from typing import Callable, Optional

TOLERANCE_SECONDS = 300
_HEX64 = re.compile(r"^[0-9a-f]{64}$", re.IGNORECASE)


def verify_stripe_signature(raw_body, header, secret, now_ms=None, tolerance=TOLERANCE_SECONDS):
    """Verify a Stripe-Signature header against the RAW request body (bytes or str)."""
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    if not secret:
        return {"ok": False, "reason": "no_secret_configured"}
    if not isinstance(raw_body, (bytes, bytearray, str)):
        return {"ok": False, "reason": "body_must_be_raw"}  # e.g. an already-parsed dict
    if not header:
        return {"ok": False, "reason": "missing_header"}
    body = raw_body.encode() if isinstance(raw_body, str) else bytes(raw_body)
    t = None
    v1 = []
    for kv in str(header).split(","):
        i = kv.find("=")
        if i < 1:
            continue
        k, v = kv[:i].strip(), kv[i + 1:].strip()
        if k == "v1":
            v1.append(v)
        elif k == "t":
            t = v
    try:
        t_num = int(t)
    except (TypeError, ValueError):
        return {"ok": False, "reason": "malformed_header"}
    if not v1:
        return {"ok": False, "reason": "malformed_header"}
    if abs(now_ms / 1000 - t_num) > tolerance:
        return {"ok": False, "reason": "timestamp_outside_tolerance"}
    expected = hmac.new(secret.encode(), f"{t_num}.".encode() + body, hashlib.sha256).digest()
    for sig in v1:
        if not _HEX64.match(sig):
            continue
        if hmac.compare_digest(bytes.fromhex(sig), expected):
            return {"ok": True}
    return {"ok": False, "reason": "signature_mismatch"}


def hash_key(key: str) -> str:
    return hashlib.sha256(str(key).encode()).hexdigest()


def generate_key(tier: str) -> str:
    rand = base64.urlsafe_b64encode(secrets.token_bytes(18)).decode().rstrip("=")
    return f"FZ-{str(tier).upper()}-{rand}"


class JsonStore:
    """Atomic JSON file store (single process; guarded by a lock)."""

    def __init__(self, file: str):
        self.file = file
        self._lock = threading.RLock()
        os.makedirs(os.path.dirname(os.path.abspath(file)), exist_ok=True)

    def read(self) -> dict:
        with self._lock:
            try:
                with open(self.file, "r", encoding="utf8") as f:
                    return json.load(f)
            except FileNotFoundError:
                return {"events": {}, "licenses": {}, "outbox": {}}

    def write(self, data: dict) -> None:
        with self._lock:
            d = os.path.dirname(os.path.abspath(self.file))
            fd, tmp = tempfile.mkstemp(dir=d, suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf8") as f:
                    json.dump(data, f, indent=2)
                os.chmod(tmp, 0o600)
                os.replace(tmp, self.file)
            except BaseException:
                if os.path.exists(tmp):
                    os.unlink(tmp)
                raise


def _mask_email(e):
    if not e or "@" not in e:
        return None
    u, d = e.split("@", 1)
    return f"{u[:1]}***@{d}"


def _iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat().replace("+00:00", "Z")


class LicenseWebhook:
    """handle(raw_body, signature_header) -> (status, body_dict).

    price_tiers: {"price_xxx": "pro"}. Unknown prices are ignored, never guessed.
    The tier comes ONLY from this server-side map, never from client metadata.
    """

    def __init__(self, secret, price_tiers, store: JsonStore, audit: Optional[Callable] = None,
                 now: Optional[Callable[[], int]] = None):
        if store is None:
            raise ValueError("store required")
        self.secret = secret
        self.price_tiers = dict(price_tiers or {})
        self.store = store
        self.audit = audit or (lambda rec: None)
        self.now = now or (lambda: int(time.time() * 1000))
        self._lock = threading.RLock()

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

        with self._lock:
            db = self.store.read()
            for k in ("events", "licenses", "outbox"):
                db.setdefault(k, {})
            if event["id"] in db["events"]:
                return 200, {"received": True, "duplicate": True}

            obj = (event.get("data") or {}).get("object") or {}
            result: dict = {"handled": False}
            et = event["type"]
            now = self.now()

            if et == "checkout.session.completed":
                paid = obj.get("payment_status") in ("paid", "no_payment_required")
                meta = obj.get("metadata") or {}
                price_id = meta.get("price_id") or obj.get("price_id")
                tier = self.price_tiers.get(price_id) if price_id else None
                if not paid:
                    result = {"handled": False, "reason": "not_paid"}
                elif not tier:
                    result = {"handled": False, "reason": "unknown_price"}
                else:
                    key = generate_key(tier)
                    h = hash_key(key)
                    email = (obj.get("customer_details") or {}).get("email")
                    db["licenses"][h] = {
                        "tier": tier, "status": "active", "created": _iso(now),
                        "customer": obj.get("customer"), "subscription": obj.get("subscription"),
                        "email_masked": _mask_email(email), "session": obj.get("id"),
                    }
                    # Plaintext key lives here only until a human marks it delivered.
                    db["outbox"][h] = {"key": key, "tier": tier, "email": email,
                                       "status": "pending_delivery", "created": _iso(now)}
                    result = {"handled": True, "action": "issued", "tier": tier, "hash": h}
            elif et in ("customer.subscription.deleted", "invoice.payment_failed", "charge.refunded"):
                ref = obj.get("subscription") or obj.get("id")
                customer = obj.get("customer")
                n = 0
                for lic in db["licenses"].values():
                    match = (lic.get("subscription") and lic.get("subscription") == ref) or \
                            (customer and lic.get("customer") == customer)
                    if match and lic.get("status") == "active":
                        lic["status"] = "revoked"
                        lic["revoked"] = _iso(now)
                        lic["reason"] = et
                        n += 1
                result = {"handled": n > 0, "action": "revoked", "count": n}

            db["events"][event["id"]] = {"type": et, "at": _iso(now)}
            self.store.write(db)

        self.audit({"type": "webhook_processed", "event": event["id"], "event_type": et,
                    "result": {k: result.get(k) for k in ("handled", "action", "reason", "tier")}})
        return 200, {"received": True, "handled": result["handled"]}

    def validate(self, key):
        """Validate a customer-presented key. Returns {'valid': bool, 'tier': str?}."""
        if not key or not isinstance(key, str):
            return {"valid": False}
        lic = self.store.read().get("licenses", {}).get(hash_key(key))
        if not lic or lic.get("status") != "active":
            return {"valid": False}
        return {"valid": True, "tier": lic["tier"]}

    def pending_deliveries(self):
        """Owner action. Returns plaintext keys: protect the output."""
        outbox = self.store.read().get("outbox", {})
        return [{"hash": h, "tier": o["tier"], "email": o.get("email"), "key": o["key"]}
                for h, o in outbox.items() if o.get("status") == "pending_delivery"]

    def mark_delivered(self, key_hash, approver):
        if not approver or not isinstance(approver, str):
            raise ValueError("approver required")
        with self._lock:
            db = self.store.read()
            o = db.get("outbox", {}).get(key_hash)
            if not o:
                raise KeyError("unknown outbox entry")
            db["outbox"][key_hash] = {"tier": o["tier"], "status": "delivered",
                                      "delivered_at": _iso(self.now()), "approver": approver}
            self.store.write(db)
        self.audit({"type": "key_delivered", "hash": key_hash, "approver": approver})
        return True
