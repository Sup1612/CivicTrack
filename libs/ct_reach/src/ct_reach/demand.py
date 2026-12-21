"""OWNER: M3. Who needs signal where: population, deprivation and important facilities per cell."""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from sklearn.cluster import DBSCAN  # type: ignore[import-untyped]

from ct_reach.config import load
from ct_reach.grid import Grid

Floats = NDArray[np.float64]


@dataclass(frozen=True)
class Facility:
    kind: str
    """A key of facility_weight in config/criticality.yaml."""
    x_m: float
    y_m: float
    reporting_reachability: float | None = None
    """R(a) for Water ATMs, if already known."""


def facility_criticality(grid: Grid, facilities: Sequence[Facility]) -> Floats:
    """Sum of crit_f per cell. Water ATMs nobody can report from count more, so towers that close blind spots win."""
    config = load("criticality")
    total = np.zeros(grid.n_cells)
    for f in facilities:
        cell = int(grid.index(f.x_m, f.y_m))
        if cell < 0:
            continue
        value = float(config["facility_weight"][f.kind])
        reach = f.reporting_reachability
        if f.kind == "water_atm" and reach is not None and reach < config["reachability_threshold"]:
            value *= 1 + float(config["blind_spot_bonus"])
        total[cell] += value
    return total


@dataclass(frozen=True)
class Habitation:
    x_m: float
    y_m: float
    n_buildings: int


def habitations_from_buildings(x_m: Floats, y_m: Floats, min_buildings: int = 5) -> list[Habitation]:
    """Group buildings at most 150 m apart (DBSCAN) when there is no official habitation layer."""
    if len(x_m) == 0:
        return []
    labels = DBSCAN(eps=150, min_samples=min_buildings).fit_predict(np.column_stack([x_m, y_m]))
    return [
        Habitation(float(x_m[labels == k].mean()), float(y_m[labels == k].mean()), int((labels == k).sum()))
        for k in range(labels.max() + 1)
    ]
