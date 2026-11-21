import hashlib
import hmac
import json
import os
import sys
import sqlite3
import tempfile
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["OMNICREATE_DATA_DIR"] = tempfile.mkdtemp()
os.environ["LICENSE_DB"] = os.path.join(tempfile.mkdtemp(), "lic.sqlite")
os.environ["STRIPE_WEBHOOK_SECRET"] = "whsec_test"
os.environ["STRIPE_PRICE_CREATOR"] = "price_creator_t"
os.environ["STRIPE_PRICE_STUDIO"] = "price_studio_t"
os.environ["OMNICREATE_API_KEYS"] = "testkey:creator"

from fastapi.testclient import TestClient  # noqa: E402
import main  # noqa: E402
import monetization as mon  # noqa: E402
import license_admin  # noqa: E402
import licensing  # noqa: E402
from guardrails import limiter  # noqa: E402

c = TestClient(main.app)
SECRET = "whsec_test"
DB = os.environ["LICENSE_DB"]


def setup_function():
    limiter.reset()
    mon.reset_usage()
    os.environ["LICENSE_DB"] = DB
    licensing.reset()
    for suffix in ("", "-wal", "-shm"):
        if os.path.exists(DB + suffix):
            os.remove(DB + suffix)


def post(event, secret=SECRET, ts=None, header=None):
    raw = json.dumps(event).encode()
    ts = int(time.time()) if ts is None else ts
    sig = hmac.new(secret.encode(), f"{ts}.".encode() + raw, hashlib.sha256).hexdigest()
    return c.post("/api/stripe/webhook", content=raw,
                  headers={"stripe-signature": f"t={ts},v1={sig}" if header is None else header, "content-type": "application/json"})


def paid(eid="evt_1", price="price_creator_t", status="paid"):
    return {"id": eid, "type": "checkout.session.completed", "data": {"object": {
        "id": "cs_1", "payment_status": status, "customer": "cus_1", "subscription": "sub_1",
        "metadata": {"price_id": price}, "customer_details": {"email": "a@b.co"}}}}


def pending():
    return main.licensing.get_lw().pending_deliveries()


def test_bad_and_missing_signature_rejected():
    assert post(paid(), secret="wrong").status_code == 400
    assert post(paid(), header="").status_code == 400
    assert post(paid(), ts=int(time.time()) - 4000).status_code == 400
    assert pending() == []


def test_issue_on_paid_and_hash_only_storage():
    r = post(paid())
    assert r.status_code == 200 and r.json()["handled"] is True
    p = pending()
    assert len(p) == 1 and p[0]["tier"] == "creator" and p[0]["key"].startswith("FZ-CREATOR-")
    con = sqlite3.connect(DB)
    lic_dump = json.dumps([list(r) for r in con.execute("SELECT * FROM licenses")], default=str)
    con.close()
    assert p[0]["key"] not in lic_dump  # plaintext only in outbox
    assert p[0]["hash"] in lic_dump


def test_replay_issues_nothing_and_unpaid_unknown_ignored():
    post(paid())
    r = post(paid())
    assert r.json().get("duplicate") is True and len(pending()) == 1
    assert post(paid("evt_2", price="price_nope")).json()["handled"] is False
    assert post(paid("evt_3", status="unpaid")).json()["handled"] is False
    assert len(pending()) == 1


def test_gate_accepts_issued_key_and_existing_key_still_works():
    post(paid("evt_s", price="price_studio_t"))
    key = pending()[0]["key"]
    r = c.post("/api/generate-music", json={"style": "x"}, headers={"X-API-Key": key})
    assert r.status_code == 200 and r.json()["monetized"] is True
    assert mon.resolve_tier(key)[0] == "studio"
    assert mon.resolve_tier("testkey")[0] == "creator"  # env key unaffected
    assert c.post("/api/generate-music", json={"style": "x"}, headers={"X-API-Key": "FZ-CREATOR-bogus"}).status_code == 401


def test_revoked_key_rejected():
    post(paid())
    key = pending()[0]["key"]
    post({"id": "evt_r", "type": "customer.subscription.deleted", "data": {"object": {"id": "sub_1", "customer": "cus_1"}}})
    assert mon.resolve_tier(key) == (None, None)


def test_owner_cli_pending_and_delivered(capsys):
    post(paid())
    assert license_admin.main(["pending"]) == 0
    assert "FZ-CREATOR-" in capsys.readouterr().out
    h = pending()[0]["hash"]
    assert license_admin.main(["delivered", h, "--approver", "owner"]) == 0
    assert pending() == []
    con = sqlite3.connect(DB)
    dump = json.dumps([list(r) for r in con.execute("SELECT * FROM license_outbox")], default=str)
    con.close()
    assert "delivered" in dump and "FZ-CREATOR-" not in dump
    assert license_admin.main(["delivered", "deadbeef", "--approver", "owner"]) == 1


def test_concurrent_duplicate_deliveries_issue_one_key():
    raw = json.dumps(paid("evt_dup")).encode()
    ts = int(time.time())
    sig = hmac.new(SECRET.encode(), f"{ts}.".encode() + raw, hashlib.sha256).hexdigest()
    hdr = {"stripe-signature": f"t={ts},v1={sig}", "content-type": "application/json"}
    licensing.get_lw()  # create the store once before the race
    results, barrier = [], threading.Barrier(12)

    def worker():
        barrier.wait()
        results.append(c.post("/api/stripe/webhook", content=raw, headers=hdr).json())

    ts_ = [threading.Thread(target=worker) for _ in range(12)]
    [t.start() for t in ts_]
    [t.join() for t in ts_]
    assert len(results) == 12
    assert sum(1 for r in results if r.get("handled") is True) == 1
    assert sum(1 for r in results if r.get("duplicate") is True) == 11
    assert len(pending()) == 1


def test_unconfigured_fails_closed():
    key_before = None
    post(paid("evt_pre"))
    key_before = pending()[0]["key"]
    os.environ.pop("LICENSE_DB")
    licensing.reset()
    try:
        assert post(paid("evt_x")).status_code == 503
        # issued keys denied, but env keys still work and the app does not crash
        assert mon.resolve_tier(key_before) == (None, None)
        assert c.post("/api/generate-music", json={"style": "x"}, headers={"X-API-Key": key_before}).status_code == 401
        assert mon.resolve_tier("testkey")[0] == "creator"
        assert licensing.validate_key(key_before) is None
        assert license_admin.main(["pending"]) == 2
    finally:
        os.environ["LICENSE_DB"] = DB
        licensing.reset()


def test_survives_restart():
    post(paid("evt_p"))
    key = pending()[0]["key"]
    licensing.reset()  # simulate a process restart: new store object, same file
    assert mon.resolve_tier(key)[0] == "creator"
    assert post(paid("evt_p")).json().get("duplicate") is True


def test_migrate_json_cli(tmp_path, capsys):
    old = tmp_path / "old.json"
    key = "FZ-CREATOR-legacykey"
    h = hashlib.sha256(key.encode()).hexdigest()
    old.write_text(json.dumps({
        "events": {"evt_old": {"type": "checkout.session.completed", "at": "2025-01-01T00:00:00Z"}},
        "licenses": {h: {"tier": "creator", "status": "active", "customer": "cus_9", "subscription": "sub_9",
                         "email_hash": "x", "created": "2025-01-01T00:00:00Z"}},
        "outbox": {}}))
    assert license_admin.main(["migrate-json", str(old)]) == 0
    assert "licenses=1" in capsys.readouterr().out
    assert license_admin.main(["migrate-json", str(old)]) == 0  # idempotent
    assert mon.resolve_tier(key)[0] == "creator"  # legacy key still valid
    assert post(paid("evt_old")).json().get("duplicate") is True  # old event stays claimed
    assert license_admin.main(["migrate-json", str(tmp_path / "missing.json")]) == 1
