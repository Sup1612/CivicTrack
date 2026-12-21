"""OWNER: M3. Background jobs. M1's celery_app turns every function named *_job into the task "reach.<name>"."""

from sqlalchemy import text

from app.domains.reach import platform, service


async def reach_pipeline_job(district_id: str) -> None:
    """New towers or terrain: predict signal, apply field samples if there are enough, refresh reachability."""
    await service.update_coverage(district_id)
    await service.calibrate(district_id)
    await service.update_reachability(district_id)


async def calibration_job() -> None:
    """Nightly, for every district. Starts from the plain model again so corrections never pile up."""
    for district_id in await _districts():
        await reach_pipeline_job(district_id)


async def reachability_job(district_id: str | None = None) -> None:
    """Hourly for all districts. Picks up new beliefs about cells and new assets."""
    for d in [district_id] if district_id else await _districts():
        await service.update_reachability(d)


async def _districts() -> list[str]:
    async with platform.transaction() as db:
        return list(await db.scalars(text("SELECT DISTINCT district_id FROM demand_cells ORDER BY 1")))


BEAT_SCHEDULE = {
    "reach-calibration-nightly": {"task": "reach.calibration_job", "schedule": 24 * 3600.0},
    "reach-reachability-hourly": {"task": "reach.reachability_job", "schedule": 3600.0},
}
