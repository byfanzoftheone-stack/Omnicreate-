# MONETIZATION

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
- [ ] Persist usage/keys in a database (usage counters are in-memory and reset on restart).
- [x] Stripe webhook issues API keys after payment (`POST /api/stripe/webhook`, see below). Untested against live Stripe; tested with locally signed payloads.
- [ ] Point the Stripe dashboard webhook at `/api/stripe/webhook` (events: checkout.session.completed, customer.subscription.deleted, invoice.payment_failed, charge.refunded) and set `STRIPE_WEBHOOK_SECRET`.
- [ ] Terms of service, privacy policy, refund policy.
- [ ] Review `LAUNCH.md` copy, then set `LIVE_OUTBOUND_APPROVED=true` yourself and post manually.

## Webhook -> license keys
- `backend/license_webhook.py` is a vendored copy of the shared module (verifies the signature over RAW bytes, 5 min tolerance, idempotent by event id).
- Tier comes only from the server-side map `STRIPE_PRICE_CREATOR` -> creator, `STRIPE_PRICE_STUDIO` -> studio; checkout sessions set `metadata[price_id]`. Unknown prices issue nothing.
- Only the sha256 of each key is stored (`LICENSE_DB`); the plaintext waits in an outbox for human delivery. Nothing is emailed automatically.
- The API-key gate accepts `OMNICREATE_API_KEYS` keys first, then issued keys; revoked keys are rejected.
- Owner delivery: `python backend/license_admin.py pending` (prints plaintext: protect it), send the key yourself, then `python backend/license_admin.py delivered <hash> --approver "Name"`.
- Limits: JSON file store is single-process; use a persistent volume. Live checkout is still blocked by `GENERATION_PROVIDER=stub` and `LIVE_OUTBOUND_APPROVED`.
