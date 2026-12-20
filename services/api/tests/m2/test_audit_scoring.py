"""Audit sampling/certificates and technician scoring through the real services (M2-V13, V14, V21-V25)."""
from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa
from app.domains.audit import service as au
from app.domains.audit.models import AuditCertificateRow, AuditRow, AuditSampleRunRow
from app.domains.scoring import service as sc
from app.domains.scoring.models import TechnicianScoreRow
from app.domains.verification import service as vs
from civictrack_contracts.enums import AuditPopulation
from civictrack_contracts.fakes import FakeLedger
from civictrack_contracts.models import AuditCertificate
from ct_belief import audit as A
from ct_synth.world import build_world

from .conftest import dt
from .loader import iso, load_static, load_tickets

pytestmark = pytest.mark.m2
SMALL = dict(n_assets=60, n_raters=600, n_habitations=150, n_panchayats=12, days=150)


@pytest.fixture
async def world_db(maker):
    w = build_world(3, SMALL)
    async with maker() as s:
        await load_static(s, w); await load_tickets(s, w); await s.commit()
    return w


async def test_sampling_seed_is_ledgered_before_selection_and_reproducible(maker, bus, world_db):   # M2-V14
    w, ledger = world_db, FakeLedger()
    async with maker() as s:
        r = await au.run_audit_sampling(vs.Ctx(s, bus, iso("2027-01-01T00:00:00Z")), ledger, fraction=0.2, seed=424242)
        await s.commit()
    assert ledger.entries[0].kind == "audit_seed" and r["ledger_ref"] == "ledger:0"              # seed first
    closed = [t for t in w["sim"]["tickets"] if t["final_state"] in ("VERIFIED_CLOSED", "UNVERIFIED_CLOSED")]
    expect = A.bernoulli_select(424242, [uuid.UUID(t["id"]) for t in closed], 0.2)                 # anyone can re-derive it
    async with maker() as s:
        got = {x.ticket_id for x in (await s.execute(sa.select(AuditRow))).scalars()}
        assert got == {str(t) for t in expect} and r["n_selected"] == len(expect) > 10
        assert (await s.get(AuditSampleRunRow, r["run_id"])).seed == 424242
    assert len(bus.of("audit.sampled")) == len(expect)
    async with maker() as s:                                                                         # every closure is considered ONCE
        r2 = await au.run_audit_sampling(vs.Ctx(s, bus, iso("2027-02-01T00:00:00Z")), ledger, fraction=0.2, seed=7)
        assert r2["n_pool"] == 0 and r2["n_selected"] == 0


async def test_certificate_flow_ledger_scopes_and_targeted_exclusion(maker, bus, world_db):     # M2-V13
    w, ledger = world_db, FakeLedger()
    truth = {t["id"]: bool(t["truth_false_close"]) for t in w["sim"]["tickets"]}
    async with maker() as s:
        ctx = vs.Ctx(s, bus, iso("2027-01-01T00:00:00Z"))
        await au.run_audit_sampling(ctx, ledger, fraction=0.3, seed=99)
        rows = (await s.execute(sa.select(AuditRow))).scalars().all()
        for row in rows:
            await au.record_result(ctx, ledger, row.audit_id, truth[row.ticket_id], auditor_id=str(uuid.uuid4()), audited_at=iso("2027-01-02T00:00:00Z"))
        await s.commit()
        cert = await au.latest_certificate(s, "district:demo", AuditPopulation.ALL_CLOSURES)
        AuditCertificate.model_validate(cert.model_dump())
        assert cert.n_audits == len(rows) and cert.n_false_closures == sum(truth[r.ticket_id] for r in rows) and cert.ledger_ref.startswith("ledger:")
        outcomes = [au._to_outcome(r) for r in (await s.execute(sa.select(AuditRow))).scalars()]
        assert cert.upper_bound == pytest.approx(A.certificate(outcomes, "district:demo").upper_bound)   # service == library
        assert cert.upper_bound >= sum(truth.values()) / len(truth) - 0.1                                   # sanity: bound is in the right region
        kinds = [e.kind for e in ledger.entries]
        assert kinds.count("audit_certificate") >= 3 and kinds[0] == "audit_seed"                         # panchayat/block/district all ledgered
        # targeted audit: stored, can be answered, but never changes any certificate
        victim = next(t for t in w["sim"]["tickets"] if t["final_state"] == "VERIFIED_CLOSED")
        tid = await au.register_targeted_audit(ctx, victim["id"])
        n_before = len((await s.execute(sa.select(AuditCertificateRow))).scalars().all())
        await au.record_result(ctx, ledger, tid, True)
        again = await au.latest_certificate(s, "district:demo", AuditPopulation.ALL_CLOSURES)
        assert again.n_audits == cert.n_audits and again.upper_bound == cert.upper_bound
        assert len((await s.execute(sa.select(AuditCertificateRow))).scalars().all()) == n_before
        # idempotent replay of the same result: no new certificate rows
        await au.record_result(ctx, ledger, rows[0].audit_id, truth[rows[0].ticket_id])
        assert len((await s.execute(sa.select(AuditCertificateRow))).scalars().all()) == n_before
    certs = bus.of("certificate.published")
    assert certs and all(set(c) >= {"scope", "upper_bound", "n_audits", "ledger_ref"} for c in certs)


async def test_certificate_with_no_audits_is_one(maker, world_db):
    async with maker() as s:
        c = await au.latest_certificate(s, "block:block-01", AuditPopulation.VERIFIED_CLOSURES)
        assert c.n_audits == 0 and c.upper_bound == 1.0


async def test_unknown_audit_and_scope_errors(maker, bus, world_db):
    async with maker() as s:
        with pytest.raises(LookupError):
            await au.record_result(vs.Ctx(s, bus, dt(0)), FakeLedger(), "nope", True)
        with pytest.raises(ValueError):
            await au.compute_certificate(s, "galaxy:x", AuditPopulation.ALL_CLOSURES)


async def test_technician_scores_verified_only_and_delay_mix(maker, bus, world_db):               # M2-V21..V23 (service level)
    w = world_db
    async with maker() as s:
        r = await sc.refit_scores(vs.Ctx(s, bus, dt(0)))
        assert r["skipped"] is False and r["n_technicians"] >= 5
        rows = (await s.execute(sa.select(TechnicianScoreRow))).scalars().all()
        assert all(0 < x.score <= 1 and x.consent_publish is False for x in rows)
        ver = [t for t in w["sim"]["tickets"] if t["final_state"] == "VERIFIED_CLOSED"]
        assert r["n_rows"] == len(ver)                                                               # UNVERIFIED never counted
        pid = ver[0]["panchayat_id"]
        mix = await sc.delay_mix(s, pid)
        assert abs(sum(mix.values()) - 1.0) < 1e-9 or sum(mix.values()) == 0.0
        agg = await sc.block_aggregate(s, rows[0].block_id)
        assert agg["n_technicians"] >= 1 and 0 < agg["mean_score"] <= 1
        # consent flag survives a refit
        rows[0].consent_publish = True; await s.commit()
        await sc.refit_scores(vs.Ctx(s, bus, dt(1)))
        assert (await s.get(TechnicianScoreRow, rows[0].technician_id)).consent_publish is True
