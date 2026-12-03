# MONETIZATION

<!-- pricing:begin (generated from the-one-foundation/os/pricing.json; do not edit here) -->
## Pricing (authoritative)

Plan approved by the owner by delegation on 2026-12-03 and revisable. Any older price table below this block is superseded. Amounts live in Stripe: create each Stripe price to match this block exactly.

| Tier | Price | What the owner pays to serve it (worst case) | After payment fees |
|---|---|---|---|
| free (20 AI requests/mo, 3 heavy actions/mo, bring-your-own key unlimited) | Free | $0.014 | - |
| plus (200 AI requests/mo, 50 heavy actions/mo) | not sold yet (target $5/mo once the real provider cost is measured) | $0.14 | - |

Model for AI features: `claude-haiku-5-5`. The quotas above only stay safe on this model: before taking payments, enforce the quota in code, set this model, and run `node engines/os-pricing.mjs validate` in the-one-foundation.
Heavy provider (voice, transcription or media): not sold until its real cost per action is measured from a provider invoice. Bring-your-own key is free.

Rules: free first; the owner never pays more than the price covers; raise prices only when the owner decides, after real demand. Fee assumption 2.9% + $0.3 per charge (confirm with Stripe). Rates dated 2026-11-03.
<!-- pricing:end -->


## What the product is
OmniCreate AI: describe a vibe ("cinematic drill, 140bpm"), get a track back via a FastAPI backend (`/api/generate-music`) and React/Vite frontend.

**Honest status:** the generation engine is a STUB. `audio_url` points at a non-existent CDN path and responses carry `"simulated": true`. Nothing should be charged for until a real audio provider is integrated. Live checkout is code-blocked while `GENERATION_PROVIDER=stub`.

## Who pays
- Content creators / streamers / short-form video editors needing royalty-clear background beats.
- Indie game and app developers needing loops.
- Agencies (white-label; see `offer.stack.json`).

## Pricing (defaults in `backend/monetization.py`; adjust after validating)
| Tier | Price | Included | Cost/gen |
|---|---|---|---|
| Free | $0 | 5 generations/mo, rate limited | $0 |
| Creator | $19/mo | 100 generations/mo, API key | $0.19 |
| Studio | $79/mo | 600 generations/mo, API key, priority | $0.13 |
| Agency (manual) | $997 setup + $297/mo | white-label (existing offer) | custom |

Sanity check margins once a provider is chosen: provider cost per track must be well below $0.13.

## Revenue paths
1. Subscriptions via Stripe Checkout (`/api/checkout`, stub until configured).
2. API-key access for developers (`OMNICREATE_API_KEYS`, per-tier monthly quotas).
3. Pay-per-pack credits (add after subscription signal).
4. White-label agency retainers (existing `offer.stack.json`).
5. Waitlist (`/api/waitlist`) to measure demand before building the real engine.

## Launch checklist
- [ ] Choose and integrate a real music-generation provider; set `GENERATION_PROVIDER`; verify licensing/commercial-use terms.
- [ ] Create Stripe products/prices; set `STRIPE_SECRET_KEY`, `STRIPE_PRICE_CREATOR`, `STRIPE_PRICE_STUDIO` in Railway (never in git).
- [ ] Rotate any keys ever pasted into chats or repos; set `ADMIN_TOKEN`, `ALLOWED_ORIGINS`, `TRUST_PROXY`.
- [ ] Attach a Railway volume and set `LICENSE_DB=/data/licenses.sqlite` (or `LICENSE_DATABASE_URL`) so issued keys persist (usage counters are still in-memory and reset on restart).
- [x] Stripe webhook issues API keys after payment (`POST /api/stripe/webhook`, see below). Untested against live Stripe; tested with locally signed payloads.
- [ ] Point the Stripe dashboard webhook at `/api/stripe/webhook` (events: checkout.session.completed, customer.subscription.deleted, invoice.payment_failed, charge.refunded) and set `STRIPE_WEBHOOK_SECRET`.
- [ ] Terms of service, privacy policy, refund policy.
- [ ] Review `LAUNCH.md` copy, then set `LIVE_OUTBOUND_APPROVED=true` yourself and post manually.

## Webhook -> license keys
- `backend/license_webhook.py` + `backend/license_store.py` are vendored copies of the shared modules (always update them together). The webhook verifies the signature over RAW bytes (5 min tolerance); `TxLicenseWebhook` claims the event, issues the key and writes the outbox in ONE database transaction, so concurrent or retried deliveries issue exactly one key and a failure rolls back so Stripe's retry still works.
- Tier comes only from the server-side map `STRIPE_PRICE_CREATOR` -> creator, `STRIPE_PRICE_STUDIO` -> studio; checkout sessions set `metadata[price_id]`. Unknown prices issue nothing.
- Only the sha256 of each key is stored; the plaintext waits in the `license_outbox` table for human delivery (protect the database like a secret store; nothing is encrypted at rest). Nothing is emailed automatically.
- Storage (chosen from env by `store_from_env`, created lazily once):
  - Railway: attach a Volume mounted at `/data` and set `LICENSE_DB=/data/licenses.sqlite` (SQLite, standard library, no new dependency). Without a volume the file is lost on redeploy.
  - Alternative: `LICENSE_DATABASE_URL=postgresql://...` (+ `LICENSE_DATABASE_SSL`, `LICENSE_DB_POOL_MAX`) and add `psycopg2-binary` to `requirements.txt`. Use this for multiple instances.
  - FAIL CLOSED: with neither set, `POST /api/stripe/webhook` returns 503 and issued keys are denied. `OMNICREATE_API_KEYS` keys keep working.
- The API-key gate accepts `OMNICREATE_API_KEYS` keys first, then issued keys; revoked keys are rejected. DB calls run off the event loop (threadpool).
- Owner delivery: `python backend/license_admin.py pending` (prints plaintext: protect it), send the key yourself, then `python backend/license_admin.py delivered <hash> --approver "Name"`.
- Moving off the old JSON file: `python backend/license_admin.py migrate-json path/to/licenses.json` (idempotent; existing keys stay valid, old events stay claimed).
- Limits: SQLite needs a persistent local disk and one instance; not tested against managed Postgres poolers or live Stripe (tested with locally signed payloads). Live checkout is still blocked by `GENERATION_PROVIDER=stub` and `LIVE_OUTBOUND_APPROVED`.
