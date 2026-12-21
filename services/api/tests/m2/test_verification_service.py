"""M2 verification service against the REAL event handlers: replay of the synthetic bundle, idempotency, belief paths, jobs."""
from __future__ import annotations

import pytest
import sqlalchemy as sa
from app.domains.verification import service
from app.domains.verification.models import (
    AssetHazardRow,
    RaterReliabilityRow,
    SolicitationRow,
    VerificationDecisionRow,
)
from ct_synth.world import build_world

from . import schema as S
from .conftest import dt
from .loader import insert_evidence, iso, load_static, load_tickets

pytestmark = pytest.mark.m2
SMALL = dict(n_assets=40, n_raters=600, n_habitations=120, n_panchayats=12, days=120)
DEC = {"verified": "close_verified", "reopen": "reopen_escalate"}


async def test_replay_of_synthetic_bundle_matches_offline_protocol(maker, bus):
    """M2-V19: feed the generated evidence through on_claimed_fixed + process_evidence; decisions must equal the generator's."""
    w = build_world(7, SMALL)
    cycle0 = {c["ticket_id"]: c for c in w["sim"]["cycles"] if c["cycle"] == 0}
    by_ticket: dict[str, list[dict]] = {}
    for e in w["sim"]["evidence"]:
        by_ticket.setdefault(e["ticket_id"], []).append(e)
    async with maker() as s:
        await load_static(s, w); await s.commit()
    checked = mismatches = 0; seen = set()
    for t in w["sim"]["tickets"][:150]:
        c = cycle0[t["id"]]
        evs = by_ticket[t["id"]]
        async with maker() as s:
            claim_at = iso(t["history"][[h["state"] for h in t["history"]].index("CLAIMED_FIXED")]["at"])
            await s.execute(sa.insert(S.tickets), [dict(id=t["id"], asset_id=t["asset_id"], state="VERIFYING", fault_code=t["fault_code"], severity=t["severity"], priority=1.0,
                                                         opened_at=iso(t["opened_at"]), sla_deadline=iso(t["sla_deadline"]), escalation_level=0)])
            await s.execute(sa.insert(S.ticket_events), [dict(ticket_id=t["id"], to_state="CLAIMED_FIXED", at=claim_at), dict(ticket_id=t["id"], to_state="VERIFYING", at=claim_at)])
            await s.execute(sa.insert(S.assignments), [dict(ticket_id=t["id"], technician_id=t["technician_id"], solved_at=iso(t["opened_at"]))])
            for e in evs:
                if e["kind"] in ("citizen_report", "technician_proof") and e["value"].get("cycle", 0) == 0:
                    await insert_evidence(s, e)
            ctx = service.Ctx(s, bus, claim_at)
            await service.on_claimed_fixed(ctx, dict(ticket_id=t["id"], asset_id=t["asset_id"], technician_id=t["technician_id"], window_ends_at=claim_at.isoformat()))
            action = None
            for e in sorted((x for x in evs if x["kind"] == "citizen_confirmation" and x["value"]["cycle"] == 0), key=lambda x: (x["t"], x["id"])):
                await insert_evidence(s, e); ctx.now = iso(e["t"])
                await service.process_evidence(ctx, e["id"])
                last = [p for p in bus.of("verification.decided") if p["ticket_id"] == t["id"]]
                if last and last[-1]["action"] != "request_more":
                    action = last[-1]["action"]; break
            await s.commit()
        expected = DEC.get(c["decision"])
        checked += 1; seen.add(c["decision"])
        if action != expected:
            mismatches += 1
    assert checked >= 100 and mismatches == 0 and seen == {"verified", "reopen", "unverified"}
    assert bus.of("solicitation.ranked") and bus.of("belief.updated")


async def _simple_ticket(maker, n_votes_cluster=("a", "b")):
    from civictrack_contracts.enums import EvidenceKind  # noqa: F401
    async with maker() as s:
        await s.execute(sa.insert(S.blocks), [dict(id="b1", district_id="d1")]); await s.execute(sa.insert(S.panchayats), [dict(id="p1", block_id="b1")])
        await s.execute(sa.insert(S.assets), [dict(id="a0000000-0000-4000-8000-000000000001", name="ATM 1", panchayat_id="p1", block_id="b1", install_date=dt(-9999), source_type="borewell", asset_class="water_atm")])
        await s.execute(sa.insert(S.raters), [{"id": f"00000000-0000-4000-8000-00000000000{i}", "rater_class": "citizen"} for i in range(1, 6)])
        await s.execute(sa.insert(S.tickets), [dict(id="11111111-0000-4000-8000-000000000001", asset_id="a0000000-0000-4000-8000-000000000001", state="VERIFYING", fault_code="PUMP_FAILURE",
                                                     severity=4, priority=1.0, opened_at=dt(0), sla_deadline=dt(48), escalation_level=0)])
        await s.execute(sa.insert(S.ticket_events), [dict(ticket_id="11111111-0000-4000-8000-000000000001", to_state="CLAIMED_FIXED", at=dt(10))])
        await s.commit()


def vote(i, v, cluster, t=11.0, flags=()):
    return dict(id=f"e0000000-0000-4000-8000-0000000000{i:02d}", kind="citizen_confirmation", ticket_id="11111111-0000-4000-8000-000000000001", asset_id=None, edge_id=None, cell_id=None,
                rater_id=f"00000000-0000-4000-8000-00000000000{i}", channel="qr_pwa", t=dt(t).isoformat(), vote=v, value={"cycle": 0}, integrity_weight=1.0, flags=list(flags), cluster_key=cluster)


async def test_events_are_idempotent_and_decision_published_once(maker, bus):  # M2-V18
    await _simple_ticket(maker)
    async with maker() as s:
        ctx = service.Ctx(s, bus, dt(12))
        for e in (vote(1, "works", "a", 11), vote(2, "works", "b", 12)):
            await insert_evidence(s, e)
            for _ in range(3):                                   # at-least-once delivery: replay x3
                await service.process_evidence(ctx, e["id"])
        await s.commit()
    acts = [p["action"] for p in bus.of("verification.decided")]
    assert acts == ["request_more", "close_verified"]            # exactly one event per real change
    async with maker() as s:
        b = await service.get_belief(s, "asset", "a0000000-0000-4000-8000-000000000001")
        assert abs(b.p_good - 0.9598) < 0.001 and b.n_effective_votes == pytest.approx(2.0)   # citizen prior 0.80/0.25: logit(0.7)+2*ln(3.2)
        assert (await s.get(VerificationDecisionRow, "11111111-0000-4000-8000-000000000001")).action == "close_verified"


async def test_same_cluster_and_tech_linked_votes_cannot_close(maker, bus):
    await _simple_ticket(maker)
    async with maker() as s:
        ctx = service.Ctx(s, bus, dt(12))
        for e in (vote(1, "works", "same", 11), vote(2, "works", "same", 12), vote(3, "works", "same", 13)):
            await insert_evidence(s, e); await service.process_evidence(ctx, e["id"])
        d = await s.get(VerificationDecisionRow, "11111111-0000-4000-8000-000000000001")
        assert d.action == "request_more" and d.n_effective_votes == pytest.approx(1.0)


async def test_silence_enters_belief_only_when_window_expires(maker, bus):
    await _simple_ticket(maker)
    tid, aid = "11111111-0000-4000-8000-000000000001", "a0000000-0000-4000-8000-000000000001"
    async with maker() as s:
        await insert_evidence(s, dict(vote(1, None, "r", 5), kind="citizen_report", id="e0000000-0000-4000-8000-000000000099", value={}))
        ctx = service.Ctx(s, bus, dt(11))
        await service.on_claimed_fixed(ctx, dict(ticket_id=tid, asset_id=aid, technician_id="t", window_ends_at="x"))
        before = (await service.get_belief(s, "asset", aid)).p_good
        assert before == pytest.approx(0.7, abs=1e-6)                    # technician proof shifts the prior only
        pend = (await s.execute(sa.select(sa.func.count()).select_from(SolicitationRow).where(SolicitationRow.status == "pending"))).scalar()
        assert pend >= 2
        await s.execute(sa.update(S.tickets).values(state="UNVERIFIED_CLOSED"))
        await service.on_state_changed(service.Ctx(s, bus, dt(90)), dict(ticket_id=tid, from_state="VERIFYING", to_state="UNVERIFIED_CLOSED"))
        after = (await service.get_belief(s, "asset", aid)).p_good
        assert after < before                                            # silence is weak evidence against, never for
        assert (await s.execute(sa.select(sa.func.count()).select_from(SolicitationRow).where(SolicitationRow.status == "expired"))).scalar() == pend


async def test_cell_and_edge_beliefs_use_priors_and_class_reliability(maker, bus):
    async with maker() as s:
        await s.execute(sa.insert(S.coverage_cells), [dict(cell_id="r1c1", operator="opA", p_model=0.9)])
        await s.execute(sa.insert(S.flow_edges), [dict(id="edge-1", recon_conf=0.7)])
        ctx = service.Ctx(s, bus, dt(1))
        for i in range(3):
            await insert_evidence(s, dict(id=f"c000000{i}-0000-4000-8000-000000000000", kind="signal_sample", ticket_id=None, asset_id=None, edge_id=None, cell_id="r1c1", rater_id=None,
                                          channel="qr_pwa", t=dt(i).isoformat(), vote=None, value={"signal_ok": False}, integrity_weight=1.0, flags=[], cluster_key=f"dev{i}"))
            await service.process_evidence(ctx, f"c000000{i}-0000-4000-8000-000000000000")
        cell = await service.get_belief(s, "cell", "r1c1")
        assert cell.p_good < 0.2 and cell.n_effective_votes > 2.9                       # three distinct devices say 'no signal'
        await insert_evidence(s, dict(id="d0000000-0000-4000-8000-000000000001", kind="volunteer_photo", ticket_id=None, asset_id=None, edge_id="edge-1", cell_id=None, rater_id=None,
                                      channel="qr_pwa", t=dt(1).isoformat(), vote=None, value={"label": "blocked"}, integrity_weight=1.0, flags=[], cluster_key="v1"))
        await service.process_evidence(ctx, "d0000000-0000-4000-8000-000000000001")
        edge = await service.get_belief(s, "edge", "edge-1")
        assert edge.p_good < 0.7 and edge.ci_low <= edge.p_good <= edge.ci_high
        await insert_evidence(s, dict(id="d0000000-0000-4000-8000-000000000002", kind="technician_proof", ticket_id=None, asset_id=None, edge_id="edge-1", cell_id=None, rater_id=None,
                                      channel="api", t=dt(2).isoformat(), vote=None, value={}, integrity_weight=1.0, flags=[], cluster_key=None))
        before = edge.p_good
        await service.process_evidence(ctx, "d0000000-0000-4000-8000-000000000002")
        assert (await service.get_belief(s, "edge", "edge-1")).p_good == pytest.approx(before)   # proof never votes


async def test_reliability_refit_is_gated_and_constrained(maker, bus):
    w = build_world(11, SMALL)
    async with maker() as s:
        await load_static(s, w)
        ctx = service.Ctx(s, bus, dt(1))
        assert (await service.refit_reliability(ctx, min_votes=10_000))["skipped"] is True          # cold start: class priors stay
        for e in w["sim"]["evidence"]:
            if e["kind"] == "citizen_confirmation":
                await insert_evidence(s, e)
        r = await service.refit_reliability(ctx, min_votes=200)
        assert r["skipped"] is False and r["n_raters"] > 100
        rows = (await s.execute(sa.select(RaterReliabilityRow))).scalars().all()
        assert rows and all(x.tpr > x.fpr for x in rows)


async def test_hazard_refit_and_preventive_candidates(maker, bus):
    from app.domains.scoring import service as sc
    w = build_world(5, dict(SMALL, n_assets=60, days=180))
    async with maker() as s:
        await load_static(s, w); await load_tickets(s, w); await s.commit()
        r = await service.refit_hazards(service.Ctx(s, bus, iso("2026-11-25T00:00:00Z")))
        assert r["skipped"] is False and r["model"] in ("weibull_aft", "cox") and r["n_assets"] == 60
        rows = (await s.execute(sa.select(AssetHazardRow))).scalars().all()
        assert len(rows) == 60 and all(0 <= x.risk_30d <= 1 and x.expected_downtime_days_if_fail > 0 for x in rows)
        cands = await sc.preventive_candidates(s, "demo", limit=20)
        assert len(cands) == 20 and cands[0].kind.value == "preventive_visit"
        key = lambda c: c.payload["risk_30d"] * c.payload["expected_downtime_days_if_fail"] * max(c.payload["pop_served"], 1.0)   # noqa: E731
        assert [key(c) for c in cands] == sorted((key(c) for c in cands), reverse=True)
        assert (await service.refit_hazards(service.Ctx(s, bus, dt(0)), min_events=10**6))["skipped"] is True
