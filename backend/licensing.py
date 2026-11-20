"""Glue between the vendored license_webhook module and this app.

Verifies Stripe webhooks, issues hash-only license keys, and queues plaintext
for HUMAN-approved delivery. Never sends email and never calls Stripe.
"""
import os

from guardrails import DATA_DIR, audit
from license_webhook import JsonStore, LicenseWebhook

# Price -> tier names are the existing TIERS keys (Free has no paid price).
PRICE_ENV = {"STRIPE_PRICE_CREATOR": "creator", "STRIPE_PRICE_STUDIO": "studio"}


def price_tiers() -> dict:
    out = {}
    for env, tier in PRICE_ENV.items():
        pid = os.environ.get(env, "").strip()
        if pid:
            out[pid] = tier
    return out


def db_path() -> str:
    return os.environ.get("LICENSE_DB") or str(DATA_DIR / "licenses.json")


def get_lw() -> LicenseWebhook:
    """Built per call from env so config changes apply and tests can isolate."""
    def _audit(rec):
        rec = dict(rec)
        name = "license." + str(rec.pop("type", "event"))
        fields = {("stripe_event" if k == "event" else k): v for k, v in rec.items() if k != "key"}
        audit(name, **fields)
    return LicenseWebhook(os.environ.get("STRIPE_WEBHOOK_SECRET", ""), price_tiers(),
                          JsonStore(db_path()), audit=_audit)


def validate_key(api_key):
    """Return tier name for a module-issued active key, else None."""
    if not api_key:
        return None
    res = get_lw().validate(api_key)
    return res["tier"] if res.get("valid") and res.get("tier") in ("creator", "studio") else None
