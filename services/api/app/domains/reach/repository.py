"""OWNER: M3. SQL for the REACH tables. Reads M1 and M2 tables, writes only M3 tables."""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import numpy as np
from civictrack_contracts.models import (
    BeliefState,
    DataVersionRef,
    GeoPoint,
    ReachabilityItem,
    SignalSampleIn,
)
from ct_engine.cache import content_key
from ct_reach.grid import Grid, cell_centre, to_lonlat, to_metric
from ct_reach.reachability import AssetReach
from ct_reach.signal_model import Site, Terrain, assumed_site
from ct_reach.siting import CandidateSite, Demand, SitingWorld
from numpy.typing import NDArray
from scipy.ndimage import distance_transform_edt  # type: ignore[import-untyped]
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

Floats = NDArray[np.float64]


class NoData(LookupError):
    """The district has not been loaded yet."""


async def fingerprint(db: AsyncConnection, district_id: str) -> str:
    """Changes whenever any input of a tower decision changes. Cheap, so it can run before every budget change."""
    parts = []
    for table in ("demand_cells", "habitations", "towers", "candidate_sites"):
        row = (
            await db.execute(
                text(f"SELECT count(*), max(updated_at) FROM {table} WHERE district_id = :d"), {"d": district_id}
            )
        ).one()
        parts.append(f"{table}:{row[0]}:{row[1]}")
    row = (
        await db.execute(
            text(
                "SELECT count(*), max(b.updated_at) FROM belief_states b JOIN demand_cells c ON c.cell_id = b.object_id"
                " WHERE b.object_kind = 'cell' AND c.district_id = :d"
            ),
            {"d": district_id},
        )
    ).one()
    return "|".join([*parts, f"beliefs:{row[0]}:{row[1]}"])


@dataclass(frozen=True)
class DistrictCells:
    terrain: Terrain
    cell_ids: list[str]
    index: NDArray[np.int64]
    population: Floats
    deprivation: Floats
    criticality: Floats

    def spread(self, values: Sequence[float]) -> Floats:
        """One value per stored cell -> array over the whole grid, 0 elsewhere."""
        out = np.zeros(self.terrain.grid.n_cells)
        out[self.index] = values
        return out


async def load_cells(db: AsyncConnection, district_id: str) -> DistrictCells:
    rows = (
        await db.execute(
            text(
                "SELECT cell_id, population, deprivation_idx, criticality, elevation_m, land_cover FROM demand_cells"
                " WHERE district_id = :d ORDER BY cell_id"
            ),
            {"d": district_id},
        )
    ).all()
    if not rows:
        raise NoData(f"no demand cells for district {district_id}")
    xy = np.array([cell_centre(r.cell_id) for r in rows])
    grid = Grid.covering(xy[:, 0], xy[:, 1])
    index = grid.index(xy[:, 0], xy[:, 1])
    elevation = np.full(grid.n_cells, np.nan)
    elevation[index] = [np.nan if r.elevation_m is None else r.elevation_m for r in rows]
    if np.isnan(elevation).all():
        raise NoData(f"no elevation for district {district_id}")
    cover = np.zeros(grid.n_cells, dtype=np.int64)
    cover[index] = [r.land_cover or 0 for r in rows]
    shape = (grid.n_rows, grid.n_cols)
    square = elevation.reshape(shape)
    # A district is not a rectangle: cells outside it take the height of the nearest known cell.
    nearest = distance_transform_edt(np.isnan(square), return_distances=False, return_indices=True)
    terrain = Terrain(grid, square[tuple(nearest)], cover.reshape(shape))
    cells = DistrictCells(terrain, [r.cell_id for r in rows], index, *(np.zeros(0),) * 3)
    return DistrictCells(
        terrain, cells.cell_ids, index,
        cells.spread([r.population for r in rows]),
        cells.spread([r.deprivation_idx for r in rows]),
        cells.spread([r.criticality for r in rows]),
    )  # fmt: skip


@dataclass(frozen=True)
class ListedTower:
    operator: str
    techs: frozenset[str]
    site: Site


async def load_towers(db: AsyncConnection, district_id: str) -> list[ListedTower]:
    rows = (
        await db.execute(
            text(
                "SELECT id, operator, techs, ST_X(geom) lon, ST_Y(geom) lat, height_m, rsrp_eirp_dbm, frequency_mhz,"
                " conf FROM towers WHERE district_id = :d ORDER BY id"
            ),
            {"d": district_id},
        )
    ).all()
    towers = []
    for r in rows:
        x, y = (float(v) for v in to_metric(r.lon, r.lat))
        usual = assumed_site(str(r.id), x, y, conf=r.conf)
        site = Site(
            usual.site_id, x, y, r.height_m or usual.height_m,
            usual.rsrp_eirp_dbm if r.rsrp_eirp_dbm is None else r.rsrp_eirp_dbm,
            r.frequency_mhz or usual.frequency_mhz, r.conf,
        )  # fmt: skip
        towers.append(ListedTower(r.operator, frozenset(r.techs), site))
    return towers


async def load_siting_world(db: AsyncConnection, district_id: str) -> SitingWorld:
    cells = await load_cells(db, district_id)
    grid = cells.terrain.grid
    villages = (
        await db.execute(
            text("SELECT ST_X(geom) lon, ST_Y(geom) lat FROM habitations WHERE district_id = :d ORDER BY id"),
            {"d": district_id},
        )
    ).all()
    village_cells = grid.index(*to_metric([v.lon for v in villages], [v.lat for v in villages]))
    sites = (
        await db.execute(
            text(
                "SELECT id, block_id, label, site_type, cost_inr, ST_X(geom) lon, ST_Y(geom) lat FROM candidate_sites"
                " WHERE district_id = :d ORDER BY id"
            ),
            {"d": district_id},
        )
    ).all()
    candidates = []
    for r in sites:
        x, y = (float(v) for v in to_metric(r.lon, r.lat))
        tower_class = "small" if r.site_type == "new_small" else "macro"
        candidates.append(CandidateSite(assumed_site(str(r.id), x, y, tower_class), r.cost_inr, r.block_id, r.label))
    towers = await load_towers(db, district_id)
    beliefs = await _cell_beliefs(db, district_id, cells)
    sha = content_key(
        elevation=cells.terrain.elevation_m, cover=cells.terrain.land_cover, population=cells.population,
        deprivation=cells.deprivation, criticality=cells.criticality, villages=village_cells,
        grid=f"{grid.row0},{grid.col0}", towers=repr([(t.operator, sorted(t.techs), t.site) for t in towers]),
        candidates=repr(candidates), beliefs=repr([(i, b.model_dump_json()) for i, b in sorted(beliefs.items())]),
    )  # fmt: skip
    return SitingWorld(
        terrain=cells.terrain,
        demand=Demand(
            cells.population, cells.deprivation, cells.criticality, village_cells[village_cells >= 0]
        ),
        existing=[t.site for t in towers],
        candidates=candidates,
        data_versions=[DataVersionRef(dataset=f"reach_world:{district_id}", version=sha[:12], sha256=sha)],
        beliefs=beliefs,
    )


async def _cell_beliefs(
    db: AsyncConnection, district_id: str, cells: DistrictCells
) -> dict[int, BeliefState]:
    rows = (
        await db.execute(
            text(
                "SELECT b.object_kind, b.object_id, b.p_good, b.ci_low, b.ci_high, b.n_effective_votes, b.updated_at"
                " FROM belief_states b JOIN demand_cells c ON c.cell_id = b.object_id"
                " WHERE b.object_kind = 'cell' AND c.district_id = :d"
            ),
            {"d": district_id},
        )
    ).mappings()
    index = dict(zip(cells.cell_ids, cells.index.tolist(), strict=True))
    return {index[r["object_id"]]: BeliefState(**r) for r in rows}


# ---------------------------------------------------------------- coverage
@dataclass(frozen=True)
class Coverage:
    """Signal probability over the grid for a random resident's phone."""

    basic: Floats
    data: Floats


async def save_coverage(
    db: AsyncConnection, cells: DistrictCells, operator: str, service: str, p_model: Floats,
    p_calibrated: Floats | None = None, status: NDArray[np.str_] | None = None,
) -> None:  # fmt: skip
    await db.execute(
        text(
            "INSERT INTO coverage_cells (cell_id, operator, service, p_model, p_calibrated, evidence_status, updated_at)"
            " SELECT c, :o, :s, m, k, e, now() FROM unnest(CAST(:c AS text[]), CAST(:m AS float8[]),"
            " CAST(:k AS float8[]), CAST(:e AS text[])) AS t(c, m, k, e)"
            " ON CONFLICT (cell_id, operator, service) DO UPDATE SET p_model = excluded.p_model,"
            " p_calibrated = excluded.p_calibrated, evidence_status = excluded.evidence_status, updated_at = now()"
        ),
        {
            "o": operator, "s": service, "c": cells.cell_ids, "m": p_model[cells.index].tolist(),
            "k": [None] * len(cells.index) if p_calibrated is None else p_calibrated[cells.index].tolist(),
            "e": [None] * len(cells.index) if status is None else status[cells.index].tolist(),
        },
    )  # fmt: skip


async def load_coverage(
    db: AsyncConnection, district_id: str, cells: DistrictCells, use_beliefs: bool = True
) -> Coverage:
    """The mix over all operators. M2's belief about a cell wins over calibrated values, those over the plain model."""
    found = {}
    for service in ("basic", "data"):
        rows = (
            await db.execute(
                text(
                    "SELECT COALESCE(v.p_calibrated, v.p_model) p, b.p_good FROM demand_cells c"
                    " LEFT JOIN coverage_cells v ON v.cell_id = c.cell_id AND v.operator = 'any' AND v.service = :s"
                    " LEFT JOIN belief_states b ON b.object_kind = 'cell' AND b.object_id = c.cell_id"
                    " WHERE c.district_id = :d ORDER BY c.cell_id"
                ),
                {"d": district_id, "s": service},
            )
        ).all()
        if all(r.p is None for r in rows):
            raise NoData(f"no coverage for district {district_id}; run reach_pipeline_job first")
        believed = use_beliefs and service == "basic"
        found[service] = cells.spread([r.p_good if believed and r.p_good is not None else r.p or 0.0 for r in rows])
    return Coverage(found["basic"], np.minimum(found["data"], found["basic"]))


async def sample_counts(
    db: AsyncConnection, cells: DistrictCells
) -> tuple[NDArray[np.int64], NDArray[np.int64]]:
    """Samples per grid cell that (work, do not work)."""
    rows = (
        await db.execute(
            text(
                "SELECT cell_id, count(*) FILTER (WHERE works) good, count(*) FILTER (WHERE NOT works) bad"
                " FROM signal_samples WHERE cell_id = ANY(:c) GROUP BY cell_id"
            ),
            {"c": cells.cell_ids},
        )
    ).all()
    index = dict(zip(cells.cell_ids, cells.index.tolist(), strict=True))
    good, bad = (np.zeros(cells.terrain.grid.n_cells, dtype=np.int64) for _ in range(2))
    for r in rows:
        good[index[r.cell_id]], bad[index[r.cell_id]] = r.good, r.bad
    return good, bad


# ---------------------------------------------------------------- reachability
async def assets_inside(db: AsyncConnection, grid: Grid) -> list[tuple[UUID, float, float]]:
    """M1's assets inside the grid: (id, easting, northing)."""
    west, south = grid.col0 * 100, grid.row0 * 100
    rows = (
        await db.execute(
            text(
                "SELECT id, ST_X(p) x, ST_Y(p) y FROM (SELECT id, ST_Transform(geom, 32643) p FROM assets) a"
                " WHERE ST_X(p) BETWEEN :w AND :e AND ST_Y(p) BETWEEN :s AND :n ORDER BY id"
            ),
            {"w": west, "e": west + grid.n_cols * 100, "s": south, "n": south + grid.n_rows * 100},
        )
    ).all()
    return [(r.id, r.x, r.y) for r in rows]


async def save_reachability(
    db: AsyncConnection, district_id: str, results: Sequence[AssetReach], deprivation: Sequence[float]
) -> None:
    for r, d in zip(results, deprivation, strict=True):
        spot = r.item.nearest_signal_spot
        await db.execute(
            text(
                "INSERT INTO asset_context (asset_id, district_id, pop_served, deprivation_idx, reporting_reachability,"
                " best_fallback_channel, nearest_signal_spot, nearest_signal_spot_distance_m, updated_at)"
                " VALUES (:a, :district, :pop, :dep, :r, :ch, CASE WHEN CAST(:lon AS float8) IS NULL THEN NULL ELSE"
                " ST_SetSRID(ST_MakePoint(:lon, :lat), 4326) END, :dist, now())"
                " ON CONFLICT (asset_id) DO UPDATE SET district_id = excluded.district_id,"
                " pop_served = excluded.pop_served, deprivation_idx = excluded.deprivation_idx,"
                " reporting_reachability = excluded.reporting_reachability,"
                " best_fallback_channel = excluded.best_fallback_channel,"
                " nearest_signal_spot = excluded.nearest_signal_spot,"
                " nearest_signal_spot_distance_m = excluded.nearest_signal_spot_distance_m, updated_at = now()"
            ),
            {
                "a": r.item.asset_id, "district": district_id, "pop": r.pop_served, "dep": d,
                "r": r.item.reporting_reachability, "ch": r.item.best_fallback_channel.value,
                "lon": spot.lon if spot else None, "lat": spot.lat if spot else None,
                "dist": r.item.nearest_signal_spot_distance_m,
            },
        )  # fmt: skip


async def list_reachability(db: AsyncConnection, district_id: str, threshold: float) -> list[ReachabilityItem]:
    rows = (
        await db.execute(
            text(
                "SELECT asset_id, reporting_reachability r, best_fallback_channel ch, ST_X(nearest_signal_spot) lon,"
                " ST_Y(nearest_signal_spot) lat, nearest_signal_spot_distance_m m FROM asset_context"
                " WHERE district_id = :d AND reporting_reachability IS NOT NULL ORDER BY reporting_reachability, asset_id"
            ),
            {"d": district_id},
        )
    ).all()
    return [
        ReachabilityItem(
            asset_id=r.asset_id,
            reporting_reachability=r.r,
            below_threshold=r.r < threshold,
            best_fallback_channel=r.ch,
            nearest_signal_spot=None if r.lon is None else GeoPoint(lon=r.lon, lat=r.lat),
            nearest_signal_spot_distance_m=r.m,
        )
        for r in rows
    ]


# ---------------------------------------------------------------- signal samples
async def consent_is_valid(db: AsyncConnection, consent_id: UUID) -> bool:
    """Reads M1's consents table."""
    found = await db.scalar(
        text("SELECT 1 FROM consents WHERE id = :c AND purpose = 'signal_sample' AND revoked_at IS NULL"),
        {"c": consent_id},
    )
    return found is not None


async def consent_is_revoked(db: AsyncConnection, consent_id: UUID) -> bool:
    found = await db.scalar(
        text("SELECT 1 FROM consents WHERE id = :c AND revoked_at IS NOT NULL"), {"c": consent_id}
    )
    return found is not None


async def add_sample(db: AsyncConnection, sample: SignalSampleIn, cell_id: str, works: bool | None) -> bool:
    """Store an already coarsened sample. False if this client_event_id is known."""
    stored = await db.scalar(
        text(
            "INSERT INTO signal_samples (client_event_id, cell_id, geom, gps_accuracy_m, t_bucket, operator, tech,"
            " rsrp_dbm, bars_reported, rtt_ms, effective_type, device_class, consent_id, asset_id, works)"
            " VALUES (:client_event_id, :cell, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326), :gps_accuracy_m, :t,"
            " :operator, :tech, :rsrp_dbm, :bars_reported, :rtt_ms, :effective_type, :device_class, :consent_id,"
            " :asset_id, :works) ON CONFLICT (client_event_id) DO NOTHING RETURNING id"
        ),
        {
            **sample.model_dump(exclude={"geom"}), "cell": cell_id, "lon": sample.geom.lon, "lat": sample.geom.lat,
            "works": works,
        },
    )  # fmt: skip
    return stored is not None


async def forget_consent(db: AsyncConnection, consent_id: UUID) -> int:
    """Remove places and times of all samples given under a revoked consent. Returns how many were changed."""
    result = await db.execute(
        text(
            "UPDATE signal_samples SET geom = NULL, cell_id = NULL, t_bucket = NULL, asset_id = NULL"
            " WHERE consent_id = :c AND geom IS NOT NULL"
        ),
        {"c": consent_id},
    )
    return int(result.rowcount)


async def calibration_rows(db: AsyncConnection, cells: DistrictCells) -> list[Any]:
    return list(
        (
            await db.execute(
                text(
                    "SELECT cell_id, ST_X(geom) lon, ST_Y(geom) lat, rsrp_dbm, works FROM signal_samples"
                    " WHERE works IS NOT NULL AND cell_id = ANY(:c) ORDER BY client_event_id"
                ),
                {"c": cells.cell_ids},
            )
        ).all()
    )


# ---------------------------------------------------------------- map data
_FEATURES = {
    "gap-map": (
        "SELECT ST_Transform(ST_Buffer(ST_Transform(c.geom, 32643), 50, 'endcap=square'), 4326) geom, c.cell_id,"
        " COALESCE(v.p_calibrated, v.p_model) p_signal, v.p_calibrated IS NOT NULL calibrated, v.evidence_status,"
        " c.population FROM demand_cells c JOIN coverage_cells v ON v.cell_id = c.cell_id AND v.operator = 'any'"
        " AND v.service = 'basic' WHERE c.district_id = :d AND COALESCE(v.p_calibrated, v.p_model) < 0.5"
        " ORDER BY c.population DESC, c.cell_id LIMIT :n"
    ),
    "towers": (
        "SELECT geom, id, operator, techs, sources, conf, height_m IS NULL height_assumed FROM towers"
        " WHERE district_id = :d ORDER BY id LIMIT :n"
    ),
    "candidates": (
        "SELECT geom, id, label, block_id, origin, site_type, cost_inr, 'placeholder cost, to be verified' cost_note"
        " FROM candidate_sites WHERE district_id = :d ORDER BY id LIMIT :n"
    ),
    "habitations": (
        "SELECT h.geom, h.id, h.name, h.block_id, h.population, h.deprivation_idx,"
        " COALESCE(v.p_calibrated, v.p_model) p_signal FROM habitations h LEFT JOIN coverage_cells v"
        " ON v.cell_id = h.cell_id AND v.operator = 'any' AND v.service = 'basic'"
        " WHERE h.district_id = :d ORDER BY h.id LIMIT :n"
    ),
}


async def features(db: AsyncConnection, layer: str, district_id: str, limit: int) -> list[dict[str, Any]]:
    rows = await db.execute(
        text(f"SELECT ST_AsGeoJSON(t.*, 'geom', 6) FROM ({_FEATURES[layer]}) t"), {"d": district_id, "n": limit}
    )
    return [json.loads(r[0]) for r in rows]


async def sample_features(db: AsyncConnection, bbox: tuple[float, float, float, float] | None,
                          limit: int) -> list[dict[str, Any]]:
    """Field signal samples as points (already coarsened to 50 m and 15 min; erased ones have no geom)."""
    where = "geom IS NOT NULL"
    params: dict[str, Any] = {"n": limit}
    if bbox:
        where += " AND geom && ST_MakeEnvelope(:x0, :y0, :x1, :y1, 4326)"
        params.update(x0=bbox[0], y0=bbox[1], x1=bbox[2], y1=bbox[3])
    rows = await db.execute(
        text(
            "SELECT ST_AsGeoJSON(t.*, 'geom', 6) FROM (SELECT geom, cell_id, works, bars_reported, effective_type,"
            f" operator, t_bucket FROM signal_samples WHERE {where} ORDER BY t_bucket DESC NULLS LAST LIMIT :n) t"
        ),
        params,
    )
    return [json.loads(r[0]) for r in rows]


def cell_lonlat(cell_id: str) -> tuple[float, float]:
    lon, lat = to_lonlat(*cell_centre(cell_id))
    return float(lon), float(lat)
