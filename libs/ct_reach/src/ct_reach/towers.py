"""OWNER: M3. One tower list from several incomplete sources.

Tower lists are never proof of "no coverage": a missing tower may simply be unlisted (see gap_map.evidence_status).
"""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

MERGE_DISTANCE_M = 100.0
# Chance that a record from this source is a real, correctly placed tower.   [VERIFY] with the field survey
SOURCE_QUALITY = {"field_survey": 0.95, "dbn": 0.8, "tarang_sanchar": 0.8, "opencellid": 0.5, "inferred": 0.3}


@dataclass(frozen=True)
class TowerRecord:
    operator: str
    tech: str
    source: str
    x_m: float
    y_m: float


@dataclass(frozen=True)
class Tower:
    operator: str
    techs: frozenset[str]
    sources: tuple[str, ...]
    x_m: float
    y_m: float
    conf: float


def merge_sources(records: Sequence[TowerRecord]) -> list[Tower]:
    """Merge records of one operator within 100 m. More independent sources give a higher confidence."""
    for r in records:
        if r.source not in SOURCE_QUALITY:
            raise ValueError(f"unknown tower source {r.source!r}")
    best_first = sorted(records, key=lambda r: (-SOURCE_QUALITY[r.source], r.operator, r.x_m, r.y_m, r.tech))
    groups: list[list[TowerRecord]] = []
    for r in best_first:
        for group in groups:
            anchor = group[0]  # comparing with the best record only avoids long chains of neighbours
            if anchor.operator == r.operator and np.hypot(anchor.x_m - r.x_m, anchor.y_m - r.y_m) <= MERGE_DISTANCE_M:
                group.append(r)
                break
        else:
            groups.append([r])
    return [_merge(group) for group in groups]


def _merge(group: Sequence[TowerRecord]) -> Tower:
    quality = np.array([SOURCE_QUALITY[r.source] for r in group])
    sources = tuple(sorted({r.source for r in group}))
    return Tower(
        operator=group[0].operator,
        techs=frozenset(r.tech for r in group),
        sources=sources,
        x_m=float(np.average([r.x_m for r in group], weights=quality)),
        y_m=float(np.average([r.y_m for r in group], weights=quality)),
        conf=float(1 - np.prod([1 - SOURCE_QUALITY[s] for s in sources])),
    )


def infer_site(x_m: NDArray[np.float64], y_m: NDArray[np.float64], rsrp_dbm: NDArray[np.float64]) -> tuple[float, float]:
    """Rough tower position: centre of the measurements, weighted by received power in milliwatts."""
    if len(x_m) < 3:
        raise ValueError("need at least 3 measurements")
    power = 10 ** ((rsrp_dbm - rsrp_dbm.max()) / 10)
    return float(np.average(x_m, weights=power)), float(np.average(y_m, weights=power))
