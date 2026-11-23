"""Glue between the vendored license_store module and this app.

Verifies Stripe webhooks, issues hash-only license keys in ONE transaction with the
event claim (exactly-once, even under concurrent deliveries), and queues plaintext for
HUMAN-approved delivery. Never sends email and never calls Stripe.

The store API is synchronous: async routes must call it via run_in_threadpool.
FAIL CLOSED: if no store is configured, get_lw() raises LicenseNotConfigured; the
webhook route answers 503 and issued keys are denied (env keys still work).
"""
import os
import threading

from guardrails import audit
from license_store import TxLicenseWebhook, store_from_env

# Price -> tier names are the existing TIERS keys (Free has no paid price).
PRICE_ENV = {"STRIPE_PRICE_CREATOR": "creator", "STRIPE_PRICE_STUDIO": "studio"}

_lock = threading.Lock()
_lw = None


class LicenseNotConfigured(RuntimeError):
    """No license store configured (set LICENSE_DB or LICENSE_DATABASE_URL)."""


def price_tiers() -> dict:
    out = {}
    for env, tier in PRICE_ENV.items():
        pid = os.environ.get(env, "").strip()
        if pid:
            out[pid] = tier
    return out


def _audit(rec):
    rec = dict(rec)
    name = "license." + str(rec.pop("type", "event"))
    fields = {("stripe_event" if k == "event" else k): v for k, v in rec.items() if k != "key"}
    audit(name, **fields)


def get_lw() -> TxLicenseWebhook:
    """Created lazily, once. Raises LicenseNotConfigured (fail closed); a failed attempt is retried next call."""
    global _lw
    if _lw is not None:
        return _lw
    with _lock:
        if _lw is None:
            try:
                store = store_from_env(os.environ)
            except Exception as e:  # unset config, missing psycopg2, unreachable DB: all deny
                raise LicenseNotConfigured(str(e)) from e
            _lw = TxLicenseWebhook(os.environ.get("STRIPE_WEBHOOK_SECRET", ""), price_tiers(), store, audit=_audit)
        return _lw


def reset() -> None:
    """Drop the cached instance (tests, or after changing env)."""
    global _lw
    with _lock:
        store = getattr(_lw, "store", None)
        _lw = None
    close = getattr(store, "close", None)
    if close:
        try:
            close()
        except Exception:
            pass


def validate_key(api_key):
    """Return tier name for a module-issued active key, else None. Blocking (DB): call off the event loop.
    Denies on any store problem."""
    if not api_key:
        return None
    try:
        res = get_lw().validate(api_key)
    except Exception as e:
        audit("license.store_unavailable", error=type(e).__name__)
        return None
    return res["tier"] if res.get("valid") and res.get("tier") in ("creator", "studio") else None
