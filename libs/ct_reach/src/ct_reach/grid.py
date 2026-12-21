"""OWNER: M3. The 100 m cell grid in EPSG:32643 (UTM 43N).

Row and column count from the UTM origin, not from the edge of the study area: row = floor(northing / 100) and
col = floor(easting / 100). So a place keeps the same cell_id when the area is enlarged. Rows grow northwards.
"""

import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import numpy as np
import rasterio  # type: ignore[import-untyped]
from numpy.typing import ArrayLike, NDArray
from pyproj import Transformer
from rasterio.transform import Affine  # type: ignore[import-untyped]
from rasterio.warp import Resampling, reproject  # type: ignore[import-untyped]

CELL_M = 100
EPSG = 32643
Floats = NDArray[np.float64]
_CELL_ID = re.compile(r"r(\d+)c(\d+)")


@cache
def _transformer(source: int, target: int) -> Transformer:
    return Transformer.from_crs(source, target, always_xy=True)


def to_metric(lon: ArrayLike, lat: ArrayLike) -> tuple[Floats, Floats]:
    """EPSG:4326 lon, lat -> easting, northing in meters."""
    x, y = _transformer(4326, EPSG).transform(np.asarray(lon), np.asarray(lat))
    return np.asarray(x, dtype=np.float64), np.asarray(y, dtype=np.float64)


def to_lonlat(x_m: ArrayLike, y_m: ArrayLike) -> tuple[Floats, Floats]:
    lon, lat = _transformer(EPSG, 4326).transform(np.asarray(x_m), np.asarray(y_m))
    return np.asarray(lon, dtype=np.float64), np.asarray(lat, dtype=np.float64)


def cell_id_at(x_m: float, y_m: float) -> str:
    return f"r{int(y_m // CELL_M)}c{int(x_m // CELL_M)}"


def cell_centre(cell_id: str) -> tuple[float, float]:
    """Easting and northing of the middle of a cell."""
    match = _CELL_ID.fullmatch(cell_id)
    if match is None:
        raise ValueError(f"not a cell_id: {cell_id!r}")
    return (int(match[2]) + 0.5) * CELL_M, (int(match[1]) + 0.5) * CELL_M


@dataclass(frozen=True)
class Grid:
    """A rectangular window of cells. Cells are numbered row by row, starting in the south-west corner."""

    row0: int
    col0: int
    n_rows: int
    n_cols: int

    @classmethod
    def covering(cls, x_m: ArrayLike, y_m: ArrayLike, margin_m: float = 0) -> "Grid":
        """Smallest grid containing all points plus a margin."""
        x, y = np.asarray(x_m, dtype=np.float64), np.asarray(y_m, dtype=np.float64)
        row0, col0 = int((y.min() - margin_m) // CELL_M), int((x.min() - margin_m) // CELL_M)
        row1, col1 = int((y.max() + margin_m) // CELL_M), int((x.max() + margin_m) // CELL_M)
        return cls(row0, col0, row1 - row0 + 1, col1 - col0 + 1)

    @property
    def n_cells(self) -> int:
        return self.n_rows * self.n_cols

    def position(self, x_m: ArrayLike, y_m: ArrayLike) -> tuple[Floats, Floats]:
        """Fractional row/column in an array of shape (n_rows, n_cols); whole numbers are cell centres."""
        row = np.asarray(y_m, dtype=np.float64) / CELL_M - self.row0 - 0.5
        col = np.asarray(x_m, dtype=np.float64) / CELL_M - self.col0 - 0.5
        return row, col

    def index(self, x_m: ArrayLike, y_m: ArrayLike) -> NDArray[np.int64]:
        """Cell number of each point, or -1 outside the grid."""
        row = np.floor(np.asarray(y_m, dtype=np.float64) / CELL_M).astype(np.int64) - self.row0
        col = np.floor(np.asarray(x_m, dtype=np.float64) / CELL_M).astype(np.int64) - self.col0
        inside = (row >= 0) & (row < self.n_rows) & (col >= 0) & (col < self.n_cols)
        return np.asarray(np.where(inside, row * self.n_cols + col, -1), dtype=np.int64)

    def centres(self) -> tuple[Floats, Floats]:
        """Easting and northing of every cell centre, in cell order."""
        row, col = np.divmod(np.arange(self.n_cells), self.n_cols)
        return (col + self.col0 + 0.5) * CELL_M, (row + self.row0 + 0.5) * CELL_M

    def cell_id(self, index: int) -> str:
        row, col = divmod(int(index), self.n_cols)
        return f"r{row + self.row0}c{col + self.col0}"

    def within(self, x_m: float, y_m: float, radius_m: float) -> NDArray[np.int64]:
        """Cells whose centre is at most radius_m from a point."""
        row, col = (float(v) for v in self.position(x_m, y_m))
        reach = radius_m / CELL_M
        rows = np.arange(max(0, int(np.ceil(row - reach))), min(self.n_rows, int(row + reach) + 1))
        cols = np.arange(max(0, int(np.ceil(col - reach))), min(self.n_cols, int(col + reach) + 1))
        r, c = np.meshgrid(rows, cols, indexing="ij")
        near = np.hypot(r - row, c - col) <= reach
        return np.asarray(r[near] * self.n_cols + c[near], dtype=np.int64)

    def read_raster(self, path: str | Path, method: str) -> NDArray[Any]:
        """Resample a raster file to this grid as an array (n_rows, n_cols).

        method: "sum" for counts such as population, "bilinear" for elevation, "mode" for land-cover classes.
        Cells without data become NaN.
        """
        out = np.full((self.n_rows, self.n_cols), np.nan)
        top = (self.row0 + self.n_rows) * CELL_M
        with rasterio.open(path) as source:
            reproject(
                rasterio.band(source, 1),
                out,
                dst_transform=Affine(CELL_M, 0, self.col0 * CELL_M, 0, -CELL_M, top),
                dst_crs=f"EPSG:{EPSG}",
                dst_nodata=np.nan,
                resampling=Resampling[method],
            )
        return out[::-1]  # rasters start in the north, our rows start in the south
