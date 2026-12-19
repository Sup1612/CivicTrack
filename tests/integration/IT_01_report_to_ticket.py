"""IT-01 (owner M1): report -> ticket REPORTED->TRIAGED <= 5 s, duplicate report attaches as evidence."""
import time
import uuid


def _report(api, h, a, cid=None):
    lon, lat = a["geom"]["lon"], a["geom"]["lat"]
    return api.post("/v1/ingest/report", headers=h, json={
        "client_event_id": cid or f"it01-{uuid.uuid4().hex[:10]}", "kind": "citizen_report", "asset_id": a["id"],
        "channel": "qr_pwa", "geom": {"lon": lon, "lat": lat}, "gps_accuracy_m": 12,
        "t": "2026-12-18T05:00:00Z", "value": {"fault_code": "PUMP_FAILURE"}})


def test_report_to_triaged_ticket(api, staff, citizen, free_asset):
    t0 = time.monotonic()
    r = _report(api, citizen, free_asset)
    assert r.status_code == 201, r.text
    tid = r.headers["X-CT-Ticket-Id"]
    while time.monotonic() - t0 < 5:
        t = api.get(f"/v1/tickets/{tid}", headers=staff["dispatcher"]).json()
        if t["state"] == "TRIAGED":
            break
        time.sleep(0.2)
    assert t["state"] == "TRIAGED" and time.monotonic() - t0 <= 5
    r2 = _report(api, citizen, free_asset)
    assert r2.headers["X-CT-Ticket-Id"] == tid
    page = api.get(f"/v1/tickets?asset_id={free_asset['id']}&open_only=true", headers=staff["dispatcher"]).json()
    assert page["total"] == 1
