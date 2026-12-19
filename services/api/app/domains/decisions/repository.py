"""OWNER: M3. Tables decision_cards and scenario_runs."""

from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol
from uuid import UUID

from civictrack_contracts.models import DecisionCard, DecisionRequest, VerificationTask
from sqlalchemy import text

from app.domains.reach import platform

STALE_AFTER = timedelta(minutes=15)
"""A run that takes longer has died, for example because the server was restarted."""


@dataclass(frozen=True)
class StoredRun:
    status: str
    """running, ready or failed"""
    request: DecisionRequest
    card: DecisionCard | None = None
    error: str | None = None


class DecisionStore(Protocol):
    async def start(self, decision_id: UUID, request: DecisionRequest) -> None: ...
    async def finish(self, card: DecisionCard, ledger_seq: int, scenario_key: str, seconds: float) -> None: ...
    async def fail(self, decision_id: UUID, error: str) -> None: ...
    async def get(self, decision_id: UUID) -> StoredRun | None: ...
    async def open_tasks(self, district_id: str, limit: int) -> list[VerificationTask]: ...


class PostgresStore:
    async def start(self, decision_id: UUID, request: DecisionRequest) -> None:
        async with platform.transaction() as db:
            await db.execute(
                text(
                    "INSERT INTO decision_cards (decision_id, module, problem, district_id, request, status, created_at)"
                    " VALUES (:i, :m, :p, :d, CAST(:r AS jsonb), 'running', now())"
                ),
                {
                    "i": decision_id, "m": request.module.value, "p": request.problem.value,
                    "d": request.district_id, "r": request.model_dump_json(),
                },
            )  # fmt: skip

    async def finish(self, card: DecisionCard, ledger_seq: int, scenario_key: str, seconds: float) -> None:
        async with platform.transaction() as db:
            await db.execute(
                text(
                    "UPDATE decision_cards SET card = CAST(:c AS jsonb), ledger_entry_seq = :s, status = 'ready'"
                    " WHERE decision_id = :i"
                ),
                {"c": card.model_dump_json(), "s": ledger_seq, "i": card.decision_id},
            )
            await db.execute(
                text(
                    "INSERT INTO scenario_runs (decision_id, scenario_key, n_scenarios, seed, seconds, created_at)"
                    " VALUES (:i, :k, :n, :seed, :sec, now())"
                ),
                {
                    "i": card.decision_id, "k": scenario_key, "n": card.request.n_scenarios, "seed": card.request.seed,
                    "sec": seconds,
                },
            )  # fmt: skip

    async def fail(self, decision_id: UUID, error: str) -> None:
        async with platform.transaction() as db:
            await db.execute(
                text("UPDATE decision_cards SET status = 'failed', error = :e WHERE decision_id = :i"),
                {"e": error, "i": decision_id},
            )

    async def get(self, decision_id: UUID) -> StoredRun | None:
        async with platform.transaction() as db:
            row = (
                await db.execute(
                    text(
                        "SELECT status, request, card, error, created_at < now() - CAST(:old AS interval) stale"
                        " FROM decision_cards WHERE decision_id = :i"
                    ),
                    {"i": decision_id, "old": STALE_AFTER},
                )
            ).one_or_none()
        if row is None:
            return None
        request = DecisionRequest.model_validate(row.request)
        if row.status == "running" and row.stale:
            return StoredRun("failed", request, error="the run was interrupted; please start it again")
        return StoredRun(
            row.status, request, DecisionCard.model_validate(row.card) if row.card else None, row.error
        )

    async def open_tasks(self, district_id: str, limit: int) -> list[VerificationTask]:
        """Checks proposed by the newest card of each problem, most useful per rupee first."""
        async with platform.transaction() as db:
            rows = await db.scalars(
                text(
                    "SELECT task FROM (SELECT DISTINCT ON (problem) card FROM decision_cards WHERE district_id = :d"
                    " AND status = 'ready' ORDER BY problem, created_at DESC) newest,"
                    " jsonb_array_elements(card->'pending_verification') task"
                    " ORDER BY (task->>'value_score')::float8 DESC, task->>'task_id' LIMIT :n"
                ),
                {"d": district_id, "n": limit},
            )
            return [VerificationTask.model_validate(r) for r in rows]
