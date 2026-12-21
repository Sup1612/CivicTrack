"""OWNER: M2. Verification, belief and solicitation services. Pure orchestration: the maths lives in libs/ct_belief.
Every function is idempotent: state is recomputed from stored evidence, and events are published only when the result CHANGED."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import pandas as pd
from civictrack_contracts.enums import BeliefObjectKind, EvidenceKind, Vote
from civictrack_contracts.events import EventName
from civictrack_contracts.models import BeliefState, VerificationDecision, VerificationInput, VoteIn
from ct_belief import dawid_skene, evidence_map
from ct_belief.belief import credible_interval, material_change, update_belief
from ct_belief.config import verification_config
from ct_belief.reliability import FEATURES, build_spells, fit_failure_model
from ct_belief.verification import Engine, rank_solicitation, technician_p_claim
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings

from . import reader
from .deps import Publisher, now_utc
from .models import (
    AssetHazardRow,
    BeliefStateRow,
    RaterReliabilityRow,
    SolicitationRow,
    VerificationDecisionRow,
)

CFG = verification_config()
ENGINE = Engine()
NS = uuid.UUID("5f0c3a52-0000-4000-8000-00000000c7a1")
EVIDENCE_LOOKBACK_DAYS = 180
DEFAULT_ASSET_PRIOR = 0.90


@dataclass
class Ctx:
    session: AsyncSession
    publish: Publisher
    now: datetime


def _uuid(x: str | None, fallback: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(x))
    except (ValueError, TypeError):
        return uuid.uuid5(NS, fallback)


def _row_to_belief(r: BeliefStateRow) -> BeliefState:
    return BeliefState(object_kind=BeliefObjectKind(r.object_kind), object_id=r.object_id, p_good=r.p_good, ci_low=r.ci_low, ci_high=r.ci_high,
                       n_effective_votes=r.n_effective_votes, updated_at=reader.aware(r.updated_at) or now_utc(), ledger_ref=r.ledger_ref)


async def get_belief(s: AsyncSession, kind: str, object_id: str) -> BeliefState | None:
    r = await s.get(BeliefStateRow, (kind, object_id))
    return _row_to_belief(r) if r else None


async def upsert_belief(ctx: Ctx, b: BeliefState) -> bool:
    """Write belief; publish belief.updated only on a material change (|dp|>=0.05 or CI crosses 0.5). Returns whether it was published."""
    row = await ctx.session.get(BeliefStateRow, (b.object_kind.value, b.object_id))
    old = _row_to_belief(row) if row else None
    if row is None:
        ctx.session.add(BeliefStateRow(object_kind=b.object_kind.value, object_id=b.object_id, p_good=b.p_good, ci_low=b.ci_low, ci_high=b.ci_high,
                                       n_effective_votes=b.n_effective_votes, updated_at=b.updated_at, ledger_ref=b.ledger_ref))
    else:
        row.p_good, row.ci_low, row.ci_high, row.n_effective_votes, row.updated_at = b.p_good, b.ci_low, b.ci_high, b.n_effective_votes, b.updated_at
    await ctx.session.flush()
    if material_change(old, b):
        await ctx.publish(EventName.BELIEF_UPDATED, dict(object_kind=b.object_kind.value, object_id=b.object_id, p_good=b.p_good))
        return True
    return False


# ------------------------------------------------------------------------------------------------ votes
async def reliabilities(s: AsyncSession, rater_ids: list[str]) -> tuple[dict[str, tuple[float, float]], dict[str, str]]:
    ids = sorted({i for i in rater_ids if i})
    cls = await reader.rater_classes(s, ids)
    rel: dict[str, tuple[float, float]] = {}
    if ids:
        for row in (await s.execute(select(RaterReliabilityRow).where(RaterReliabilityRow.rater_id.in_(ids)))).scalars():
            rel[row.rater_id] = (row.tpr, row.fpr)
    return rel, cls


def _class_for(row: dict[str, Any], cls: dict[str, str]) -> str:
    if row["kind"] == EvidenceKind.SIGNAL_SAMPLE.value:
        return "signal_device"
    if row["kind"] == EvidenceKind.SATELLITE_CHANGE.value:
        return "satellite"
    return cls.get(row["rater_id"] or "", "citizen")


async def to_votes(s: AsyncSession, rows: list[dict[str, Any]]) -> list[VoteIn]:
    rel, cls = await reliabilities(s, [r["rater_id"] for r in rows])
    out: list[VoteIn] = []
    for r in rows:
        v = evidence_map.evidence_to_vote(EvidenceKind(r["kind"]), Vote(r["vote"]) if r["vote"] else None, r["value"])
        if v is None:
            continue
        c = _class_for(r, cls)
        tpr, fpr = rel.get(r["rater_id"] or "", CFG.rater_class_priors.get(c, CFG.rater_class_priors["citizen"]))
        out.append(VoteIn(rater_id=_uuid(r["rater_id"], f"anon:{r['id']}"), value=v, tpr=tpr, fpr=fpr, cluster_key=r["cluster_key"],
                          integrity_weight=r["integrity_weight"] if r["integrity_weight"] is not None else 1.0, flags=r["flags"], t=r["t"]))
    return out


async def mark_answered(s: AsyncSession, ticket_id: str, rows: list[dict[str, Any]], cls: dict[str, str]) -> None:
    raters = {r["rater_id"] for r in rows if r["rater_id"]}
    if raters:
        await s.execute(update(SolicitationRow).where(SolicitationRow.ticket_id == ticket_id, SolicitationRow.status == "pending",
                                                      SolicitationRow.rater_id.in_(raters)).values(status="answered"))
    if any(cls.get(r) == "water_mitra" for r in raters):
        await s.execute(update(SolicitationRow).where(SolicitationRow.ticket_id == ticket_id, SolicitationRow.status == "pending",
                                                      SolicitationRow.kind == "water_mitra", SolicitationRow.rater_id.is_(None)).values(status="answered"))


# ------------------------------------------------------------------------------------------------ ticket verification
async def claim_context(s: AsyncSession, ticket_id: str) -> dict[str, Any] | None:
    ev = await reader.ticket_events(s, ticket_id)
    claims = [e["at"] for e in ev if e["to_state"] == "CLAIMED_FIXED"]
    if not claims:
        return None
    tech = await reader.ticket_technician(s, ticket_id)
    ok, n = await reader.technician_history(s, tech) if tech else (0, 0)
    return dict(claim_at=claims[-1], window_ends_at=claims[-1] + timedelta(hours=settings.verification_window_h), technician_id=tech,
                p_claim=technician_p_claim(ok, n) if tech else CFG.p_claim_default)


async def evaluate_ticket(ctx: Ctx, ticket_id: str) -> VerificationDecision | None:
    s = ctx.session
    t = await reader.get_ticket(s, ticket_id)
    cc = await claim_context(s, ticket_id) if t else None
    if not t or not cc:
        return None
    rows = await reader.ticket_votes(s, ticket_id, cc["claim_at"])
    votes = await to_votes(s, rows)
    rel_cls = await reliabilities(s, [r["rater_id"] for r in rows])
    await mark_answered(s, ticket_id, rows, rel_cls[1])
    d = ENGINE.evaluate(VerificationInput(ticket_id=_uuid(ticket_id, ticket_id), p_claim=cc["p_claim"], votes=votes, alpha=CFG.alpha, beta=CFG.beta,
                                          window_ends_at=cc["window_ends_at"], now=ctx.now))
    lo, hi = credible_interval(d.p_good, d.n_effective_votes)
    await upsert_belief(ctx, BeliefState(object_kind=BeliefObjectKind.ASSET, object_id=t["asset_id"], p_good=d.p_good, ci_low=lo, ci_high=hi,
                                         n_effective_votes=d.n_effective_votes, updated_at=ctx.now))
    prev = await s.get(VerificationDecisionRow, ticket_id)
    changed = prev is None or prev.action != d.action.value or abs(prev.p_good - d.p_good) > 1e-9 or abs(prev.n_effective_votes - d.n_effective_votes) > 1e-9
    if prev is None:
        s.add(VerificationDecisionRow(ticket_id=ticket_id, action=d.action.value, p_good=d.p_good, n_effective_votes=d.n_effective_votes, decided_at=ctx.now))
    else:
        prev.action, prev.p_good, prev.n_effective_votes, prev.decided_at = d.action.value, d.p_good, d.n_effective_votes, ctx.now
    await s.flush()
    if changed:
        await ctx.publish(EventName.VERIFICATION_DECIDED, dict(ticket_id=ticket_id, action=d.action.value, p_good=d.p_good,
                                                               n_effective_votes=d.n_effective_votes, reason=d.reason))
    return d


async def posterior_history(s: AsyncSession, ticket_id: str, now: datetime) -> list[dict[str, Any]]:
    cc = await claim_context(s, ticket_id)
    if not cc:
        return []
    rows = await reader.ticket_votes(s, ticket_id, cc["claim_at"])
    votes = await to_votes(s, rows)
    out = []
    for i in range(len(votes) + 1):
        d = ENGINE.evaluate(VerificationInput(ticket_id=_uuid(ticket_id, ticket_id), p_claim=cc["p_claim"], votes=votes[:i], window_ends_at=cc["window_ends_at"], now=now))
        out.append(dict(t=(votes[i - 1].t if i else cc["claim_at"]), n_votes=i, p_good=d.p_good, n_effective_votes=d.n_effective_votes, action=d.action.value))
    return out


# ------------------------------------------------------------------------------------------------ belief refresh
async def refresh_asset_belief(ctx: Ctx, asset_id: str) -> BeliefState | None:
    s = ctx.session
    t = await reader.latest_ticket_for_asset(s, asset_id)
    if t is None:
        b = update_belief(BeliefObjectKind.ASSET, asset_id, DEFAULT_ASSET_PRIOR, [], ctx.now)
        await upsert_belief(ctx, b); return b
    cc = await claim_context(s, t["id"])
    n_unanswered = 0
    if cc:
        rows = await reader.ticket_votes(s, t["id"], cc["claim_at"]); prior = cc["p_claim"]
        if t["state"] == "UNVERIFIED_CLOSED":
            n_unanswered = int((await s.execute(select(func.count()).select_from(SolicitationRow).where(
                SolicitationRow.ticket_id == t["id"], SolicitationRow.status != "answered"))).scalar() or 0)
    else:
        rows = await reader.asset_votes(s, asset_id, t["opened_at"]); prior = DEFAULT_ASSET_PRIOR
    b = update_belief(BeliefObjectKind.ASSET, asset_id, prior, await to_votes(s, rows), ctx.now, n_unanswered=n_unanswered)
    await upsert_belief(ctx, b)
    return b


async def refresh_target_belief(ctx: Ctx, kind: BeliefObjectKind, object_id: str) -> BeliefState:
    s = ctx.session
    since = ctx.now - timedelta(days=EVIDENCE_LOOKBACK_DAYS)
    if kind == BeliefObjectKind.EDGE:
        rows = await reader.target_votes(s, "edge_id", object_id, since); prior = await reader.prior_edge(s, object_id)
        prior = prior if prior is not None else 0.7
    else:
        rows = await reader.target_votes(s, "cell_id", object_id, since); prior = await reader.prior_cell(s, object_id)
        prior = prior if prior is not None else 0.5
    b = update_belief(kind, object_id, prior, await to_votes(s, rows), ctx.now, prior_n_eff=2.0)
    await upsert_belief(ctx, b)
    return b


# ------------------------------------------------------------------------------------------------ event handlers
async def process_evidence(ctx: Ctx, evidence_id: str) -> None:
    ev = await reader.get_evidence(ctx.session, evidence_id)
    if ev is None:
        return
    if ev["ticket_id"]:
        t = await reader.get_ticket(ctx.session, ev["ticket_id"])
        if t is None:
            return
        if t["state"] == "VERIFYING" and ev["kind"] == EvidenceKind.CITIZEN_CONFIRMATION.value:
            await evaluate_ticket(ctx, ev["ticket_id"])
        elif ev["kind"] in ("citizen_report", "citizen_confirmation"):
            await refresh_asset_belief(ctx, t["asset_id"])
    elif ev["asset_id"]:
        await refresh_asset_belief(ctx, ev["asset_id"])
    elif ev["edge_id"]:
        await refresh_target_belief(ctx, BeliefObjectKind.EDGE, ev["edge_id"])
    elif ev["cell_id"]:
        await refresh_target_belief(ctx, BeliefObjectKind.CELL, ev["cell_id"])


async def on_claimed_fixed(ctx: Ctx, payload: dict[str, Any]) -> None:
    s = ctx.session
    ticket_id, asset_id = str(payload["ticket_id"]), str(payload["asset_id"])
    cc = await claim_context(s, ticket_id)
    p_claim = cc["p_claim"] if cc else CFG.p_claim_default
    prior = update_belief(BeliefObjectKind.ASSET, asset_id, p_claim, [], ctx.now)         # technician proof shifts the prior only
    await upsert_belief(ctx, prior)
    dec = await s.get(VerificationDecisionRow, ticket_id)
    if dec is not None and cc and reader.aware(dec.decided_at) < cc["claim_at"]:           # new repair cycle after a reopen
        await s.delete(dec)
    reporters = await reader.ticket_reporters(s, ticket_id)
    nearby = await reader.asset_recent_raters(s, asset_id, ctx.now - timedelta(days=EVIDENCE_LOOKBACK_DAYS), exclude=reporters)
    cluster_of = {_uuid(r["rater_id"], r["rater_id"]): r["cluster_key"] for r in nearby if r["cluster_key"]}
    targets = rank_solicitation(_uuid(ticket_id, ticket_id), prior.ci_high - prior.ci_low, [_uuid(r, r) for r in reporters],
                                [_uuid(r["rater_id"], r["rater_id"]) for r in nearby], cluster_of=cluster_of, seen_clusters=set())
    existing = (await s.execute(select(SolicitationRow).where(SolicitationRow.ticket_id == ticket_id, SolicitationRow.status == "pending"))).scalars().all()
    key = lambda rid, kind: (str(rid) if rid else None, kind)           # noqa: E731
    if {key(r.rater_id, r.kind) for r in existing} == {key(t.rater_id, t.kind) for t in targets}:
        return                                                          # replay: nothing new to say
    await s.execute(delete(SolicitationRow).where(SolicitationRow.ticket_id == ticket_id, SolicitationRow.status == "pending"))
    for t in targets:
        s.add(SolicitationRow(ticket_id=ticket_id, rater_id=str(t.rater_id) if t.rater_id else None, kind=t.kind, priority=t.priority, status="pending", created_at=ctx.now))
    await s.flush()
    await ctx.publish(EventName.SOLICITATION_RANKED, dict(ticket_id=ticket_id, targets=[t.model_dump(mode="json") for t in targets]))


async def on_state_changed(ctx: Ctx, payload: dict[str, Any]) -> None:
    to_state, ticket_id = payload["to_state"], str(payload["ticket_id"])
    t = await reader.get_ticket(ctx.session, ticket_id)
    if t is None:
        return
    if to_state in ("VERIFIED_CLOSED", "UNVERIFIED_CLOSED", "REOPENED"):
        if to_state == "UNVERIFIED_CLOSED":                              # window ended: remaining solicitations expire, silence enters belief
            await refresh_asset_belief(ctx, t["asset_id"])
            await ctx.session.execute(update(SolicitationRow).where(SolicitationRow.ticket_id == ticket_id, SolicitationRow.status == "pending").values(status="expired"))
        else:
            await refresh_asset_belief(ctx, t["asset_id"])


# ------------------------------------------------------------------------------------------------ jobs
async def refit_reliability(ctx: Ctx, min_votes: int = 200) -> dict[str, Any]:
    """Nightly: Dawid-Skene EM. Audit outcomes are CLAMPED labels (semi-supervised). Cold start (< min_votes) keeps class priors."""
    s = ctx.session
    rows = await reader._all(s, f"SELECT {reader.EVIDENCE_COLS} FROM evidence e WHERE e.kind = 'citizen_confirmation' AND e.rater_id IS NOT NULL AND e.ticket_id IS NOT NULL")
    if len(rows) < min_votes:
        return dict(skipped=True, n_votes=len(rows), reason=f"fewer than {min_votes} votes: class priors stay in force")
    cls = await reader.rater_classes(s, [r["rater_id"] for r in rows])
    key = lambda r: f"{r['ticket_id']}:{int(r['value'].get('cycle', 0))}"          # noqa: E731
    ds_rows = [(key(r), r["rater_id"], 1 if r["vote"] == "works" else 0) for r in rows]
    last_cycle: dict[str, int] = {}
    for r in rows:
        last_cycle[r["ticket_id"]] = max(last_cycle.get(r["ticket_id"], 0), int(r["value"].get("cycle", 0)))
    from app.domains.audit.models import AuditRow
    audited = (await s.execute(select(AuditRow).where(AuditRow.still_broken.is_not(None), AuditRow.audit_kind == "random"))).scalars().all()
    clamped = {f"{a.ticket_id}:{last_cycle.get(a.ticket_id, 0)}": (0 if a.still_broken else 1) for a in audited}
    priors = {rid: CFG.rater_class_priors.get(cls.get(rid, "citizen"), CFG.rater_class_priors["citizen"]) for rid in {r[1] for r in ds_rows}}
    est = dawid_skene.fit(ds_rows, rater_priors=priors, prior_strength=CFG.prior_strength, clamped=clamped)
    n_votes: dict[str, int] = {}
    for _, rid, _v in ds_rows:
        n_votes[rid] = n_votes.get(rid, 0) + 1
    flagged = dawid_skene.uninformative(est, n_votes)
    for rid, (tpr, fpr) in est.items():
        row = await s.get(RaterReliabilityRow, rid)
        vals = dict(tpr=tpr, fpr=fpr, n_votes=n_votes[rid], uninformative=rid in flagged, method="dawid_skene", updated_at=ctx.now)
        if row is None:
            s.add(RaterReliabilityRow(rater_id=rid, **vals))
        else:
            for k, v in vals.items():
                setattr(row, k, v)
    await s.flush()
    return dict(skipped=False, n_votes=len(rows), n_raters=len(est), n_uninformative=len(flagged), n_clamped=len(clamped))


async def refit_hazards(ctx: Ctx, min_events: int = 10) -> dict[str, Any]:
    s = ctx.session
    assets, fails = await reader.failure_log(s)
    if len(fails) < min_events or not assets:
        return dict(skipped=True, n_failures=len(fails))
    a_df = pd.DataFrame(assets); f_df = pd.DataFrame(fails)
    for c in ("install_date",):
        a_df[c] = pd.to_datetime(a_df[c], utc=True)
    for c in ("opened_at", "restored_at"):
        f_df[c] = pd.to_datetime(f_df[c], utc=True)
    obs0 = f_df["opened_at"].min() - pd.Timedelta(days=30)
    a_df["observation_start"] = obs0
    a_df["install_date"] = a_df["install_date"].fillna(obs0)
    f_df["restored_at"] = f_df["restored_at"].fillna(f_df["opened_at"] + pd.Timedelta(hours=24))
    now = pd.Timestamp(ctx.now)
    spells = build_spells(a_df, f_df, now.to_pydatetime())
    if len(spells) < 30 or spells["event"].sum() < min_events:
        return dict(skipped=True, n_failures=len(fails))
    model = fit_failure_model(spells)
    down = ((f_df["restored_at"] - f_df["opened_at"]).dt.total_seconds() / 86400.0)
    global_down = float(down.mean()) if len(down) else 1.0
    per_asset = f_df.assign(d=down).groupby("asset_id")["d"].mean().to_dict()
    cov, elapsed, ids = [], [], []
    for a in a_df.itertuples(index=False):
        fl = f_df[f_df["asset_id"] == a.asset_id]
        last_rest = fl["restored_at"].max() if len(fl) else obs0
        cov.append(dict(age_years=max((now - a.install_date).days / 365.25, 0.0), n_prev=len(fl), src_borewell=float(a.source_type == "borewell"),
                        src_tank=float(a.source_type == "tank"), log_pop=float(pd.Series([a.pop_served]).apply(lambda x: __import__("math").log1p(x)).iloc[0]),
                        monsoon=float(now.month in (6, 7, 8, 9))))
        elapsed.append(max((now - last_rest).days, 0)); ids.append(a.asset_id)
    risk = model.risk(pd.DataFrame(cov)[FEATURES], pd.Series(elapsed).to_numpy(), 30.0)
    for aid, r in zip(ids, risk):
        row = await s.get(AssetHazardRow, aid)
        vals = dict(model=model.kind, risk_30d=float(r), expected_downtime_days_if_fail=float(per_asset.get(aid, global_down)), updated_at=ctx.now)
        if row is None:
            s.add(AssetHazardRow(asset_id=aid, **vals))
        else:
            for k, v in vals.items():
                setattr(row, k, v)
    await s.flush()
    return dict(skipped=False, model=model.kind, concordance=model.concordance, n_assets=len(ids))
