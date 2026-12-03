"""Pricing, API-key/tier gating, usage metering, waitlist and checkout (stub-first)."""
import hmac
import json
import os
import re
import urllib.parse
import urllib.request

from guardrails import DATA_DIR, audit, hash_id, outbound_approved, _lock

# Tier definitions. Display names, prices and quotas follow the-one-foundation/os/pricing.json. Tier ids and the
# STRIPE_PRICE_<TIER> env var names are unchanged so existing license keys/webhooks keep working: id "creator" is shown
# as Plus, id "studio" (no pricing.json equivalent) is hidden from customers. This is a HEAVY provider: Plus is not sold
# yet, so it has NO price (price_usd_month None) and create_checkout refuses it. monthly_generations / cost_per_generation
# are per-tier usage limits in a different unit than the plan's monthly AI requests and are left as they were;
# quota_text is display text only.
TIERS = {
    "free": {"name": "Free", "price_usd_month": 0, "monthly_generations": 5, "cost_per_generation": 0.0,
             "quota_text": "20 AI requests/mo, 3 heavy actions/mo, bring-your-own key unlimited"},
    "creator": {"name": "Plus", "price_usd_month": None, "monthly_generations": 100, "cost_per_generation": 0.19,
                "status": "waitlist", "quota_text": "Coming, waitlist"},
    "studio": {"name": "Studio", "price_usd_month": None, "monthly_generations": 600, "cost_per_generation": 0.13,
               "hidden": True},
}


def public_tiers() -> dict:
    """Customer-facing tiers: hidden tiers omitted; internal limits/costs not exposed (display text only)."""
    out = {}
    for key, t in TIERS.items():
        if t.get("hidden"):
            continue
        out[key] = {k: t[k] for k in ("name", "price_usd_month", "status", "quota_text") if k in t}
    return out


_usage = {}  # (caller_id, month) -> count  (in-memory; swap for a DB before scaling)
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,}$")


def _api_keys() -> dict:
    """OMNICREATE_API_KEYS='key1:creator,key2:studio' (set in the host env, never in code)."""
    out = {}
    for pair in os.environ.get("OMNICREATE_API_KEYS", "").split(","):
        if ":" in pair:
            key, tier = pair.strip().rsplit(":", 1)
            if key and tier in TIERS:
                out[key] = tier
    return out


def resolve_tier(api_key):
    """Return (tier, caller_id) or (None, None) if a key was supplied but is invalid."""
    if not api_key:
        return "free", None
    for key, tier in _api_keys().items():
        if hmac.compare_digest(key.encode(), api_key.encode()):
            return tier, "key:" + hash_id(key)
    # Keys issued by the Stripe webhook (hash-only store). Env keys are checked first.
    import licensing
    tier = licensing.validate_key(api_key)
    if tier:
        return tier, "key:" + hash_id(api_key)
    return None, None


def consume(caller_id: str, tier: str, month: str) -> bool:
    limit = TIERS[tier]["monthly_generations"]
    with _lock:
        used = _usage.get((caller_id, month), 0)
        if used >= limit:
            return False
        _usage[(caller_id, month)] = used + 1
        return True


def reset_usage():
    with _lock:
        _usage.clear()


def add_lead(email: str, source: str = "web") -> bool:
    if not EMAIL_RE.match(email or ""):
        return False
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with _lock, (DATA_DIR / "waitlist.jsonl").open("a") as fh:
        fh.write(json.dumps({"email": email.lower(), "source": source}) + "\n")
    audit("waitlist.join", email_hash=hash_id(email.lower()))
    return True


def create_checkout(tier: str, success_url: str, cancel_url: str) -> dict:
    """Stub by default. Live Stripe Checkout only if ALL are true:
    STRIPE_SECRET_KEY + STRIPE_PRICE_<TIER> set, LIVE_OUTBOUND_APPROVED=true, and the
    generation engine is a real provider (GENERATION_PROVIDER != 'stub')."""
    t = TIERS.get(tier)
    if not t or t.get("price_usd_month") is None:  # no price, no checkout (heavy provider: Plus is waitlist-only)
        return {"mode": "blocked", "message": "This plan is not on sale yet. Join the waitlist."}
    secret = os.environ.get("STRIPE_SECRET_KEY", "")
    price = os.environ.get(f"STRIPE_PRICE_{tier.upper()}", "")
    provider = os.environ.get("GENERATION_PROVIDER", "stub")
    if not (secret and price):
        return {"mode": "stub", "message": "Billing not configured. Joined demand is captured via /api/waitlist."}
    if provider == "stub":
        return {"mode": "blocked", "message": "Refusing to charge: generation engine is still a stub."}
    if not outbound_approved():
        audit("checkout.blocked_no_approval", tier=tier)
        return {"mode": "blocked", "message": "Live checkout needs owner approval (LIVE_OUTBOUND_APPROVED=true)."}
    body = urllib.parse.urlencode({
        "mode": "subscription", "success_url": success_url, "cancel_url": cancel_url,
        "line_items[0][price]": price, "line_items[0][quantity]": "1",
        "metadata[price_id]": price,  # read by the webhook; tier comes from the server-side price map
    }).encode()
    req = urllib.request.Request("https://api.stripe.com/v1/checkout/sessions", data=body,
                                 headers={"Authorization": f"Bearer {secret}"})
    with urllib.request.urlopen(req, timeout=15) as resp:  # noqa: S310 - fixed https host
        data = json.loads(resp.read())
    audit("checkout.created", tier=tier)
    return {"mode": "live", "checkout_url": data.get("url")}
