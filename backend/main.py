import hmac
import os
import time

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from agents.input_agent import process_input
from agents.processor_agent import run_generation
from agents.auditor_agent import validate_output
from guardrails import audit, env_flag, hash_id, limiter, read_audit
import monetization as mon
import licensing

app = FastAPI(title="OmniCreate API")

# CORS: set ALLOWED_ORIGINS="https://your-app.vercel.app,https://yourdomain.com" in production.
_origins = [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "*").split(",") if o.strip()]
app.add_middleware(CORSMiddleware, allow_origins=_origins, allow_methods=["*"], allow_headers=["*"])

RATE_LIMIT_PER_MIN = int(os.environ.get("RATE_LIMIT_PER_MIN", "30"))


def client_ip(request: Request) -> str:
    if env_flag("TRUST_PROXY", False):  # e.g. behind Railway; XFF is spoofable otherwise
        fwd = request.headers.get("x-forwarded-for", "")
        if fwd:
            return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def rate_limit(request: Request, bucket: str, limit: int = None) -> str:
    ip_hash = hash_id(client_ip(request))
    if not limiter.allow(f"{bucket}:{ip_hash}", limit or RATE_LIMIT_PER_MIN):
        audit("rate_limited", bucket=bucket, ip=ip_hash)
        raise HTTPException(429, "Too many requests, slow down.")
    return ip_hash


def require_admin(token):
    expected = os.environ.get("ADMIN_TOKEN", "")
    if not expected or not token or not hmac.compare_digest(expected.encode(), token.encode()):
        raise HTTPException(404, "Not found")  # indistinguishable when disabled


@app.post("/api/generate-music")
async def generate_music(request: Request, x_api_key: str = Header(default=None)):
    ip_hash = rate_limit(request, "generate")
    tier, caller = await run_in_threadpool(mon.resolve_tier, x_api_key)  # may hit the license DB
    if tier is None:
        audit("auth.invalid_key", ip=ip_hash)
        raise HTTPException(401, "Invalid API key")
    caller = caller or f"ip:{ip_hash}"

    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(400, "Body must be JSON")
    if not isinstance(payload, dict):
        raise HTTPException(400, "Body must be a JSON object")

    data, error = process_input(payload)  # 1. input agent
    if error:
        raise HTTPException(400, error)

    if not mon.consume(caller, tier, time.strftime("%Y-%m")):
        audit("quota.exceeded", caller=caller, tier=tier)
        raise HTTPException(402, f"Monthly {tier} quota reached. See /api/pricing to upgrade.")

    result = run_generation(data)  # 2. processor agent
    t = mon.TIERS[tier]
    result["cost"] = t["cost_per_generation"]
    result["monetized"] = t["price_usd_month"] > 0
    result["simulated"] = os.environ.get("GENERATION_PROVIDER", "stub") == "stub"

    valid, audit_error = validate_output(result)  # 3. auditor agent
    if not valid:
        raise HTTPException(500, audit_error)

    audit("generate", caller=caller, tier=tier, track_id=result["track_id"], cost=result["cost"])
    return result


@app.get("/api/pricing")
def pricing():
    return {"currency": "USD", "tiers": mon.TIERS}


class WaitlistIn(BaseModel):
    email: str
    source: str = "web"


@app.post("/api/waitlist")
def waitlist(body: WaitlistIn, request: Request):
    rate_limit(request, "waitlist", 5)
    if not mon.add_lead(body.email, body.source[:40]):
        raise HTTPException(400, "Invalid email")
    return {"status": "joined"}


class CheckoutIn(BaseModel):
    tier: str
    success_url: str = "http://localhost:5173/?paid=1"
    cancel_url: str = "http://localhost:5173/"


@app.post("/api/checkout")
def checkout(body: CheckoutIn, request: Request):
    rate_limit(request, "checkout", 10)
    if body.tier not in mon.TIERS or body.tier == "free":
        raise HTTPException(400, "Unknown tier")
    return mon.create_checkout(body.tier, body.success_url, body.cancel_url)


@app.post("/api/stripe/webhook")
async def stripe_webhook(request: Request):
    raw = await request.body()  # RAW bytes: a parsed body breaks signature verification
    try:
        lw = await run_in_threadpool(licensing.get_lw)
    except licensing.LicenseNotConfigured:
        audit("license.webhook_unconfigured")
        return JSONResponse({"error": "license_store_not_configured"}, status_code=503)
    # The transactional store is synchronous: keep it off the event loop.
    status, body = await run_in_threadpool(lw.handle, raw, request.headers.get("stripe-signature"))
    return JSONResponse(body, status_code=status)


@app.get("/api/admin/audit")
def admin_audit(limit: int = 100, x_admin_token: str = Header(default=None)):
    require_admin(x_admin_token)
    return {"events": read_audit(min(limit, 500))}


@app.get("/health")
def health():
    return {"status": "ok"}
