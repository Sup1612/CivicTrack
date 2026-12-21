"""OWNER: M1. Dialect-aware SELECT helpers over M2/M3 tables (never writes)."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import is_postgres
from app.core.foreign import belief_states


@dataclass
class AssetCtx:
    asset_id: uuid.UUID
    pop_served: float | None
    reporting_reachability: float | None
    best_fallback_channel: str | None
    spot_lon: float | None
    spot_lat: float | None
    spot_distance_m: float | None


async def asset_contexts(s: AsyncSession, asset_ids: list[uuid.UUID]) -> dict[uuid.UUID, AssetCtx]:
    if not asset_ids:
        return {}
    if is_postgres(s):
        q = text(
            "SELECT asset_id, pop_served, reporting_reachability, best_fallback_channel, "
            "ST_X(nearest_signal_spot) AS lon, ST_Y(nearest_signal_spot) AS lat, nearest_signal_spot_distance_m "
            "FROM asset_context WHERE asset_id = ANY(:ids)"
        )
        rows = (await s.execute(q, {"ids": list(asset_ids)})).all()
    else:
        ids = ",".join(f"'{a.hex}'" for a in asset_ids)  # uuid hex is [0-9a-f] only: safe to inline
        q = text(
            "SELECT asset_id, pop_served, reporting_reachability, best_fallback_channel, nearest_signal_spot_lon, "
            f"nearest_signal_spot_lat, nearest_signal_spot_distance_m FROM asset_context WHERE asset_id IN ({ids})"
        )
        rows = (await s.execute(q)).all()
    out: dict[uuid.UUID, AssetCtx] = {}
    for r in rows:
        aid = r[0] if isinstance(r[0], uuid.UUID) else uuid.UUID(str(r[0]))
        out[aid] = AssetCtx(aid, r[1], r[2], r[3], r[4], r[5], r[6])
    return out


async def asset_p_good(s: AsyncSession, asset_ids: list[uuid.UUID]) -> dict[str, float]:
    if not asset_ids:
        return {}
    q = select(belief_states.c.object_id, belief_states.c.p_good).where(
        belief_states.c.object_kind == "asset", belief_states.c.object_id.in_([str(a) for a in asset_ids])
    )
    return {r[0]: float(r[1]) for r in (await s.execute(q)).all()}


async def all_asset_p_good(s: AsyncSession) -> dict[str, float]:
    q = select(belief_states.c.object_id, belief_states.c.p_good).where(belief_states.c.object_kind == "asset")
    return {r[0]: float(r[1]) for r in (await s.execute(q)).all()}


def row_to_dict(row: Any) -> dict[str, Any]:
    return dict(row._mapping)
