"""OWNER: M3. Run decisions in the background and keep the prepared scenarios for the budget slider."""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID, uuid4

from civictrack_contracts import EventName
from civictrack_contracts.enums import ProblemKind
from civictrack_contracts.interfaces import Ledger
from civictrack_contracts.models import Candidate, DecisionRequest
from ct_engine.cache import ScenarioCache, content_key
from ct_engine.decision_card import DecisionInputs, build_card, ledger_payload, with_ledger_ref
from fastapi import HTTPException

from app.domains.decisions.repository import DecisionStore
from app.domains.reach.platform import Publish
from app.domains.reach.repository import NoData

log = logging.getLogger(__name__)
Prepared = tuple[list[Candidate], DecisionInputs]


@dataclass(frozen=True)
class Source:
    """How one problem kind gets its data."""

    fingerprint: Callable[[str], Awaitable[str]]
    """district_id -> text that changes whenever the stored data changes"""
    load: Callable[[DecisionRequest], Awaitable[Callable[[], Prepared]]]
    """Reads the database and returns the slow calculation, which then runs in a thread."""


class DecisionService:
    def __init__(
        self,
        store: DecisionStore,
        ledger: Callable[[], Ledger],
        publish: Publish,
        sources: dict[ProblemKind, Source],
    ) -> None:
        self.store, self.ledger, self.publish, self.sources = store, ledger, publish, sources
        self._cache: ScenarioCache[Prepared] = ScenarioCache(max_entries=1)
        self._one_at_a_time = asyncio.Semaphore(1)  # a district needs several gigabytes of memory

    async def start(self, request: DecisionRequest) -> UUID:
        """Register a run. Call run() afterwards in the background."""
        if request.problem not in self.sources:
            raise HTTPException(501, f"{request.problem} is waiting for M2's preventive candidates")
        self.ledger()  # fail now rather than after a minute of work
        decision_id = uuid4()
        await self.store.start(decision_id, request)
        return decision_id

    async def run(self, decision_id: UUID, request: DecisionRequest) -> None:
        started = time.monotonic()
        try:
            async with self._one_at_a_time:
                key, (candidates, inputs) = await self._prepared(request)
                card = await asyncio.to_thread(build_card, request, candidates, inputs, decision_id)
            entry = await self.ledger().append("decision_card", str(decision_id), ledger_payload(card))
            card = with_ledger_ref(card, entry.seq)
            await self.store.finish(card, entry.seq, key, time.monotonic() - started)
        except (ValueError, NoData) as e:  # bad request or missing data: the reader can act on the message
            await self.store.fail(decision_id, str(e))
            return
        except NotImplementedError:
            await self.store.fail(decision_id, "a part owned by another team member is not implemented yet")
            return
        except Exception:
            log.exception("decision %s failed", decision_id)
            await self.store.fail(decision_id, "internal error")
            return
        # The card is safe by now. A broken event bus must not turn it into a failure.
        try:
            await self.publish(
                EventName.DECISION_CREATED,
                {"decision_id": str(decision_id), "module": request.module.value, "ledger_ref": card.ledger_ref},
            )
            if card.pending_verification:
                tasks = [t.model_dump(mode="json") for t in card.pending_verification]
                await self.publish(EventName.VOI_TASKS_PROPOSED, {"decision_id": str(decision_id), "tasks": tasks})
        except Exception:
            log.exception("events of decision %s were not published", decision_id)

    async def _prepared(self, request: DecisionRequest) -> tuple[str, Prepared]:
        source = self.sources[request.problem]
        key = content_key(
            data=await source.fingerprint(request.district_id),
            request=request.model_dump_json(
                # These only limit the selection. They do not change the scenarios.
                exclude={"budget_inr", "max_items", "harm_cap", "min_benefit_share_per_block"}
            ),
        )
        build = await source.load(request) if key not in self._cache else _unused
        return key, await asyncio.to_thread(self._cache.get_or_build, key, build)


def _unused() -> Prepared:
    raise RuntimeError("the cached scenarios disappeared")
