"""OWNER: M3. Line of sight and ridge diffraction over a terrain grid (Deygout, single edge)."""

from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray
from scipy.ndimage import map_coordinates  # type: ignore[import-untyped]

from ct_reach.propagation import knife_edge_loss_db

Floats = NDArray[np.float64]
EFFECTIVE_EARTH_RADIUS_M = 6_371_000 * 4 / 3
"""Radio paths bend slightly around the Earth, which is modelled as a larger Earth."""


@dataclass(frozen=True)
class TerrainEffect:
    loss_db: Floats
    line_of_sight: NDArray[np.bool_]


def terrain_effect(
    elevation_m: NDArray[Any],
    cell_m: float,
    tx: tuple[float, float],
    h_tx_m: float,
    rx_row: NDArray[Any],
    rx_col: NDArray[Any],
    h_rx_m: float,
    f_mhz: float,
) -> TerrainEffect:
    """Loss from the worst obstacle between a tower and many receivers.

    tx, rx_row and rx_col are (fractional) row/column positions in `elevation_m`. The path is sampled about once
    per cell, so ridges narrower than a cell can be missed.
    """
    rx_row, rx_col = np.asarray(rx_row, dtype=np.float64), np.asarray(rx_col, dtype=np.float64)
    if rx_row.size == 0:
        return TerrainEffect(np.zeros(0), np.zeros(0, dtype=bool))
    d_row, d_col = rx_row - tx[0], rx_col - tx[1]
    distance = np.maximum(np.hypot(d_row, d_col) * cell_m, 1.0)
    steps = max(2, int(np.ceil(distance.max() / cell_m)))
    t = (np.arange(1, steps) / steps)[:, None]  # fractions along the path, both ends excluded

    ground = _sample(elevation_m, tx[0] + t * d_row, tx[1] + t * d_col)
    top_tx = _sample(elevation_m, np.array([tx[0]]), np.array([tx[1]]))[0] + h_tx_m
    top_rx = _sample(elevation_m, rx_row, rx_col) + h_rx_m
    d1, d2 = t * distance, (1 - t) * distance
    bulge = d1 * d2 / (2 * EFFECTIVE_EARTH_RADIUS_M)
    above_ray = ground + bulge - (top_tx + t * (top_rx - top_tx))
    wavelength = 299.792458 / f_mhz
    v = above_ray * np.sqrt(2 * distance / (wavelength * d1 * d2))
    # Samples right next to either end belong to the site itself, not to an obstacle.
    v = np.where(np.minimum(d1, d2) < cell_m / 2, -np.inf, v)
    worst = v.max(axis=0)
    return TerrainEffect(knife_edge_loss_db(worst), worst < 0)


def _sample(grid: NDArray[Any], row: Floats, col: Floats) -> Floats:
    """Bilinear interpolation. Points outside the grid take the nearest edge value."""
    return np.asarray(map_coordinates(grid, [row, col], order=1, mode="nearest", output=np.float64))
