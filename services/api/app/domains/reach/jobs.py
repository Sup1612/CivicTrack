"""OWNER: M3. Background jobs. M1's celery_app finds this file and reads BEAT_SCHEDULE."""

import asyncio

from celery import shared_task
from sqlalchemy import text

from app.domains.reach import platform, service


@shared_task(name="reach.reach_pipeline_job")
def reach_pipeline_job(district_id: str) -> None:
    """New towers or terrain: predict signal, apply field samples if there are enough, refresh reachability."""

    async def run() -> None:
        await service.update_coverage(district_id)
        await service.calibrate(district_id)
        await service.update_reachability(district_id)

    asyncio.run(run())


@shared_task(name="reach.calibration_job")
def calibration_job() -> None:
    """Nightly, for every district. Starts from the plain model again so corrections never pile up."""
    for district_id in asyncio.run(_districts()):
        reach_pipeline_job(district_id)


@shared_task(name="reach.reachability_job")
def reachability_job(district_id: str) -> None:
    asyncio.run(service.update_reachability(district_id))


@shared_task(name="reach.reachability_all_job")
def reachability_all_job() -> None:
    """Hourly. Picks up new beliefs about cells and new assets without reacting to every single event."""
    for district_id in asyncio.run(_districts()):
        reachability_job(district_id)


async def _districts() -> list[str]:
    async with platform.transaction() as db:
        return list(await db.scalars(text("SELECT DISTINCT district_id FROM demand_cells ORDER BY 1")))


BEAT_SCHEDULE = {
    "reach-calibration-nightly": {"task": "reach.calibration_job", "schedule": 24 * 3600.0},
    "reach-reachability-hourly": {"task": "reach.reachability_all_job", "schedule": 3600.0},
}
