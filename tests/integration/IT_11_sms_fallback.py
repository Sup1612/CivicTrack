"""IT-11 (owner M1): SMS `ATM <code> FAULT` via the webhook -> evidence channel=sms, ticket created, ack queued."""
import uuid


def test_sms_fallback(api, staff, free_asset, secret):
    phone = "98" + str(uuid.uuid4().int)[:8]
    r = api.post("/v1/channels/sms/webhook", headers=secret,
                 json={"from": phone, "text": f"ATM {free_asset['short_code']} FAULT PUMP", "id": uuid.uuid4().hex})
    assert r.status_code == 200 and r.json()["action"] == "report" and r.json()["ticket_created"]
    out = api.get("/v1/channels/sandbox/outbox?limit=20", headers=staff["dispatcher"]).json()
    assert any(m["purpose"] == "ack" and free_asset["short_code"] in m["body"] for m in out)
