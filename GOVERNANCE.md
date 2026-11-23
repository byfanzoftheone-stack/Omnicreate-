# GOVERNANCE

Principle: a human approves anything that spends money, publishes, or messages people. The code has no autonomous posting/emailing.

| Control | Where | Behavior |
|---|---|---|
| Human approval for outbound/spend | `guardrails.outbound_approved`, `monetization.create_checkout` | Live Stripe calls refused unless owner sets `LIVE_OUTBOUND_APPROVED=true`; also refused while engine is a stub |
| Audit log | `guardrails.audit` -> `backend/data/audit.jsonl` (git-ignored) | Generations, quota hits, rate limits, bad keys, waitlist joins, checkouts. IPs/keys/emails stored only as short hashes |
| Audit access | `GET /api/admin/audit` + `X-Admin-Token` | 404 when `ADMIN_TOKEN` unset |
| No secrets in code | `.env.example`, `.gitignore` | All keys via env; API keys compared with `hmac.compare_digest` |
| Rate limits | `main.rate_limit` | Per-IP sliding window: generate `RATE_LIMIT_PER_MIN` (30), waitlist 5/min, checkout 10/min |
| Quotas | `monetization.consume` | Per-tier monthly caps, HTTP 402 when exceeded |
| CORS | `ALLOWED_ORIGINS` | Defaults to `*`; restrict in production |

## Known gaps / owner duties
- Rate limiter, usage counters and audit file are per-process; use Redis/DB for multi-instance.
- `.github/harvest.js` sends repo content to the Anthropic API and an external Railway service using secrets `ANTHROPIC_API_KEY`/`MCP_API_KEY`; review before enabling any workflow that runs it.
- `backend/ws_music.py` and `backend/app/main.py` are unused legacy/stub files (the former is broken).
- `node_modules/` and `dist/` were previously committed; they are now untracked.
- Waitlist emails are personal data: add a privacy policy and never email them without consent and approval.

Key issuance: `/api/stripe/webhook` verifies Stripe signatures, stores key hashes only, and queues plaintext for human-approved delivery (`backend/license_admin.py`); it never sends email or calls Stripe. Events are audited as `license.*` without keys.
