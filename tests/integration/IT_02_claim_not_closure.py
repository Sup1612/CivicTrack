"""IT-02 (owner M1; the M2 half - solicitation.ranked within 10 s - is asserted once H4 lands, see TODO):
technician proof -> CLAIMED_FIXED -> VERIFYING in one transaction, ticket.claimed_fixed on the stream."""
import io
import json
import os
import uuid

import pytest


def test_claim_not_closure(api, staff, citizen, free_asset, token_for):
    redis = pytest.importorskip("redis")
    from PIL import Image

    r = api.post("/v1/ingest/report", headers=citizen, json={
        "client_event_id": f"it02-{uuid.uuid4().hex[:10]}", "kind": "citizen_report", "asset_id": free_asset["id"],
        "channel": "qr_pwa", "t": "2026-12-18T05:00:00Z"})
    tid = r.headers["X-CT-Ticket-Id"]
    tech = next(t for t in api.get("/v1/technicians", headers=staff["dispatcher"]).json()
                if t["user_id"] and t["open_jobs"] < t["capacity"])
    h = token_for("technician", tech["user_id"])
    assert api.post(f"/v1/tickets/{tid}/assign", json={"technician_id": tech["id"]},
                    headers=staff["dispatcher"]).status_code == 200
    assert api.post(f"/v1/tickets/{tid}/accept", headers=h).status_code == 200
    up = api.post("/v1/media/uploads", json={"content_type": "image/jpeg"}, headers=h).json()
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (90, 90, 90)).save(buf, format="JPEG")
    api.put(f"/v1/media/{up['media_id']}/blob", content=buf.getvalue(), headers=h)
    api.post(f"/v1/media/{up['media_id']}/complete", headers=h)
    claim = api.post(f"/v1/tickets/{tid}/claim-fixed", headers=h, json={
        "client_event_id": f"it02p-{uuid.uuid4().hex[:10]}", "media_ids": [up["media_id"]],
        "geom": free_asset["geom"], "gps_accuracy_m": 8, "t": "2026-12-18T07:00:00Z"})
    assert claim.status_code == 200, claim.text
    assert claim.json()["ticket"]["state"] == "VERIFYING"
    r = redis.Redis.from_url(os.getenv("CT_REDIS_URL_HOST", "redis://localhost:6379/0"))
    names = [(f[b"name"].decode(), json.loads(f[b"payload"])) for _, f in r.xrevrange("ct.events", count=200)]
    assert any(n == "ticket.claimed_fixed" and p["ticket_id"] == tid for n, p in names)
    # TODO(H4): assert solicitation.ranked for tid arrives within 10 s once M2's consumer is live.
