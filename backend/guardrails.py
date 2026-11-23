"""Governance guardrails: audit log, rate limiting, secret-safe config, approval gate.

See GOVERNANCE.md. Everything here is dependency-free and in-process.
"""
import hashlib
import json
import os
import threading
import time
from collections import defaultdict, deque
from pathlib import Path

DATA_DIR = Path(os.environ.get("OMNICREATE_DATA_DIR", Path(__file__).parent / "data"))
AUDIT_PATH = DATA_DIR / "audit.jsonl"
_lock = threading.Lock()


def env_flag(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def hash_id(value: str) -> str:
    """One-way short hash so logs never contain raw IPs or API keys."""
    return hashlib.sha256(value.encode()).hexdigest()[:12]


def audit(event: str, **fields) -> None:
    """Append one JSON line to the audit log. Never pass secrets or raw keys."""
    record = {"ts": time.time(), "event": event, **fields}
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        with _lock, AUDIT_PATH.open("a") as fh:
            fh.write(json.dumps(record, default=str) + "\n")
    except OSError:
        pass  # read-only filesystems (some PaaS) must not break requests


def read_audit(limit: int = 100) -> list:
    if not AUDIT_PATH.exists():
        return []
    lines = AUDIT_PATH.read_text().splitlines()[-limit:]
    return [json.loads(line) for line in lines if line.strip()]


class RateLimiter:
    """Sliding-window limiter keyed by caller id."""

    def __init__(self):
        self.hits = defaultdict(deque)
        self.lock = threading.Lock()

    def allow(self, key: str, limit: int, window: int = 60) -> bool:
        now = time.monotonic()
        with self.lock:
            q = self.hits[key]
            while q and now - q[0] > window:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            return True

    def reset(self):
        with self.lock:
            self.hits.clear()


limiter = RateLimiter()


def outbound_approved() -> bool:
    """Human approval switch. Any real outbound/spend/publish action (e.g. creating a
    live Stripe Checkout session) is refused unless the owner explicitly sets
    LIVE_OUTBOUND_APPROVED=true in the deployment environment."""
    return env_flag("LIVE_OUTBOUND_APPROVED", False)
