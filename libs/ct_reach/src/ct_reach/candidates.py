"""OWNER: M3. Where a new tower could stand: hilltops, public buildings and existing sites near signal gaps."""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from scipy.ndimage import maximum_filter, minimum_filter  # type: ignore[import-untyped]

from ct_reach.config import load
from ct_reach.grid import CELL_M
from ct_reach.signal_model import Terrain

Floats = NDArray[np.float64]
MIN_PROMINENCE_M = 20.0
MAX_SLOPE_DEG = 15.0
NEAR_GAP_M = 5000.0


@dataclass(frozen=True)
class SiteOption:
    x_m: float
    y_m: float
    origin: str
    """public_building, existing_site or hilltop. Earlier in this list = preferred when two are too close."""


_PREFERENCE = {"public_building": 0, "existing_site": 1, "hilltop": 2}


def slope_deg(elevation_m: Floats) -> Floats:
    d_row, d_col = np.gradient(elevation_m, CELL_M)
    return np.asarray(np.degrees(np.arctan(np.hypot(d_row, d_col))), dtype=np.float64)


def hilltops(terrain: Terrain, window_m: float = 1500.0) -> list[SiteOption]:
    """Highest cell within window_m that rises at least 20 m above the lowest ground in that window.

    This height difference is a simple stand-in for true topographic prominence.
    """
    size = 2 * int(window_m / CELL_M) + 1
    z = terrain.elevation_m
    peak = (z == maximum_filter(z, size)) & (z - minimum_filter(z, size) >= MIN_PROMINENCE_M)
    x, y = terrain.grid.centres()
    return [SiteOption(float(x[c]), float(y[c]), "hilltop") for c in np.flatnonzero(peak)]


def feasible_options(
    terrain: Terrain, options: Sequence[SiteOption], gap_cells: NDArray[np.int64], min_spacing_m: float
) -> list[SiteOption]:
    """Drop options on water, forest or steep ground, far from every gap, or too close to a preferred one."""
    grid = terrain.grid
    banned = np.isin(terrain.land_cover.ravel(), load("clutter")["no_build"])
    steep = slope_deg(terrain.elevation_m).ravel() >= MAX_SLOPE_DEG
    is_gap = np.zeros(grid.n_cells, dtype=bool)
    is_gap[gap_cells] = True
    kept: list[SiteOption] = []
    for o in sorted(options, key=lambda o: (_PREFERENCE[o.origin], o.x_m, o.y_m)):
        cell = int(grid.index(o.x_m, o.y_m))
        if cell < 0 or banned[cell] or steep[cell]:
            continue
        if not is_gap[grid.within(o.x_m, o.y_m, NEAR_GAP_M)].any():
            continue
        if all(np.hypot(o.x_m - k.x_m, o.y_m - k.y_m) >= min_spacing_m for k in kept):
            kept.append(o)
    return kept
