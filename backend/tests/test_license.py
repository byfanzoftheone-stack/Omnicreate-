import hashlib
import hmac
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["OMNICREATE_DATA_DIR"] = tempfile.mkdtemp()
os.environ["LICENSE_DB"] = os.path.join(tempfile.mkdtemp(), "lic.json")
os.environ["STRIPE_WEBHOOK_SECRET"] = "whsec_test"
os.environ["STRIPE_PRICE_CREATOR"] = "price_creator_t"
os.environ["STRIPE_PRICE_STUDIO"] = "price_studio_t"
os.environ["OMNICREATE_API_KEYS"] = "testkey:creator"

from fastapi.testclient import TestClient  # noqa: E402
import main  # noqa: E402
import monetization as mon  # noqa: E402
import license_admin  # noqa: E402
from guardrails import limiter  # noqa: E402

c = TestClient(main.app)
SECRET = "whsec_test"


def setup_function():
    limiter.reset()
    mon.reset_usage()
    if os.path.exists(os.environ["LICENSE_DB"]):
        os.remove(os.environ["LICENSE_DB"])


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
    raw = open(os.environ["LICENSE_DB"]).read()
    db = json.loads(raw)
    assert p[0]["key"] not in json.dumps(db["licenses"])  # plaintext only in outbox
    assert p[0]["hash"] in db["licenses"]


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
    key_db = json.load(open(os.environ["LICENSE_DB"]))["outbox"][h]
    assert key_db["status"] == "delivered" and "key" not in key_db
    assert license_admin.main(["delivered", "deadbeef", "--approver", "owner"]) == 1
