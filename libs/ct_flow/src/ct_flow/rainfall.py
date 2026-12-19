"""OWNER: M3. Storms and runoff (SCS curve number method)."""

from typing import Any

import numpy as np
from ct_engine.scenarios import generator
from numpy.typing import NDArray

Floats = NDArray[np.float64]


def runoff_mm(rainfall_mm: NDArray[Any], curve_number: float) -> Floats:
    """Runoff per time step along axis 0. Early rain soaks in; only the excess runs off.

    The method is defined for a whole storm, so it is applied to the running total and then differenced.
    """
    total = np.cumsum(np.asarray(rainfall_mm, dtype=np.float64), axis=0)
    storage = 25400 / curve_number - 254
    excess = np.maximum(total - 0.2 * storage, 0)
    cumulative = np.where(excess > 0, excess**2 / np.maximum(excess + storage, 1e-12), 0.0)
    return np.asarray(np.diff(cumulative, axis=0, prepend=np.zeros_like(cumulative[:1])), dtype=np.float64)


def storm_scenarios(
    seed: int, n_scenarios: int, hours: int = 48, mean_mm: float = 120.0, spread: float = 0.5, rain_hours: int = 12
) -> Floats:
    """Random storms, shape (hours, n_scenarios). Totals are gamma distributed around mean_mm.

    The defaults describe a generic heavy monsoon storm.   # [VERIFY] with IMD data for the pilot
    """
    if not 0 < rain_hours <= hours:
        raise ValueError("rain_hours must be between 1 and hours")
    rng = generator(seed, "rainfall")
    shape = 1 / spread**2
    total = rng.gamma(shape, mean_mm / shape, n_scenarios)
    pattern = np.zeros((hours, n_scenarios))
    pattern[:rain_hours] = rng.dirichlet(np.full(rain_hours, 2.0), n_scenarios).T
    return np.asarray(pattern * total, dtype=np.float64)
