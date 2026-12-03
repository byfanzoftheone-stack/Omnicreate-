import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["OMNICREATE_DATA_DIR"] = tempfile.mkdtemp()
os.environ["OMNICREATE_API_KEYS"] = "testkey:creator"
os.environ["ADMIN_TOKEN"] = "adm"

from fastapi.testclient import TestClient  # noqa: E402
import main  # noqa: E402
import monetization as mon  # noqa: E402
from guardrails import limiter  # noqa: E402

c = TestClient(main.app)


def setup_function():
    limiter.reset()
    mon.reset_usage()


def test_contract_fields_free():
    r = c.post("/api/generate-music", json={"style": "lofi"})
    assert r.status_code == 200
    j = r.json()
    for k in ("track_id", "status", "style", "audio_url", "cost", "monetized"):
        assert k in j
    assert j["monetized"] is False and j["simulated"] is True


def test_paid_key_is_monetized():
    r = c.post("/api/generate-music", json={"style": "trap"}, headers={"X-API-Key": "testkey"})
    assert r.json()["monetized"] is True and r.json()["cost"] > 0


def test_bad_key_401_and_missing_style_400():
    assert c.post("/api/generate-music", json={"style": "x"}, headers={"X-API-Key": "nope"}).status_code == 401
    assert c.post("/api/generate-music", json={}).status_code == 400


def test_free_quota_402():
    codes = [c.post("/api/generate-music", json={"style": "x"}).status_code for _ in range(6)]
    assert codes[:5] == [200] * 5 and codes[5] == 402


def test_rate_limit_429():
    main.RATE_LIMIT_PER_MIN = 2
    try:
        codes = [c.post("/api/generate-music", json={}).status_code for _ in range(3)]
    finally:
        main.RATE_LIMIT_PER_MIN = 30
    assert codes[-1] == 429


def test_waitlist_and_checkout_stub():
    assert c.post("/api/waitlist", json={"email": "a@b.co"}).status_code == 200
    assert c.post("/api/waitlist", json={"email": "bad"}).status_code == 400
    assert c.post("/api/checkout", json={"tier": "creator"}).json()["mode"] == "blocked"  # Plus has no price yet


def test_admin_audit_gated():
    assert c.get("/api/admin/audit").status_code == 404
    r = c.get("/api/admin/audit", headers={"X-Admin-Token": "adm"})
    assert r.status_code == 200 and isinstance(r.json()["events"], list)
