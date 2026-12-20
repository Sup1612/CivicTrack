"""OWNER: M2. Audit sampling (seed on the ledger BEFORE selection), result recording, and certificates (appended to the ledger).
Design rule: ONLY audit_kind='random' rows ever reach a certificate; targeted audits are stored but excluded."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from civictrack_contracts.enums import AuditKind, AuditPopulation
from civictrack_contracts.events import EventName
from civictrack_contracts.interfaces import Ledger
from civictrack_contracts.models import AuditCertificate, AuditOutcome
from ct_belief import audit as A
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.verification import reader
from app.domains.verification.service import Ctx

from .models import AuditCertificateRow, AuditRow, AuditSampleRunRow

NS = uuid.UUID("5f0c3a52-0000-4000-8000-00000000a0d1")
POPS = (AuditPopulation.ALL_CLOSURES, AuditPopulation.VERIFIED_CLOSURES, AuditPopulation.UNVERIFIED_CLOSURES)
DEFAULT_FRACTION = 0.10


def _pop_of_state(state: str) -> str:
    return AuditPopulation.VERIFIED_CLOSURES.value if state == "VERIFIED_CLOSED" else AuditPopulation.UNVERIFIED_CLOSURES.value


async def run_audit_sampling(ctx: Ctx, ledger: Ledger, fraction: float = DEFAULT_FRACTION, seed: int | None = None) -> dict[str, Any]:
    """Equal-probability design: every closure (considered exactly once, in the first run after it closes) is selected independently with probability `fraction`
    (selection = H(seed, ticket) < fraction). The seed is appended to the ledger FIRST, so anyone can re-derive the sample."""
    s = ctx.session
    last = (await s.execute(select(AuditSampleRunRow.as_of).order_by(AuditSampleRunRow.as_of.desc()).limit(1))).scalar()
    pool = await reader.closed_in_window(s, reader.aware(last), ctx.now)
    seed = A.new_seed() if seed is None else seed
    run_id = str(uuid.uuid4())
    entry = await ledger.append("audit_seed", run_id, dict(seed=seed, fraction=fraction, as_of=ctx.now.isoformat(), n_pool=len(pool), design="bernoulli_per_closure"))
    by_id = {p["id"]: p for p in pool}
    chosen = A.bernoulli_select(seed, [UUID(i) for i in by_id], fraction)
    s.add(AuditSampleRunRow(run_id=run_id, seed=seed, fraction=fraction, as_of=ctx.now, n_pool=len(pool), n_selected=len(chosen), ledger_ref=f"ledger:{entry.seq}"))
    for tid in chosen:
        p = by_id[str(tid)]
        aid = str(uuid.uuid5(NS, f"audit:{tid}"))
        s.add(AuditRow(audit_id=aid, ticket_id=str(tid), stratum=p["panchayat_id"], audit_kind=AuditKind.RANDOM.value, population=_pop_of_state(p["state"]),
                       sampled_at=ctx.now, sample_run_id=run_id))
    await s.flush()
    for tid in chosen:
        p = by_id[str(tid)]
        await ctx.publish(EventName.AUDIT_SAMPLED, dict(audit_id=str(uuid.uuid5(NS, f"audit:{tid}")), ticket_id=str(tid), stratum=p["panchayat_id"]))
    return dict(run_id=run_id, seed=seed, ledger_ref=f"ledger:{entry.seq}", n_pool=len(pool), n_selected=len(chosen))


async def register_targeted_audit(ctx: Ctx, ticket_id: str) -> str:
    """Targeted/VOI audits: tracked for operations, NEVER counted in a certificate."""
    t = await reader.ticket_stratum(ctx.session, ticket_id)
    if t is None:
        raise LookupError(ticket_id)
    aid = str(uuid.uuid5(NS, f"targeted:{ticket_id}"))
    if await ctx.session.get(AuditRow, aid) is None:
        ctx.session.add(AuditRow(audit_id=aid, ticket_id=ticket_id + "#targeted", stratum=t["panchayat_id"], audit_kind=AuditKind.TARGETED.value,
                                 population=_pop_of_state(t["state"]), sampled_at=ctx.now))
        await ctx.session.flush()
    return aid


async def _scope_panchayats(s: AsyncSession, scope: str) -> list[str]:
    kind, _, ident = scope.partition(":")
    pm = await reader.panchayat_scopes(s)
    if kind == "panchayat":
        return [ident]
    if kind == "block":
        return [p for p, (b, _d) in pm.items() if b == ident]
    if kind == "district":
        return [p for p, (_b, d) in pm.items() if d == ident]
    raise ValueError(f"unknown scope {scope!r}")


def _to_outcome(r: AuditRow) -> AuditOutcome:
    return AuditOutcome(audit_id=UUID(r.audit_id), ticket_id=uuid.uuid5(NS, r.ticket_id) if not _is_uuid(r.ticket_id) else UUID(r.ticket_id), stratum=r.stratum,
                        audit_kind=AuditKind(r.audit_kind), population=AuditPopulation(r.population), sampled_at=reader.aware(r.sampled_at),
                        audited_at=reader.aware(r.audited_at), auditor_id=UUID(r.auditor_id) if r.auditor_id and _is_uuid(r.auditor_id) else None,
                        still_broken=r.still_broken)


def _is_uuid(x: str) -> bool:
    try:
        UUID(x); return True
    except ValueError:
        return False


async def compute_certificate(s: AsyncSession, scope: str, population: AuditPopulation, confidence: float = 0.95) -> AuditCertificate:
    pans = await _scope_panchayats(s, scope)
    rows = (await s.execute(select(AuditRow).where(AuditRow.stratum.in_(pans)))).scalars().all() if pans else []
    return A.certificate([_to_outcome(r) for r in rows], scope, population, confidence)


async def recompute_scope(ctx: Ctx, ledger: Ledger, scope: str) -> list[AuditCertificate]:
    """Recompute all three populations; persist + ledger-append + publish only if (n_audits, n_false) changed."""
    published: list[AuditCertificate] = []
    for pop in POPS:
        cert = await compute_certificate(ctx.session, scope, pop)
        last = (await ctx.session.execute(select(AuditCertificateRow).where(AuditCertificateRow.scope == scope, AuditCertificateRow.population == pop.value)
                                          .order_by(AuditCertificateRow.id.desc()).limit(1))).scalars().first()
        if last and last.n_audits == cert.n_audits and last.n_false_closures == cert.n_false_closures:
            continue
        if cert.n_audits == 0 and last is None:
            continue
        entry = await ledger.append("audit_certificate", f"{scope}|{pop.value}", cert.model_dump(mode="json"))
        cert = cert.model_copy(update=dict(ledger_ref=f"ledger:{entry.seq}"))
        ctx.session.add(AuditCertificateRow(scope=scope, population=pop.value, n_audits=cert.n_audits, n_false_closures=cert.n_false_closures, upper_bound=cert.upper_bound,
                                            confidence=cert.confidence, method=cert.method, computed_at=cert.computed_at, ledger_ref=cert.ledger_ref))
        await ctx.session.flush()
        if pop == AuditPopulation.ALL_CLOSURES:
            await ctx.publish(EventName.CERTIFICATE_PUBLISHED, dict(scope=scope, upper_bound=cert.upper_bound, n_audits=cert.n_audits, ledger_ref=cert.ledger_ref))
        published.append(cert)
    return published


async def record_result(ctx: Ctx, ledger: Ledger, audit_id: str, still_broken: bool, auditor_id: str | None = None,
                        audited_at: datetime | None = None) -> AuditRow:
    row = await ctx.session.get(AuditRow, audit_id)
    if row is None:
        raise LookupError(audit_id)
    if row.still_broken is not None and row.still_broken == still_broken:
        return row                                                          # idempotent replay
    row.still_broken, row.auditor_id, row.audited_at = still_broken, auditor_id, audited_at or ctx.now
    await ctx.session.flush()
    pm = await reader.panchayat_scopes(ctx.session)
    scopes = [f"panchayat:{row.stratum}"]
    if row.stratum in pm:
        b, d = pm[row.stratum]
        scopes += [f"block:{b}"] + ([f"district:{d}"] if d else [])
    for sc in scopes:
        await recompute_scope(ctx, ledger, sc)
    return row


async def recompute_all(ctx: Ctx, ledger: Ledger) -> int:
    pm = await reader.panchayat_scopes(ctx.session)
    scopes = {f"panchayat:{p}" for p in pm} | {f"block:{b}" for b, _ in pm.values()} | {f"district:{d}" for _, d in pm.values() if d}
    n = 0
    for sc in sorted(scopes):
        n += len(await recompute_scope(ctx, ledger, sc))
    return n


async def latest_certificate(s: AsyncSession, scope: str, population: AuditPopulation) -> AuditCertificate:
    r = (await s.execute(select(AuditCertificateRow).where(AuditCertificateRow.scope == scope, AuditCertificateRow.population == population.value)
                         .order_by(AuditCertificateRow.id.desc()).limit(1))).scalars().first()
    if r is None:
        return AuditCertificate(scope=scope, population=population, n_audits=0, n_false_closures=0, upper_bound=1.0, confidence=0.95, method="betting_cs",
                                computed_at=datetime.now(UTC))
    return AuditCertificate(scope=r.scope, population=AuditPopulation(r.population), n_audits=r.n_audits, n_false_closures=r.n_false_closures,
                            upper_bound=r.upper_bound, confidence=r.confidence, method=r.method, computed_at=reader.aware(r.computed_at), ledger_ref=r.ledger_ref)
