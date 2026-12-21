"""OWNER: M2. READ-ONLY port onto tables owned by M1 (evidence, tickets, ticket_events, assignments, assets, raters, blocks, panchayats)
and M3 (coverage_cells, flow_edges, asset_context). M2 never writes these. Plain SQL, portable (PostgreSQL / SQLite for tests).
Assumed columns are listed in docs/02_CONTRACTS.md section 3 ("M2 read contract")."""
from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy import bindparam, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

CLOSED = ("VERIFIED_CLOSED", "UNVERIFIED_CLOSED")
VOTE_KINDS = ("citizen_report", "citizen_confirmation")


def aware(x: Any) -> datetime | None:
    if x is None:
        return None
    if isinstance(x, str):
        x = datetime.fromisoformat(x.replace("Z", "+00:00").replace(" ", "T"))
    return x if x.tzinfo else x.replace(tzinfo=UTC)


def _json(x: Any, default: Any) -> Any:
    if x is None:
        return default
    return json.loads(x) if isinstance(x, (str, bytes)) else x


def _norm(r: Any) -> dict[str, Any]:
    # asyncpg returns uuid columns as UUID objects (SQLite: str); the rest of M2 and ct_belief use str ids
    d = {k: (str(v) if isinstance(v, UUID) else v) for k, v in r._mapping.items()}
    for k in ("t", "opened_at", "at", "closed_at", "sla_deadline", "received_at"):
        if k in d:
            d[k] = aware(d[k])
    if "flags" in d:
        d["flags"] = list(_json(d["flags"], []))
    if "value" in d:
        d["value"] = dict(_json(d["value"], {}))
    return d


def _stmt(sql: str, p: dict[str, Any]):
    """Typed datetime binds: identical storage/compare semantics on PostgreSQL and SQLite."""
    st = text(sql)
    dts = {k: v for k, v in p.items() if isinstance(v, datetime)}
    if dts:
        st = st.bindparams(*[bindparam(k, type_=sa.DateTime(timezone=True)) for k in dts])
    return st


async def _all(s: AsyncSession, sql: str, **p: Any) -> list[dict[str, Any]]:
    return [_norm(r) for r in (await s.execute(_stmt(sql, p), p)).all()]


async def _one(s: AsyncSession, sql: str, **p: Any) -> dict[str, Any] | None:
    r = (await s.execute(_stmt(sql, p), p)).first()
    return _norm(r) if r else None


async def _try_scalar(s: AsyncSession, sql: str, **p: Any) -> Any:
    """Optional M3 tables may not exist yet: isolate failure in a SAVEPOINT so the outer transaction survives (PostgreSQL)."""
    try:
        async with s.begin_nested():
            return (await s.execute(text(sql), p)).scalar()
    except DBAPIError:
        return None


EVIDENCE_COLS = "e.id, e.kind, e.ticket_id, e.asset_id, e.edge_id, e.cell_id, e.rater_id, e.channel, e.t, e.vote, e.value, e.integrity_weight, e.flags, e.cluster_key"


async def get_evidence(s: AsyncSession, evidence_id: str) -> dict[str, Any] | None:
    return await _one(s, f"SELECT {EVIDENCE_COLS} FROM evidence e WHERE e.id = :id", id=evidence_id)


async def get_ticket(s: AsyncSession, ticket_id: str) -> dict[str, Any] | None:
    return await _one(s, "SELECT id, asset_id, state, escalation_level, opened_at, sla_deadline FROM tickets WHERE id = :id", id=ticket_id)


async def ticket_events(s: AsyncSession, ticket_id: str) -> list[dict[str, Any]]:
    return await _all(s, 'SELECT ticket_id, to_state, "at" FROM ticket_events WHERE ticket_id = :id ORDER BY "at", id', id=ticket_id)


async def ticket_technician(s: AsyncSession, ticket_id: str) -> str | None:
    r = await _one(s, "SELECT technician_id FROM assignments WHERE ticket_id = :id ORDER BY solved_at DESC LIMIT 1", id=ticket_id)
    return r["technician_id"] if r else None


async def latest_ticket_for_asset(s: AsyncSession, asset_id: str) -> dict[str, Any] | None:
    return await _one(s, "SELECT id, asset_id, state, escalation_level, opened_at FROM tickets WHERE asset_id = :a ORDER BY opened_at DESC, id DESC LIMIT 1", a=asset_id)


async def asset_votes(s: AsyncSession, asset_id: str, since: datetime) -> list[dict[str, Any]]:
    return await _all(s, f"""SELECT {EVIDENCE_COLS} FROM evidence e LEFT JOIN tickets t ON e.ticket_id = t.id
        WHERE (e.asset_id = :a OR t.asset_id = :a) AND e.kind IN ('citizen_report','citizen_confirmation') AND e.t >= :since
        ORDER BY e.t, e.id""", a=asset_id, since=since)


async def ticket_votes(s: AsyncSession, ticket_id: str, since: datetime) -> list[dict[str, Any]]:
    return await _all(s, f"SELECT {EVIDENCE_COLS} FROM evidence e WHERE e.ticket_id = :t AND e.kind = 'citizen_confirmation' AND e.t >= :since ORDER BY e.t, e.id",
                      t=ticket_id, since=since)


async def target_votes(s: AsyncSession, column: str, target_id: str, since: datetime) -> list[dict[str, Any]]:
    assert column in ("edge_id", "cell_id")
    return await _all(s, f"SELECT {EVIDENCE_COLS} FROM evidence e WHERE e.{column} = :id AND e.t >= :since ORDER BY e.t, e.id", id=target_id, since=since)


async def ticket_reporters(s: AsyncSession, ticket_id: str) -> list[str]:
    rows = await _all(s, "SELECT DISTINCT rater_id FROM evidence WHERE ticket_id = :t AND kind = 'citizen_report' AND rater_id IS NOT NULL ORDER BY rater_id", t=ticket_id)
    return [r["rater_id"] for r in rows]


async def asset_recent_raters(s: AsyncSession, asset_id: str, since: datetime, exclude: Sequence[str]) -> list[dict[str, Any]]:
    rows = await _all(s, """SELECT e.rater_id, e.cluster_key, MAX(e.t) AS last_t FROM evidence e LEFT JOIN tickets t ON e.ticket_id = t.id
        WHERE (e.asset_id = :a OR t.asset_id = :a) AND e.rater_id IS NOT NULL AND e.t >= :since GROUP BY e.rater_id, e.cluster_key
        ORDER BY last_t DESC, e.rater_id LIMIT 20""", a=asset_id, since=since)
    ex = set(exclude)
    return [r for r in rows if r["rater_id"] not in ex]


async def rater_classes(s: AsyncSession, ids: Iterable[str]) -> dict[str, str]:
    ids = sorted(set(i for i in ids if i))
    if not ids:
        return {}
    out: dict[str, str] = {}
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        binds = ", ".join(f":r{j}" for j in range(len(chunk)))
        for r in await _all(s, f'SELECT id, rater_class AS cls FROM raters WHERE id IN ({binds})', **{f"r{j}": v for j, v in enumerate(chunk)}):
            out[r["id"]] = r["cls"]
    return out


async def technician_history(s: AsyncSession, technician_id: str) -> tuple[int, int]:
    """(verified_ok, n_verified_outcomes): first-time VERIFIED closures vs reopened tickets. UNVERIFIED never counts."""
    r = await _one(s, """SELECT
        SUM(CASE WHEN t.state = 'VERIFIED_CLOSED' AND t.escalation_level = 0 THEN 1 ELSE 0 END) AS ok,
        SUM(CASE WHEN (t.state = 'VERIFIED_CLOSED' OR t.escalation_level > 0) THEN 1 ELSE 0 END) AS n
        FROM tickets t JOIN assignments a ON a.ticket_id = t.id WHERE a.technician_id = :tech""", tech=technician_id)
    return (int(r["ok"] or 0), int(r["n"] or 0)) if r else (0, 0)


async def asset_scope(s: AsyncSession, asset_id: str) -> dict[str, Any] | None:
    return await _one(s, "SELECT a.id, a.panchayat_id, a.block_id, b.district_id FROM assets a LEFT JOIN blocks b ON b.id = a.block_id WHERE a.id = :a", a=asset_id)


async def panchayat_scopes(s: AsyncSession) -> dict[str, tuple[str, str | None]]:
    rows = await _all(s, "SELECT p.id, p.block_id, b.district_id FROM panchayats p LEFT JOIN blocks b ON b.id = p.block_id")
    return {r["id"]: (r["block_id"], r["district_id"]) for r in rows}


async def closed_in_window(s: AsyncSession, after: datetime | None, upto: datetime) -> list[dict[str, Any]]:
    """Closures whose closing event falls in (after, upto]. Each closure is therefore CONSIDERED EXACTLY ONCE by the audit
    sampler (the next run starts where the previous one ended), which keeps the inclusion probability equal for everyone."""
    lo = after or datetime(1970, 1, 1, tzinfo=UTC)
    return await _all(s, """SELECT t.id, t.state, a.panchayat_id, MAX(te."at") AS closed_at
        FROM tickets t JOIN assets a ON a.id = t.asset_id JOIN ticket_events te ON te.ticket_id = t.id AND te.to_state IN ('VERIFIED_CLOSED','UNVERIFIED_CLOSED')
        WHERE t.state IN ('VERIFIED_CLOSED','UNVERIFIED_CLOSED')
        GROUP BY t.id, t.state, a.panchayat_id HAVING MAX(te."at") > :lo AND MAX(te."at") <= :hi ORDER BY t.id""", lo=lo, hi=upto)


async def ticket_stratum(s: AsyncSession, ticket_id: str) -> dict[str, Any] | None:
    return await _one(s, "SELECT t.id, t.state, a.panchayat_id, a.block_id FROM tickets t JOIN assets a ON a.id = t.asset_id WHERE t.id = :t", t=ticket_id)


async def prior_cell(s: AsyncSession, cell_id: str) -> float | None:
    v = await _try_scalar(s, "SELECT AVG(p_model) FROM coverage_cells WHERE cell_id = :c", c=cell_id)
    return float(v) if v is not None else None


async def prior_edge(s: AsyncSession, edge_id: str) -> float | None:
    v = await _try_scalar(s, "SELECT recon_conf FROM flow_edges WHERE id = :e", e=edge_id)
    return float(v) if v is not None else None


async def technician_ticket_rows(s: AsyncSession) -> list[dict[str, Any]]:
    """One row per technician-ticket with a VERIFIED outcome (UNVERIFIED excluded). Needs M1 columns:
    tickets.paused_h, tickets.parts_wait_h, tickets.distance_m (additive, see docs/02_CONTRACTS.md)."""
    return await _all(s, """SELECT a.technician_id, s.block_id, t.id AS ticket_id, t.fault_code, t.severity, t.state, t.escalation_level,
        t.sla_deadline, COALESCE(t.paused_h, 0) AS paused_h, COALESCE(t.parts_wait_h, 0) AS parts_wait_h, COALESCE(t.distance_m, 0) AS distance_m,
        MAX(te."at") AS closed_at
        FROM tickets t JOIN assignments a ON a.ticket_id = t.id JOIN assets s ON s.id = t.asset_id
        JOIN ticket_events te ON te.ticket_id = t.id AND te.to_state = 'VERIFIED_CLOSED'
        WHERE t.state = 'VERIFIED_CLOSED' GROUP BY a.technician_id, s.block_id, t.id, t.fault_code, t.severity, t.state, t.escalation_level, t.sla_deadline, t.paused_h, t.parts_wait_h, t.distance_m""")


async def delay_hours_by_cause(s: AsyncSession, panchayat_id: str) -> list[dict[str, Any]]:
    return await _all(s, "SELECT t.delay_hours FROM tickets t JOIN assets a ON a.id = t.asset_id WHERE a.panchayat_id = :p AND t.delay_hours IS NOT NULL", p=panchayat_id)


async def failure_log(s: AsyncSession) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    assets = await _all(s, "SELECT a.id AS asset_id, a.install_date, a.source_type, COALESCE(c.pop_served, 0) AS pop_served FROM assets a LEFT JOIN asset_context c ON c.asset_id = a.id") \
        if await _try_scalar(s, "SELECT COUNT(*) FROM asset_context") is not None else \
        await _all(s, "SELECT a.id AS asset_id, a.install_date, a.source_type, 0 AS pop_served FROM assets a")
    fails = await _all(s, """SELECT t.asset_id, t.opened_at, MAX(te."at") AS restored_at FROM tickets t
        LEFT JOIN ticket_events te ON te.ticket_id = t.id AND te.to_state = 'CLAIMED_FIXED' GROUP BY t.asset_id, t.id, t.opened_at""")
    return assets, fails


async def district_assets(s: AsyncSession, district_id: str) -> list[dict[str, Any]]:
    return await _all(s, """SELECT a.id AS asset_id, a.name, a.block_id, a.panchayat_id FROM assets a JOIN blocks b ON b.id = a.block_id
        WHERE b.district_id = :d ORDER BY a.id""", d=district_id)


async def asset_pop(s: AsyncSession) -> dict[str, float]:
    try:
        async with s.begin_nested():
            rows = (await s.execute(text("SELECT asset_id, pop_served FROM asset_context"))).all()
        return {r[0]: float(r[1] or 0) for r in rows}
    except DBAPIError:
        return {}
