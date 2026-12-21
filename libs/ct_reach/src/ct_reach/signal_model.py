"""OWNER: M3. Predicted signal of one site on the cell grid: path loss + terrain + clutter (the link budget)."""

from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray

from ct_reach.config import load
from ct_reach.grid import CELL_M, Grid
from ct_reach.propagation import path_loss
from ct_reach.viewshed import terrain_effect

Floats = NDArray[np.float64]
MAX_RADIUS_M = 10_000.0


@dataclass(frozen=True)
class Site:
    """An existing or possible tower. Use `assumed_site` when height or power is unknown."""

    site_id: str
    x_m: float
    y_m: float
    height_m: float
    rsrp_eirp_dbm: float
    frequency_mhz: float
    conf: float = 1.0
    """Chance that the tower exists (1 for candidates)."""


def assumed_site(site_id: str, x_m: float, y_m: float, tower_class: str | None = None, conf: float = 1.0) -> Site:
    """Fill unknown height, power and frequency from config/propagation.yaml. These are assumptions."""
    config = load("propagation")
    values = config["tower_classes"][tower_class or config["defaults"]["tower_class"]]
    return Site(
        site_id, x_m, y_m, values["height_m"], values["rsrp_eirp_dbm"], config["defaults"]["frequency_mhz"], conf
    )


@dataclass(frozen=True)
class SiteSignal:
    """Prediction for the cells around one site. All arrays have one entry per cell in `cells`."""

    site: Site
    cells: NDArray[np.int64]
    dx_m: Floats
    dy_m: Floats
    rsrp_dbm: Floats
    line_of_sight: NDArray[np.bool_]
    height_above_receiver_m: Floats

    @property
    def distance_m(self) -> Floats:
        return np.asarray(np.hypot(self.dx_m, self.dy_m), dtype=np.float64)


@dataclass(frozen=True)
class Terrain:
    """Elevation and land cover on a grid, both with shape (n_rows, n_cols)."""

    grid: Grid
    elevation_m: Floats
    land_cover: NDArray[Any]
    """ESA WorldCover class per cell. Unknown classes get no clutter loss."""

    def __post_init__(self) -> None:
        shape = (self.grid.n_rows, self.grid.n_cols)
        if self.elevation_m.shape != shape or self.land_cover.shape != shape:
            raise ValueError(f"elevation and land cover must have shape {shape}")
        if not np.isfinite(self.elevation_m).all():
            raise ValueError("elevation has gaps; fill them before predicting signal")

    def clutter_loss_db(self) -> Floats:
        loss = np.zeros(self.grid.n_cells)
        for land_class, value in load("clutter")["loss_db"].items():
            loss[self.land_cover.ravel() == land_class] = value
        return loss


def predict(terrain: Terrain, site: Site, radius_m: float = MAX_RADIUS_M) -> SiteSignal:
    grid, h_rx = terrain.grid, float(load("propagation")["receiver_height_m"])
    cells = grid.within(site.x_m, site.y_m, radius_m)
    x, y = grid.centres()
    dx, dy = x[cells] - site.x_m, y[cells] - site.y_m
    row, col = np.divmod(cells, grid.n_cols)
    tx_row, tx_col = (float(v) for v in grid.position(site.x_m, site.y_m))
    effect = terrain_effect(
        terrain.elevation_m, CELL_M, (tx_row, tx_col), site.height_m, row, col, h_rx, site.frequency_mhz
    )
    loss = path_loss(np.hypot(dx, dy), site.frequency_mhz, site.height_m, h_rx)
    rsrp = site.rsrp_eirp_dbm - loss - effect.loss_db - terrain.clutter_loss_db()[cells]
    edge_row = int(np.clip(round(tx_row), 0, grid.n_rows - 1))
    edge_col = int(np.clip(round(tx_col), 0, grid.n_cols - 1))
    above = terrain.elevation_m[edge_row, edge_col] + site.height_m - terrain.elevation_m.ravel()[cells]
    return SiteSignal(site, cells, dx, dy, rsrp, effect.line_of_sight, above)


def combined_probability(n_cells: int, parts: list[tuple[NDArray[np.int64], Floats]]) -> Floats:
    """Chance that at least one site serves each cell: 1 - prod(1 - p)."""
    none = np.ones(n_cells)
    for cells, probability in parts:
        none[cells] *= 1 - probability
    return 1 - none
