"""OWNER: M3. Hata-class rural path loss + DEM viewshed. Distances in meters, frequencies in MHz, heights in meters.

Okumura-Hata covers 150-1500 MHz and COST-231 Hata 1500-2000 MHz, both for 1-20 km, masts of 30-200 m and receivers
of 1-10 m. Outside those ranges the formulas are extrapolated (see is_extrapolated). The result is never lower than
free-space loss, which is the physical minimum.
"""

from typing import Any

import numpy as np
from numpy.typing import ArrayLike, NDArray
from scipy.special import ndtr  # type: ignore[import-untyped]

Floats = NDArray[np.float64]
_MIN_DISTANCE_M = 20.0


def path_loss_db(d_m: float, f_mhz: float, h_tx_m: float, h_rx_m: float = 1.5, environment: str = "rural") -> float:
    return float(path_loss(d_m, f_mhz, h_tx_m, h_rx_m, environment))


def path_loss(
    d_m: ArrayLike, f_mhz: float, h_tx_m: float, h_rx_m: float = 1.5, environment: str = "rural"
) -> Floats:
    """Median path loss in dB. environment: urban (small or medium city), suburban or rural (open)."""
    if f_mhz <= 0 or h_tx_m <= 0 or h_rx_m <= 0:
        raise ValueError("frequency and heights must be > 0")
    log_f, log_h = np.log10(f_mhz), np.log10(h_tx_m)
    log_d_km = np.log10(np.maximum(np.asarray(d_m, dtype=np.float64), _MIN_DISTANCE_M) / 1000)
    receiver = (1.1 * log_f - 0.7) * h_rx_m - (1.56 * log_f - 0.8)
    start = 69.55 + 26.16 * log_f if f_mhz <= 1500 else 46.3 + 33.9 * log_f
    loss = start - 13.82 * log_h - receiver + (44.9 - 6.55 * log_h) * log_d_km
    if environment == "suburban":
        loss = loss - 2 * np.log10(f_mhz / 28) ** 2 - 5.4
    elif environment == "rural":
        loss = loss - 4.78 * log_f**2 + 18.33 * log_f - 40.94
    elif environment != "urban":
        raise ValueError(f"unknown environment {environment!r}")
    free_space = 32.45 + 20 * log_f + 20 * log_d_km
    return np.asarray(np.maximum(loss, free_space), dtype=np.float64)


def is_extrapolated(d_m: float, f_mhz: float, h_tx_m: float, h_rx_m: float = 1.5) -> bool:
    """True if any input is outside the range the published formulas were fitted on."""
    return not (
        1000 <= d_m <= 20_000 and 150 <= f_mhz <= 2000 and 30 <= h_tx_m <= 200 and 1 <= h_rx_m <= 10
    )


def knife_edge_loss_db(v: ArrayLike) -> Floats:
    """Diffraction loss over one sharp ridge (ITU-R P.526). v <= -0.78 means a clear path and no loss."""
    v = np.maximum(np.asarray(v, dtype=np.float64), -10.0)  # also keeps -inf (no obstacle) out of the formula
    shifted = v - 0.1
    loss = 6.9 + 20 * np.log10(np.sqrt(shifted**2 + 1) + shifted)
    return np.asarray(np.where(v > -0.78, np.maximum(loss, 0.0), 0.0), dtype=np.float64)


def signal_probability(rsrp_dbm: ArrayLike, threshold_dbm: float, sigma_db: float) -> NDArray[Any]:
    """P(signal) = Phi((RSRP - threshold) / sigma): random shadowing around the predicted level."""
    return np.asarray(ndtr((np.asarray(rsrp_dbm) - threshold_dbm) / sigma_db))
