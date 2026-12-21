"""M1 API flow tests (SQLite + fakeredis). IDs in test names refer to the M1 verification checklist."""
from __future__ import annotations

import io
import json
import uuid
from datetime import timedelta

import pytest
from app.core.db import sessionmaker, utcnow
from app.core.events import STREAM, consume_once, ensure_group, relay_outbox
from app.core.redis import get_redis
from civictrack_contracts import EventName, EvidenceOut, TicketOut
from sqlalchemy import func, select
from tests.conftest import BASE_LAT, BASE_LON, World, build_world, citizen, report_body

pytestmark = pytest.mark.m1


async def _stream_events(name: str | None = None) -> list[dict]:
    await relay_outbox()
    out = []
    for _sid, f in await get_redis().xrange(STREAM):
        d = {k.decode(): v.decode() for k, v in f.items()}
        d["payload"] = json.loads(d["payload"])
        if name is None or d["name"] == name:
            out.append(d)
    return out


async def _report(client, w: World, i: int = 0, **kw) -> tuple[dict, str]:
    h = await citizen(client)
    r = await client.post("/v1/ingest/report", json=report_body(w.assets[i], **kw), headers=h)
    assert r.status_code in (200, 201), r.text
    return r.json(), r.headers.get("X-CT-Ticket-Id", "")


async def _photo(client, headers) -> str:
    from PIL import Image

    r = await client.post("/v1/media/uploads", json={"content_type": "image/jpeg"}, headers=headers)
    mid = r.json()["media_id"]
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (120, 80, 40)).save(buf, format="JPEG")
    assert (await client.put(f"/v1/media/{mid}/blob", content=buf.getvalue(), headers=headers)).status_code == 204
    assert (await client.post(f"/v1/media/{mid}/complete", headers=headers)).json()["status"] == "ready"
    return mid


async def _to_verifying(client, w: World, i: int = 0) -> str:
    _, tid = await _report(client, w, i)
    tech = {"Authorization": f"Bearer {w.tech_tokens[0]}"}
    assert (await client.post(f"/v1/tickets/{tid}/assign", json={"technician_id": str(w.technicians[0])},
                              headers=w.h("dispatcher"))).status_code == 200
    assert (await client.post(f"/v1/tickets/{tid}/accept", headers=tech)).status_code == 200
    mid = await _photo(client, tech)
    r = await client.post(f"/v1/tickets/{tid}/claim-fixed", headers=tech, json={
        "client_event_id": f"proof-{uuid.uuid4().hex[:10]}", "media_ids": [mid],
        "geom": {"lon": BASE_LON + 0.002 * i, "lat": BASE_LAT}, "gps_accuracy_m": 8, "t": "2026-12-18T07:00:00Z",
        "parts": ["motor_capacitor"]})
    assert r.status_code == 200, r.text
    assert r.json()["ticket"]["state"] == "VERIFYING"
    return tid


# ============================================================================================ IT-01 / V06..V09
async def test_report_creates_triaged_ticket_it01(client, world):
    ev, tid = await _report(client, world)
    EvidenceOut.model_validate(ev)
    r = await client.get(f"/v1/tickets/{tid}", headers=world.h("dispatcher"))
    t = TicketOut.model_validate(r.json())
    assert t.state == "TRIAGED" and t.fault_code == "PUMP_FAILURE" and t.severity == 4 and t.priority > 0
    names = [e["name"] for e in await _stream_events()]
    assert {"evidence.added", "report.received", "ticket.opened", "ticket.state_changed"} <= set(names)
    evs = (await client.get(f"/v1/tickets/{tid}/events", headers=world.h("dispatcher"))).json()
    assert [(e["from_state"], e["to_state"]) for e in evs] == [(None, "REPORTED"), ("REPORTED", "TRIAGED")]


async def test_idempotent_ingest_v06(client, world):
    h = await citizen(client)
    body = report_body(world.assets[0], cid="dev-idem-0001")
    codes = [(await client.post("/v1/ingest/report", json=body, headers=h)) for _ in range(3)]
    assert [c.status_code for c in codes] == [201, 200, 200]
    assert [c.headers.get("Idempotent-Replay") for c in codes] == [None, "true", "true"]
    assert len({c.json()["id"] for c in codes}) == 1
    from app.domains.channels.models import Evidence

    async with sessionmaker()() as s:
        assert (await s.execute(select(func.count()).select_from(Evidence))).scalar() == 1


async def test_integrity_weights_v07(client, world):
    far, _ = await _report(client, world, lat=BASE_LAT + 0.018)  # ~2 km
    near, _ = await _report(client, world, lat=BASE_LAT + 0.00018)  # ~20 m
    acc, _ = await _report(client, world, lat=BASE_LAT + 0.00018, acc=500)
    assert (far["integrity_weight"], near["integrity_weight"], acc["integrity_weight"]) == (0.3, 1.0, 0.3)
    assert "remote_origin" in far["flags"] and "remote_origin" not in near["flags"] and "remote_origin" in acc["flags"]


async def test_rate_limit_v08(client, world):
    h = await citizen(client)
    outs = [(await client.post("/v1/ingest/report", json=report_body(world.assets[0]), headers=h)).json()
            for i in range(6)]
    assert all(o["integrity_weight"] == 1.0 for o in outs[:5])
    assert outs[5]["integrity_weight"] == 0.1 and "rate_limited" in outs[5]["flags"]


async def test_dedup_v09(client, world):
    _, t1 = await _report(client, world)
    _, t2 = await _report(client, world)
    assert t1 == t2
    page = (await client.get(f"/v1/tickets?asset_id={world.assets[0]}", headers=world.h("dispatcher"))).json()
    assert page["total"] == 1
    from app.domains.channels.models import Evidence

    async with sessionmaker()() as s:
        n = (await s.execute(select(func.count()).select_from(Evidence).where(Evidence.ticket_id == uuid.UUID(t1))))
        assert n.scalar() == 2


# ============================================================================================ auth V05
async def test_roles_v05(client, world):
    cit = await citizen(client)
    _, tid = await _report(client, world)
    wrong = [("GET", f"/v1/tickets/{tid}", cit), ("POST", "/v1/dispatch/run", world.h("panchayat")),
             ("POST", "/v1/assets", world.h("mitra")), ("GET", f"/v1/districts/{world.district}/summary", cit),
             ("POST", f"/v1/tickets/{tid}/assign", {"Authorization": f"Bearer {world.tech_tokens[0]}"})]
    for m, path, h in wrong:
        r = await client.request(m, path, headers=h, json={"technician_id": str(world.technicians[0])})
        assert r.status_code == 403, (path, r.status_code, r.text)
    right = [("GET", f"/v1/tickets/{tid}", world.h("dispatcher")), ("POST", "/v1/dispatch/run", world.h("dispatcher")),
             ("GET", f"/v1/districts/{world.district}/summary", world.h("district")),
             ("GET", f"/v1/assets/{world.assets[0]}/passport", world.h("district")),
             ("GET", "/v1/me", cit)]
    for m, path, h in right:
        r = await client.request(m, path, headers=h)
        assert r.status_code == 200, (path, r.status_code, r.text)


async def test_login_and_refresh(client, world):
    r = await client.post("/v1/auth/login", json={"username": "dispatcher", "password": "password123"})
    assert r.status_code == 200
    r2 = await client.post("/v1/auth/refresh", json={"refresh_token": r.json()["refresh_token"]})
    assert r2.status_code == 200 and r2.json()["role"] == "dispatcher"
    assert (await client.post("/v1/auth/login", json={"username": "dispatcher", "password": "nope"})).status_code == 401
    me = await client.get("/v1/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"})
    assert me.json()["username"] == "dispatcher"


async def test_otp_flow(client, world):
    r = await client.post("/v1/auth/otp/request", json={"phone": "+91 98450 12345"})
    otp = r.json()["dev_otp"]
    bad = await client.post("/v1/auth/otp/verify", json={"phone": "9845012345", "otp": "000000" if otp != "000000"
                                                         else "111111"})
    assert bad.status_code == 401
    ok = await client.post("/v1/auth/otp/verify", json={"phone": "9845012345", "otp": otp})
    assert ok.status_code == 200 and ok.json()["role"] == "citizen"


# ============================================================================================ claim / verify
async def test_claim_requires_proof_v14(client, world):
    _, tid = await _report(client, world)
    tech = {"Authorization": f"Bearer {world.tech_tokens[0]}"}
    await client.post(f"/v1/tickets/{tid}/assign", json={"technician_id": str(world.technicians[0])},
                      headers=world.h("dispatcher"))
    await client.post(f"/v1/tickets/{tid}/accept", headers=tech)
    base = {"client_event_id": "proof-nophoto", "t": "2026-12-18T07:00:00Z"}
    r1 = await client.post(f"/v1/tickets/{tid}/claim-fixed", headers=tech,
                           json=base | {"geom": {"lon": BASE_LON, "lat": BASE_LAT}})
    mid = await _photo(client, tech)
    r2 = await client.post(f"/v1/tickets/{tid}/claim-fixed", headers=tech, json=base | {"media_ids": [mid]})
    assert r1.status_code == 422 and r2.status_code == 422
    other = {"Authorization": f"Bearer {world.tech_tokens[1]}"}
    r3 = await client.post(f"/v1/tickets/{tid}/claim-fixed", headers=other,
                           json=base | {"media_ids": [mid], "geom": {"lon": BASE_LON, "lat": BASE_LAT}})
    assert r3.status_code == 403


async def test_claim_not_closure_it02(client, world):
    tid = await _to_verifying(client, world)
    ev = (await _stream_events("ticket.claimed_fixed"))[-1]["payload"]
    assert ev["ticket_id"] == tid and ev["technician_id"] == str(world.technicians[0]) and ev["window_ends_at"]
    t = (await client.get(f"/v1/tickets/{tid}", headers=world.h("dispatcher"))).json()
    assert t["state"] == "VERIFYING"


async def _emit(name: EventName, payload: dict, event_id: str | None = None) -> str:
    from app.core.events import _envelope

    eid = event_id or str(uuid.uuid4())
    await get_redis().xadd(STREAM, _envelope(name.value, payload, eid, utcnow(), None))
    return eid


async def _run_m1_consumer() -> int:
    from app.workers.run_consumers import load_consumers

    load_consumers()
    await ensure_group("m1")
    n = 0
    while True:
        k = await consume_once("m1", block_ms=10)
        n += k
        if k == 0:
            return n


async def test_verified_close_and_ledger_it03(client, world):
    tid = await _to_verifying(client, world)
    await ensure_group("m1")
    await relay_outbox()
    await _emit(EventName.VERIFICATION_DECIDED, {"ticket_id": tid, "action": "close_verified", "p_good": 0.97,
                                                 "n_effective_votes": 2.0})
    await _run_m1_consumer()
    t = (await client.get(f"/v1/tickets/{tid}", headers=world.h("dispatcher"))).json()
    assert t["state"] == "VERIFIED_CLOSED"
    led = (await client.get(f"/v1/ledger/entries?kind=ticket_closure&ref_id={tid}", headers=world.h("district")))
    assert len(led.json()) == 1
    v = (await client.get("/v1/ledger/verify", headers=world.h("district"))).json()
    assert v["valid"] is True


async def test_reopen_keeps_sla_and_reassigns_it04_v11(client, world):
    tid = await _to_verifying(client, world)
    before = (await client.get(f"/v1/tickets/{tid}", headers=world.h("dispatcher"))).json()
    await ensure_group("m1")
    await relay_outbox()
    await _emit(EventName.VERIFICATION_DECIDED, {"ticket_id": tid, "action": "reopen_escalate", "p_good": 0.1,
                                                 "n_effective_votes": 2.0})
    await _run_m1_consumer()
    after = (await client.get(f"/v1/tickets/{tid}", headers=world.h("dispatcher"))).json()
    assert after["sla_deadline"] == before["sla_deadline"]
    assert after["escalation_level"] == before["escalation_level"] + 1
    assert after["state"] == "ASSIGNED"
    assert after["assigned_technician_id"] == str(world.technicians[1])  # escalated to another technician
    states = [e["to_state"] for e in (await client.get(f"/v1/tickets/{tid}/events", headers=world.h("dispatcher"))).json()]
    assert "REOPENED" in states


async def test_event_idempotency_v25(client, world):
    tid = await _to_verifying(client, world)
    await ensure_group("m1")
    await relay_outbox()
    eid = str(uuid.uuid4())
    for _ in range(3):
        await _emit(EventName.VERIFICATION_DECIDED, {"ticket_id": tid, "action": "reopen_escalate", "p_good": 0.1,
                                                     "n_effective_votes": 2.0}, event_id=eid)
    await _run_m1_consumer()
    t = (await client.get(f"/v1/tickets/{tid}", headers=world.h("dispatcher"))).json()
    assert t["escalation_level"] == 1
    evs = (await client.get(f"/v1/tickets/{tid}/events", headers=world.h("dispatcher"))).json()
    assert sum(e["to_state"] == "REOPENED" for e in evs) == 1
    # audit.sampled replay -> one task
    aid = str(uuid.uuid4())
    for _ in range(3):
        await _emit(EventName.AUDIT_SAMPLED, {"audit_id": aid, "ticket_id": tid, "stratum": "pch-a"},
                    event_id=str(uuid.uuid4()))
    await _run_m1_consumer()
    from app.domains.channels.models import VolunteerTask

    async with sessionmaker()() as s:
        assert (await s.execute(select(func.count()).select_from(VolunteerTask))).scalar() == 1


async def test_unverified_is_distinct_it05_v13(client, world):
    from app.domains.ticketing.jobs import verification_window_job

    tid = await _to_verifying(client, world)
    assert (await verification_window_job(utcnow() + timedelta(hours=71)))["expired"] == 0
    assert (await verification_window_job(utcnow() + timedelta(hours=73)))["expired"] == 1
    t = (await client.get(f"/v1/tickets/{tid}", headers=world.h("dispatcher"))).json()
    assert t["state"] == "UNVERIFIED_CLOSED"
    k = (await client.get(f"/v1/panchayats/{world.panchayats[0]}/dashboard", headers=world.h("district"))).json()
    assert k["n_unverified"] == 1 and k["n_verified"] == 0 and k["verified_closure_rate"] == 0.0
    sc = [e["payload"] for e in await _stream_events("ticket.state_changed")]
    assert any(p["to_state"] == "UNVERIFIED_CLOSED" for p in sc)


async def test_delay_cause_pause_v12(client, world):
    from app.domains.ticketing.models import Ticket

    _, tid = await _report(client, world)
    tech = {"Authorization": f"Bearer {world.tech_tokens[0]}"}
    await client.post(f"/v1/tickets/{tid}/assign", json={"technician_id": str(world.technicians[0])},
                      headers=world.h("dispatcher"))
    await client.post(f"/v1/tickets/{tid}/accept", headers=tech)
    s0 = (await client.post(f"/v1/tickets/{tid}/delay-cause", json={"cause": "parts", "reason": "capacitor"},
                            headers=tech)).json()
    assert s0["pausing_now"] is True
    async with sessionmaker()() as s:  # pretend the pause started 18 h ago
        t = await s.get(Ticket, uuid.UUID(tid))
        t.delay_started_at = utcnow() - timedelta(hours=18)
        await s.commit()
    s1 = (await client.post(f"/v1/tickets/{tid}/delay-cause", json={"cause": "none"}, headers=tech)).json()
    assert s1["paused_h"] == pytest.approx(18, abs=0.01)
    eff = (s1["effective_deadline"], s1["sla_deadline"])
    from datetime import datetime

    d = datetime.fromisoformat(eff[0]) - datetime.fromisoformat(eff[1])
    assert abs(d.total_seconds() / 3600 - 18) < 0.01
    k = (await client.get(f"/v1/panchayats/{world.panchayats[0]}/dashboard", headers=world.h("district"))).json()
    assert k["delay_cause_mix"]["parts"] == 1.0
    bad = await client.post(f"/v1/tickets/{tid}/delay-cause", json={"cause": "budget"}, headers=tech)
    assert bad.status_code == 422  # reason required


async def test_sla_scan_escalates(client, world):
    from app.domains.ticketing.jobs import sla_scan_job

    _, tid = await _report(client, world)
    out = await sla_scan_job(utcnow() + timedelta(hours=9))  # assignment stage (8 h) missed
    assert out["escalated"] == 1
    t = (await client.get(f"/v1/tickets/{tid}", headers=world.h("dispatcher"))).json()
    assert t["escalation_level"] == 1
    assert (await sla_scan_job(utcnow() + timedelta(hours=9)))["escalated"] == 0  # once per overdue crossing


# ============================================================================================ dispatch V15
async def test_dispatch_run_v15(client, db):
    w = await build_world(n_assets=50, n_tech=10, tech_capacity=5)
    for i in range(50):
        await _report(client, w, i)
    r = await client.post("/v1/dispatch/run", headers=w.h("dispatcher"))
    out = r.json()
    assert r.status_code == 200
    assert len(out["assigned"]) + len(out["unassigned"]) == 50
    assert out["total_cost"] <= out["baseline_greedy_cost"] + 1e-6
    page = (await client.get("/v1/tickets?state=ASSIGNED&limit=1000", headers=w.h("dispatcher"))).json()
    assert page["total"] == len(out["assigned"])
    q = await client.get("/v1/dispatch/queue", headers={"Authorization": f"Bearer {w.tech_tokens[0]}"})
    assert q.status_code == 200 and all(t["assigned_technician_id"] == str(w.technicians[0]) for t in q.json())


# ============================================================================================ channels V16/V17
async def _code(world: World, i: int = 0) -> str:
    from app.domains.registry.models import Asset

    async with sessionmaker()() as s:
        return (await s.get(Asset, world.assets[i])).short_code


SECRET = {"X-CT-Webhook-Secret": "dev-only-webhook-secret"}


async def test_sms_webhook_v16_it11(client, world):
    from app.domains.channels.sms import get_gateway

    code = await _code(world)
    assert (await client.post("/v1/channels/sms/webhook", json={"from": "9845000001", "text": "x"})).status_code == 401
    outs = []
    for i in range(10):
        verb = ["FAULT", "FAULT PUMP", "OK", "BAD"][i % 4]
        r = await client.post("/v1/channels/sms/webhook", headers=SECRET,
                              json={"from": f"98450000{i:02d}", "text": f"ATM {code} {verb}", "id": f"m{i}"})
        assert r.status_code == 200, r.text
        outs.append(r.json())
    for i in range(10):
        r = await client.post("/v1/channels/sms/webhook", headers=SECRET,
                              json={"from": f"98451000{i:02d}", "text": ["hi", "ATM", "ATM XX FAULT", "ನೀರು"][i % 4]})
        assert r.status_code == 200 and r.json()["action"] in ("help", "unknown_code")
    assert sum(o["action"] in ("report", "vote") for o in outs) == 10
    page = (await client.get(f"/v1/tickets?asset_id={world.assets[0]}", headers=world.h("dispatcher"))).json()
    assert page["total"] == 1
    sent = get_gateway().sent
    assert len(sent) == 20 and any("ATM <CODE> FAULT" in t for _, t, _ in sent)
    assert any("ಀ" <= ch <= "೿" for _, t, _ in sent for ch in t)  # Kannada help for Kannada SMS
    from app.domains.channels.models import Evidence

    async with sessionmaker()() as s:
        chans = set((await s.execute(select(Evidence.channel))).scalars())
        assert chans == {"sms"}
    # replay of the same vendor message id is idempotent
    r = await client.post("/v1/channels/sms/webhook", headers=SECRET,
                          json={"from": "9845000000", "text": f"ATM {code} FAULT", "id": "m0"})
    assert r.json().get("replay") is True


async def test_ivr_flow_v17(client, world):
    from app.domains.registry.qr import keypad_digits

    code = await _code(world, 1)
    r = (await client.post("/v1/channels/ivr/webhook", headers=SECRET,
                           json={"event": "missed_call", "from": "9845099999"})).json()
    assert r["prompt_key"] == "ivr.enter_code"
    r = (await client.post("/v1/channels/ivr/webhook", headers=SECRET,
                           json={"event": "dtmf", "session_id": r["sid"], "digits": keypad_digits(code) + "#"})).json()
    assert r["prompt_key"] == "ivr.menu"
    r = (await client.post("/v1/channels/ivr/webhook", headers=SECRET,
                           json={"event": "dtmf", "session_id": r["sid"], "digits": "1"})).json()
    assert r["prompt_key"] == "ivr.thanks_report" and r["hangup"]
    # same caller, ticket in VERIFYING after a claim -> callback binds to the ticket -> 3 = still broken
    from app.domains.ticketing.models import Ticket

    async with sessionmaker()() as s:
        t = (await s.execute(select(Ticket).where(Ticket.asset_id == world.assets[1]))).scalar_one()
        tid = str(t.id)
    tech = {"Authorization": f"Bearer {world.tech_tokens[0]}"}
    await client.post(f"/v1/tickets/{tid}/assign", json={"technician_id": str(world.technicians[0])},
                      headers=world.h("dispatcher"))
    await client.post(f"/v1/tickets/{tid}/accept", headers=tech)
    mid = await _photo(client, tech)
    await client.post(f"/v1/tickets/{tid}/claim-fixed", headers=tech, json={
        "client_event_id": "proof-ivr-0001", "media_ids": [mid], "geom": {"lon": BASE_LON + 0.002, "lat": BASE_LAT},
        "gps_accuracy_m": 5, "t": "2026-12-18T07:00:00Z"})
    r = (await client.post("/v1/channels/ivr/webhook", headers=SECRET,
                           json={"event": "missed_call", "from": "9845099999"})).json()
    assert r["prompt_key"] == "ivr.menu_ticket"
    r = (await client.post("/v1/channels/ivr/webhook", headers=SECRET,
                           json={"event": "dtmf", "session_id": r["sid"], "digits": "3"})).json()
    assert r["prompt_key"] == "ivr.thanks_vote"
    from app.domains.channels.models import Evidence

    async with sessionmaker()() as s:
        v = (await s.execute(select(Evidence).where(Evidence.kind == "citizen_confirmation"))).scalar_one()
        assert (v.vote, v.channel, str(v.ticket_id)) == ("broken", "ivr", tid)
        assert "reporter_linked" in v.flags


# ============================================================================================ media V18 / consent V28
async def test_media_privacy_v18(client, world):
    import numpy as np
    from app.core.storage import get_storage
    from app.domains.channels.media import blur_boxes, process
    from app.domains.registry.models import MediaObject
    from PIL import Image

    img = Image.new("RGB", (400, 300), (200, 180, 160))
    exif = Image.Exif()
    exif[0x8825] = {2: (13, 13, 13), 4: (77, 27, 0)}  # GPSInfo
    exif[0x010F] = "PhoneMaker"
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes())
    raw = buf.getvalue()
    assert Image.open(io.BytesIO(raw)).getexif()
    d = process(raw)
    out = Image.open(io.BytesIO(d.image))
    assert not out.getexif() and "exif" not in out.info
    # blur really changes pixels inside a face box and nowhere else
    arr = np.random.default_rng(1).integers(0, 255, (200, 200, 3), dtype=np.uint8)
    b = blur_boxes(arr, [(80, 80, 40, 40)])
    assert not np.array_equal(b[80:120, 80:120], arr[80:120, 80:120]) and np.array_equal(b[:40, :40], arr[:40, :40])
    # end-to-end: original deleted, derivative flagged
    tech = {"Authorization": f"Bearer {world.tech_tokens[0]}"}
    r = await client.post("/v1/media/uploads", json={"content_type": "image/jpeg"}, headers=tech)
    mid = r.json()["media_id"]
    await client.put(f"/v1/media/{mid}/blob", content=raw, headers=tech)
    res = (await client.post(f"/v1/media/{mid}/complete", headers=tech)).json()
    assert res["status"] == "ready"
    async with sessionmaker()() as s:
        m = await s.get(MediaObject, uuid.UUID(mid))
        assert m.blurred and m.exif_stripped and m.original_key is None
    assert not get_storage().exists(f"originals/{mid}")
    # non-images are rejected
    r = await client.post("/v1/media/uploads", json={"content_type": "image/png"}, headers=tech)
    bad = r.json()["media_id"]
    await client.put(f"/v1/media/{bad}/blob", content=b"<script>alert(1)</script>", headers=tech)
    assert (await client.post(f"/v1/media/{bad}/complete", headers=tech)).json()["status"] == "rejected"


async def test_consent_gate_v28(client, world):
    h = await citizen(client)
    body = {"client_event_id": "sig-0000001", "kind": "signal_sample", "asset_id": str(world.assets[0]),
            "channel": "qr_pwa", "t": "2026-12-18T05:00:00Z", "value": {"bars_reported": 2}}
    assert (await client.post("/v1/ingest/evidence", json=body, headers=h)).status_code == 403
    c = (await client.post("/v1/consents", json={"purpose": "signal_sample", "text_version": "v1"}, headers=h)).json()
    ok = await client.post("/v1/ingest/evidence", json=body | {"value": {"consent_id": c["id"]}}, headers=h)
    assert ok.status_code == 201
    await client.post(f"/v1/consents/{c['id']}/revoke", headers=h)
    again = await client.post("/v1/ingest/evidence", headers=h,
                              json=body | {"client_event_id": "sig-0000002", "value": {"consent_id": c["id"]}})
    assert again.status_code == 403
    from app.domains.channels.models import Evidence

    async with sessionmaker()() as s:
        e = (await s.execute(select(Evidence).where(Evidence.kind == "signal_sample"))).scalar_one()
        assert e.lon is None and e.lat is None
    # other people's consent ids are refused
    h2 = await citizen(client)
    c2 = (await client.post("/v1/consents", json={"purpose": "signal_sample", "text_version": "v1"}, headers=h2)).json()
    r = await client.post("/v1/ingest/evidence", headers=h,
                          json=body | {"client_event_id": "sig-0000003", "value": {"consent_id": c2["id"]}})
    assert r.status_code == 403


# ============================================================================================ ledger / pack V20 V21
async def test_ledger_tamper_and_evidence_pack_v20_v21(client, world, tmp_path):
    import subprocess
    import sys

    from app.core.ledger_repo import ledger_session
    from app.core.models import LedgerEntryRow

    async with ledger_session() as led:
        for i in range(5):
            await led.append("test", f"r{i}", {"i": i, "ok": True})
        dec = await led.append("decision_card", "dec-1", {"decision_id": "dec-1", "actions": []})
    r = await client.get("/v1/evidence-packs/dec-1.zip", headers=world.h("district"))
    assert r.status_code == 200
    p = tmp_path / "pack.zip"
    p.write_bytes(r.content)
    script = str(__import__("pathlib").Path(__file__).resolve().parents[3] / "scripts" / "verify_pack.py")
    out = subprocess.run([sys.executable, script, str(p)], capture_output=True, text=True)
    assert out.stdout.strip() == "VALID", out.stdout + out.stderr
    # the verify.py shipped inside the pack works on the extracted folder
    import zipfile

    zipfile.ZipFile(p).extractall(tmp_path / "x")
    out = subprocess.run([sys.executable, "verify.py", "."], cwd=tmp_path / "x", capture_output=True, text=True)
    assert out.stdout.strip() == "VALID"
    # tamper one byte of a stored payload (on PostgreSQL the trigger blocks this; SQLite lets us simulate it)
    async with sessionmaker()() as s:
        row = await s.get(LedgerEntryRow, 2)
        row.payload_bytes = bytes(row.payload_bytes).replace(b"true", b"trux")
        await s.commit()
    v = (await client.get("/v1/ledger/verify", headers=world.h("district"))).json()
    assert v["valid"] is False and v["first_bad_seq"] == 2
    r = await client.get("/v1/evidence-packs/dec-1.zip", headers=world.h("district"))
    p.write_bytes(r.content)
    out = subprocess.run([sys.executable, script, str(p)], capture_output=True, text=True)
    assert out.stdout.startswith("INVALID first_bad_seq=2")
    assert dec.seq == 5


# ============================================================================================ passport V22
async def test_passport_recurring_v22(client, world):
    from app.domains.ticketing.jobs import verification_window_job

    for _ in range(3):
        await _to_verifying(client, world, 2)
        await verification_window_job(utcnow() + timedelta(hours=73))
    p = (await client.get(f"/v1/assets/{world.assets[2]}/passport", headers=world.h("district"))).json()
    assert p["recurring_failure"] is True and len(p["tickets"]) == 3
    assert p["mttr_h"] is not None and p["mtbf_h"] is not None
    assert len(p["ledger_proofs"]) == 3 and p["parts"] == ["motor_capacitor"]
    assert p["verification_outcomes"]["UNVERIFIED_CLOSED"] == 3


# ============================================================================================ solicitation V24
async def test_solicitation_delivery_v24(client, world):
    from app.domains.channels.models import ChannelMessage, VolunteerTask
    from app.domains.channels.service import rater_for_phone

    tid = await _to_verifying(client, world)
    async with sessionmaker()() as s:
        reporter = await rater_for_phone(s, "9845011111")
        verifier = await rater_for_phone(s, "9845022222")
        await s.commit()
        rid, vid = str(reporter.id), str(verifier.id)
    await ensure_group("m1")
    await relay_outbox()
    targets = [{"ticket_id": tid, "rater_id": rid, "kind": "original_reporter", "priority": 1.0},
               {"ticket_id": tid, "rater_id": vid, "kind": "nearby_verifier", "priority": 0.8},
               {"ticket_id": tid, "rater_id": None, "kind": "water_mitra", "priority": 0.5}]
    await _emit(EventName.SOLICITATION_RANKED, {"ticket_id": tid, "targets": targets})
    await _run_m1_consumer()
    async with sessionmaker()() as s:
        msgs = (await s.execute(select(ChannelMessage).where(ChannelMessage.purpose == "solicitation"))).scalars().all()
        tasks = (await s.execute(select(VolunteerTask))).scalars().all()
        assert {m.channel for m in msgs} == {"ivr", "sms"} and len(tasks) == 1
        assert tasks[0].kind == "asset_recheck" and tasks[0].assigned_to == world.users["mitra"]
    for _ in range(3):  # throttle: max 3 per rater per ticket
        await _emit(EventName.SOLICITATION_RANKED, {"ticket_id": tid, "targets": targets[1:2]})
    await _run_m1_consumer()
    async with sessionmaker()() as s:
        n = (await s.execute(select(func.count()).select_from(ChannelMessage).where(
            ChannelMessage.purpose == "solicitation", ChannelMessage.rater_id == uuid.UUID(vid)))).scalar()
        assert n == 3


async def test_quiet_hours():
    from datetime import UTC, datetime

    from app.domains.channels.service import in_quiet_hours, next_allowed

    late = datetime(2026, 12, 18, 16, 30, tzinfo=UTC)  # 22:00 IST
    assert in_quiet_hours(late) and not in_quiet_hours(datetime(2026, 12, 18, 6, tzinfo=UTC))
    assert next_allowed(late) == datetime(2026, 12, 19, 1, 30, tzinfo=UTC)  # 07:00 IST


async def test_closure_audit_conflict_of_interest(client, world):
    tid = await _to_verifying(client, world)  # ticket in pch-a; auditor (pch-a) is excluded, auditor_b assigned
    await ensure_group("m1")
    await relay_outbox()
    aid = str(uuid.uuid4())
    await _emit(EventName.AUDIT_SAMPLED, {"audit_id": aid, "ticket_id": tid, "stratum": "pch-a"})
    await _run_m1_consumer()
    from app.domains.channels.models import VolunteerTask

    async with sessionmaker()() as s:
        task = (await s.execute(select(VolunteerTask))).scalar_one()
        assert task.kind == "closure_audit" and task.assigned_to == world.users["auditor_b"]
    r = await client.post(f"/v1/tasks/{task.id}/complete", json={"still_broken": True},
                          headers=world.h("auditor_b"))
    assert r.status_code == 200 and r.json()["status"] == "completed"
    ev = (await _stream_events("audit.recorded"))[-1]["payload"]
    assert ev == ev | {"audit_id": aid, "ticket_id": tid, "still_broken": True}


async def test_voi_tasks_and_completion(client, world):
    await ensure_group("m1")
    did, task_id = str(uuid.uuid4()), str(uuid.uuid4())
    await _emit(EventName.VOI_TASKS_PROPOSED, {"decision_id": did, "tasks": [
        {"task_id": task_id, "kind": "asset_recheck", "target_kind": "asset", "target_id": str(world.assets[3]),
         "geom": {"lon": BASE_LON, "lat": BASE_LAT}, "value_score": 2.5, "cost_est_inr": 50}]})
    await _run_m1_consumer()
    tasks = (await client.get("/v1/tasks", headers=world.h("mitra"))).json()
    assert [t["id"] for t in tasks] == [task_id]
    body = {"evidence": {"client_event_id": "task-ev-0001", "kind": "citizen_confirmation",
                         "asset_id": str(world.assets[3]), "channel": "qr_pwa", "t": "2026-12-18T05:00:00Z",
                         "vote": "works", "geom": {"lon": BASE_LON + 0.006, "lat": BASE_LAT}, "gps_accuracy_m": 9}}
    r = await client.post(f"/v1/tasks/{task_id}/complete", json=body, headers=world.h("mitra"))
    assert r.status_code == 200, r.text
    ev = (await _stream_events("volunteer_task.completed"))[-1]["payload"]
    assert ev["task_id"] == task_id and ev["decision_id"] == did


# ============================================================================================ outbox chaos V26
async def test_outbox_survives_redis_outage_v26(client, world):
    import fakeredis
    from app.core.redis import set_redis

    good = get_redis()

    class Down(fakeredis.FakeAsyncRedis):
        async def xadd(self, *a, **k):  # type: ignore[override]
            raise ConnectionError("redis down")

    set_redis(Down(server=fakeredis.FakeServer()))
    try:
        ids = []
        for i in range(4):
            _, tid = await _report(client, world, i)
            ids.append(tid)
        for tid in ids:  # 4 tickets x (REPORTED, TRIAGED) + assign = 3 transitions each, 12 total ...
            await client.post(f"/v1/tickets/{tid}/assign", json={"technician_id": str(world.technicians[0])},
                              headers=world.h("dispatcher"))
    finally:
        set_redis(good)
    assert await good.xlen(STREAM) == 0
    await relay_outbox()
    sc = [e["payload"] for e in await _stream_events("ticket.state_changed")]
    assert len(sc) == 12
    for tid in ids:
        seq = [(p["from_state"], p["to_state"]) for p in sc if p["ticket_id"] == tid]
        assert seq == [(None, "REPORTED"), ("REPORTED", "TRIAGED"), ("TRIAGED", "ASSIGNED")]


# ============================================================================================ retention V27
async def test_retention_v27(client, world):
    from app.domains.channels.service import rater_for_phone
    from app.domains.registry.models import Rater
    from app.domains.ticketing.jobs import retention_job, verification_window_job
    from app.domains.ticketing.models import Ticket

    code = await _code(world, 3)
    await client.post("/v1/channels/sms/webhook", headers=SECRET,
                      json={"from": "9845077777", "text": f"ATM {code} FAULT", "id": "ret-1"})
    async with sessionmaker()() as s:
        r = await rater_for_phone(s, "9845077777")
        t = (await s.execute(select(Ticket).where(Ticket.reporter_rater_id == r.id))).scalar_one()
        rid, h = r.id, r.phone_hash
        await s.commit()
    assert (await retention_job(utcnow() + timedelta(days=200)))["wiped"] == 0  # ticket still open
    async with sessionmaker()() as s:
        t = await s.get(Ticket, t.id)
        t.state, t.closed_at, t.stage = "UNVERIFIED_CLOSED", utcnow() - timedelta(days=91), "none"
        await s.commit()
    assert (await retention_job())["wiped"] == 1
    async with sessionmaker()() as s:
        r = await s.get(Rater, rid)
        assert r.phone_enc is None and r.phone_hash == h
    _ = verification_window_job


# ============================================================================================ SSE V29
async def test_sse_stream_and_resume_v29(client, world):
    from app.core.security import Principal
    from app.core.sse import stream
    from civictrack_contracts import Role

    p = Principal(sub=str(world.users["district"]), role=Role.DISTRICT_OFFICER, kind="staff")
    _, tid = await _report(client, world)
    await relay_outbox()
    all_ids = [sid.decode() for sid, _ in await get_redis().xrange(STREAM)]
    got = []
    async for chunk in stream(p, all_ids[0], block_ms=10, once=True):
        got.append(chunk)
    frames = [c for c in got if c.startswith("id:")]
    assert frames and all("event: ticket.state_changed" in f for f in frames)
    assert all(f"\"ticket_id\": \"{tid}\"" in f for f in frames)
    # citizens never see decision/certificate events
    cit = Principal(sub=str(uuid.uuid4()), role=Role.CITIZEN, kind="citizen")
    from app.core.sse import allowed

    assert not allowed(cit, "decision.created", {}) and allowed(cit, "ticket.state_changed", {})
    assert not allowed(p, "evidence.added", {})


# ============================================================================================ registry
async def test_asset_crud_import_and_qr(client, world):
    h = world.h("district")
    r = await client.post("/v1/assets", headers=h, json={"asset_class": "water_atm", "name": "New ATM",
                                                         "geom": {"lon": 77.46, "lat": 13.23}, "panchayat_id": "pch-a"})
    assert r.status_code == 201
    aid = r.json()["id"]
    assert (await client.patch(f"/v1/assets/{aid}", headers=h, json={"name": "Renamed"})).json()["name"] == "Renamed"
    csv = ("name,asset_class,lon,lat,panchayat_id,install_date\n"
           "A1,water_atm,77.40,13.20,pch-a,2024-01-05\n"
           "A2,rocket,77.40,13.20,pch-a,\n"
           "A3,handpump,500,13.20,pch-z,2024-13-01\n")
    files = {"file": ("a.csv", csv, "text/csv")}
    dry = (await client.post("/v1/assets/import?dry_run=true", headers=h, files=files)).json()
    assert dry["valid"] == 1 and dry["inserted"] == 0 and [e["row"] for e in dry["errors"]] == [3, 4]
    wet = (await client.post("/v1/assets/import?dry_run=false", headers=h, files=files)).json()
    assert wet["inserted"] == 1
    page = (await client.get("/v1/assets?panchayat_id=pch-a&limit=500", headers=h)).json()
    assert page["total"] == 2 + 2  # 2 seeded + new + imported
    pdf = await client.get(f"/v1/qr/{aid}.pdf", headers=h)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    batch = await client.post("/v1/qr/batch", headers=h, json={"panchayat_ids": ["pch-a", "pch-b"]})
    assert batch.headers["content-type"] == "application/zip"
    from app.domains.registry.qr import make_token

    res = (await client.get(f"/v1/qr/resolve/{make_token(uuid.UUID(aid))}")).json()
    assert res["asset_id"] == aid and res["open_ticket_id"] is None
    assert (await client.get("/v1/qr/resolve/ct1.abc.def")).status_code == 404
    assert (await client.delete(f"/v1/assets/{aid}", headers=h)).status_code == 204


async def test_district_summary_and_dashboards(client, world):
    await _to_verifying(client, world)
    await _report(client, world, 1)
    k = (await client.get(f"/v1/districts/{world.district}/summary", headers=world.h("district"))).json()
    assert k["active"] == 2 and k["n_assets"] == 4
    own = await client.get("/v1/panchayats/pch-b/dashboard", headers=world.h("panchayat"))
    assert own.status_code == 403  # panchayat officer of pch-a


# ============================================================================================ seed loader
async def test_seed_loader_idempotent(client, db, tmp_path):
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("seed", Path(__file__).resolve().parents[3] / "scripts" /
                                                  "seed_synthetic.py")
    seed = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(seed)
    bundle = seed.generate(42, 300, 400, tmp_path / "seed-42")
    first = await seed.load(bundle)
    assert first["assets"] == 300 and first["evidence"] == 400 and first["tickets"] >= 5
    assert await seed.load(bundle) == {}  # second run inserts nothing
    r = await client.post("/v1/auth/login", json={"username": "dispatcher", "password": seed.DEMO_PASSWORD})
    assert r.status_code == 200
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    page = (await client.get("/v1/tickets?limit=1", headers=h)).json()
    assert page["total"] == first["tickets"]
    import subprocess
    import sys

    tok = subprocess.run([sys.executable, str(Path(__file__).resolve().parents[3] / "scripts" / "dev_token.py"),
                          "district_officer"], capture_output=True, text=True).stdout.strip()
    me = (await client.get("/v1/me", headers={"Authorization": f"Bearer {tok}"})).json()
    assert me["username"] == "district"  # dev tokens map to the seeded demo users
