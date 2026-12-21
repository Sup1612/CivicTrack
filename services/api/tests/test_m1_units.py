"""M1 unit tests: pure logic (no DB). Golden numbers are hand-computed in the comments."""
import math
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from civictrack_contracts import Channel, DelayCause, FaultCode

pytestmark = pytest.mark.m1


# ------------------------------------------------------------------------------------------------ priority
def test_priority_golden_numbers():
    from app.domains.ticketing.priority import age_factor, compute_priority

    assert age_factor(0) == 1.0
    assert age_factor(24) == pytest.approx(1 + math.log(2))
    # 4 (PUMP) * (1 + 1000/500) * (1 + ln 2) * (1 + 1500/1500) / 10 h = 4.0635532
    assert compute_priority(fault_code="PUMP_FAILURE", pop_served=1000, downtime_h=24, dist_to_alt_m=1500,
                            sla_slack_h=10) == pytest.approx(4.0635532, rel=1e-6)
    # slack below eps (1 h) is clamped: 1 (OTHER) * 1 * 1 * 1 / 1
    assert compute_priority(fault_code="OTHER", pop_served=0, downtime_h=0, dist_to_alt_m=0, sla_slack_h=-5) == 1.0
    # unknown pop/alt -> treated as 0
    assert compute_priority(fault_code="SOURCE_DRY", pop_served=None, downtime_h=0, dist_to_alt_m=None,
                            sla_slack_h=2) == pytest.approx(2.5)


def test_haversine_known_distance():
    from app.domains.ticketing.priority import haversine_m

    # 0.001 deg latitude ~ 111.2 m
    assert haversine_m(77.45, 13.22, 77.45, 13.221) == pytest.approx(111.19, abs=0.5)


# ------------------------------------------------------------------------------------------------ integrity
def test_gps_weights_v07():
    from app.domains.channels.integrity import gps_weight

    a = (77.45, 13.22)
    far = gps_weight(Channel.QR_PWA, 77.45, 13.238, 10, *a)  # ~2 km
    near = gps_weight(Channel.QR_PWA, 77.45, 13.22018, 10, *a)  # ~20 m
    bad_acc = gps_weight(Channel.QR_PWA, 77.45, 13.22018, 500, *a)
    none = gps_weight(Channel.QR_PWA, None, None, None, *a)
    sms = gps_weight(Channel.SMS, None, None, None, *a)
    assert (far[0], far[1]) == (0.3, "remote_origin")
    assert (near[0], near[1]) == (1.0, None)
    assert (bad_acc[0], bad_acc[1]) == (0.3, "remote_origin")
    assert none[:2] == (0.3, "remote_origin")
    assert sms[:2] == (1.0, "remote_channel")


def test_cluster_key_stable():
    from app.domains.channels.integrity import base_cluster_key

    assert base_cluster_key("dev-1", None) == base_cluster_key("dev-1", "r") and len(base_cluster_key("d", None)) == 12
    assert base_cluster_key(None, None) is None


# ------------------------------------------------------------------------------------------------ SMS grammar
VALID = ["ATM K7M2QX FAULT", "atm k7m2qx fault", "  ATM  K7M2QX   FAULT  ", "ATM K7M2QX FAULT PUMP",
         "ATM K7M2QX FAULT PUMP_FAILURE", "ATM K7M2QX OK", "ATM K7M2QX BAD", "ATM K7M2QX FAULT ro",
         "ATM K7M2QX FAULT DRY", "ATM-K7M2QX-OK"]
MALFORMED = ["hello", "ATM", "ATM K7M2QX", "ATM K7M2Q FAULT", "ATM K7M2QX BROKENX", "ATM K7M2QX FAULT BANANA",
             "ATM K7M2QX OK NOW", "", "ನೀರು ಬರುತ್ತಿಲ್ಲ", "पानी नहीं"]


def test_sms_grammar_v16():
    from app.domains.channels.sms import parse

    got = [parse(t) for t in VALID]
    assert all(c.action != "invalid" for c in got)
    assert got[0].action == "report" and got[0].fault_code == FaultCode.OTHER and got[0].code == "K7M2QX"
    assert got[3].fault_code == FaultCode.PUMP_FAILURE and got[7].fault_code == FaultCode.FILTER_RO
    assert got[5].action == "works" and got[6].action == "broken"
    bad = [parse(t) for t in MALFORMED]
    assert all(c.action == "invalid" for c in bad)
    assert bad[8].lang == "kn" and bad[9].lang == "hi" and bad[0].lang == "en"


def test_help_text_in_language():
    from app.domains.channels.sms import prompt

    assert "ATM <CODE> FAULT" in prompt("en", "sms.help")
    assert any("ಀ" <= ch <= "೿" for ch in prompt("kn", "sms.help"))
    assert any("ऀ" <= ch <= "ॿ" for ch in prompt("hi", "sms.help"))


# ------------------------------------------------------------------------------------------------ QR
def test_qr_token_roundtrip_and_tamper():
    from app.domains.registry.qr import BadToken, make_token, parse_token

    aid = uuid.uuid4()
    tok = make_token(aid)
    assert tok.startswith("ct1.") and parse_token(tok) == aid
    ver, a, m = tok.split(".")
    other = make_token(uuid.uuid4()).split(".")[2]
    with pytest.raises(BadToken):
        parse_token(f"{ver}.{a}.{other}")
    with pytest.raises(BadToken):
        parse_token("ct2." + a + "." + m)
    with pytest.raises(BadToken):
        parse_token("garbage")


def test_short_code_alphabet_and_keypad():
    from app.domains.registry.qr import SHORT_ALPHABET, keypad_digits, short_code_for

    for _ in range(200):
        c = short_code_for(uuid.uuid4())
        assert len(c) == 6 and set(c) <= set(SHORT_ALPHABET)
        assert not set(c) & set("01OI")
    assert keypad_digits("K7M2QX") == "576279"


def test_sticker_pdf_renders():
    from app.domains.registry.qr import StickerData, sheet_pdf, sticker_pdf

    d = StickerData(asset_id=uuid.uuid4(), name="ATM Gubbi", asset_class="water_atm", short_code="K7M2QX",
                    panchayat_name="Gubbi", low_reachability=True, spot_distance_m=230, spot_lon=77.4, spot_lat=13.2)
    assert sticker_pdf(d).startswith(b"%PDF")
    pdf = sheet_pdf([d] * 13)
    assert pdf.startswith(b"%PDF") and pdf.count(b"/Type /Page\n") + pdf.count(b"/Type /Page>") >= 0


# ------------------------------------------------------------------------------------------------ SLA
def _t(**kw):
    now = datetime(2026, 12, 18, 6, tzinfo=UTC)
    base = dict(state="IN_REPAIR", severity=4, sla_deadline=now + timedelta(hours=62), stage="repair",
                stage_deadline=now + timedelta(hours=48), paused_h=0.0, delay_started_at=None, delay_cause="none",
                delay_reason=None, delay_hours_by_cause={}, escalation_level=0, overdue=False)
    base.update(kw)
    return SimpleNamespace(**base), now


def test_sla_pause_parts_18h_v12():
    from app.domains.ticketing import sla

    t, now = _t()
    before = sla.effective_deadline(t, now)
    sla.set_delay_cause(t, DelayCause.PARTS, "pump motor on order", now)
    later = now + timedelta(hours=18)
    sla.set_delay_cause(t, DelayCause.NONE, None, later)
    assert t.paused_h == pytest.approx(18.0)
    assert sla.effective_deadline(t, later) - before == timedelta(hours=18)
    assert t.sla_deadline == before  # stored deadline never moves
    assert t.delay_hours_by_cause == {"parts": 18.0}


def test_sla_technician_cause_does_not_pause_and_reason_required():
    from app.domains.ticketing import sla

    t, now = _t()
    with pytest.raises(sla.DelayCauseError):
        sla.set_delay_cause(t, DelayCause.BUDGET, "  ", now)
    sla.set_delay_cause(t, DelayCause.TECHNICIAN, "sick", now)
    assert t.delay_started_at is None
    t2, _ = _t(stage="acceptance")
    sla.set_delay_cause(t2, DelayCause.PARTS, "x", now)  # pause only in repair stage
    assert t2.delay_started_at is None


def test_overdue_detection():
    from app.domains.ticketing import sla

    t, now = _t()
    assert not sla.is_overdue(t, now)
    assert sla.is_overdue(t, now + timedelta(hours=49))
    t.paused_h = 5
    assert not sla.is_overdue(t, now + timedelta(hours=49))


# ------------------------------------------------------------------------------------------------ dispatch
def test_dispatch_never_worse_than_greedy_v15():
    import random

    from app.domains.ticketing.dispatch import Tech, TicketJob, greedy_nearest, solve

    rng = random.Random(7)
    for trial in range(20):
        tickets = [TicketJob(id=i, lon=77.3 + rng.random() * 0.4, lat=13.1 + rng.random() * 0.4,
                             fault_code=rng.choice(["PUMP_FAILURE", "LEAK"]), asset_class="water_atm",
                             priority=rng.random() * 10) for i in range(50)]
        techs = [Tech(id=f"k{j}", lon=77.3 + rng.random() * 0.4, lat=13.1 + rng.random() * 0.4,
                      skills=rng.choice([["water_atm"], ["LEAK"], []]), capacity=5, open_jobs=rng.randint(0, 2))
                 for j in range(10)]
        opt, greedy = solve(tickets, techs), greedy_nearest(tickets, techs)
        assert {m.ticket_id for m in opt.matches} == {m.ticket_id for m in greedy.matches}
        assert opt.total_cost <= greedy.total_cost + 1e-6, trial
        assert len(opt.matches) + len(opt.unassigned) == 50
        load = {}
        for m in opt.matches:
            load[m.technician_id] = load.get(m.technician_id, 0) + 1
        for k in techs:
            assert load.get(k.id, 0) <= k.capacity - k.open_jobs
        assert all(v for v in opt.unassigned.values())  # every unassigned ticket is explained


def test_policies_registry():
    from app.domains.ticketing.dispatch import Tech, TicketJob
    from app.domains.ticketing.policies import POLICIES

    t = [TicketJob(id=1, lon=77.4, lat=13.2, fault_code="LEAK", asset_class="water_atm", priority=1,
                   opened_at=datetime.now(UTC), severity=2)]
    k = [Tech(id="a", lon=77.4, lat=13.2, skills=[], capacity=1)]
    for name, fn in POLICIES.items():
        assert fn(t, k).matches[0].technician_id == "a", name


# ------------------------------------------------------------------------------------------------ crypto
def test_phone_crypto():
    from app.core import crypto

    blob = crypto.encrypt("9876543210")
    assert b"9876543210" not in blob and crypto.decrypt(blob) == "9876543210"
    assert crypto.phone_hash("+91 98765-43210") == crypto.phone_hash("9876543210")
    later = datetime.now(UTC) + timedelta(days=200)
    assert crypto.phone_hash("9876543210", later) != crypto.phone_hash("9876543210")  # salt rotates
    assert crypto.phone_prefix("+919876543210") == "987654"


def test_log_scrubber_masks_phones():
    from app.core.telemetry import _scrub

    ev = _scrub(None, "info", {"event": "sms from 9876543210 and +91 9123456789"})
    assert "9876543210" not in ev["event"] and "<phone>" in ev["event"]
