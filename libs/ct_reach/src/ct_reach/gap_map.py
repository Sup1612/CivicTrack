"""OWNER: M3. Where signal is probably missing, and how sure we are.

Rule M3-V12: never say "no coverage" because no tower is listed. Without field samples that agree, a gap is
"unverified".
"""

from enum import StrEnum

import numpy as np
from numpy.typing import NDArray

Floats = NDArray[np.float64]
GAP_THRESHOLD = 0.5
MIN_SAMPLES = 2


class EvidenceStatus(StrEnum):
    LIKELY_SIGNAL = "likely_signal"
    UNVERIFIED_GAP = "unverified_gap"
    MEASURED_GAP = "measured_gap"


def evidence_status(
    p_calibrated: Floats, n_works: NDArray[np.int64], n_broken: NDArray[np.int64]
) -> NDArray[np.str_]:
    """Status per cell. A gap counts as measured only with at least 2 samples, most of them without signal."""
    gap = p_calibrated < GAP_THRESHOLD
    measured = (n_works + n_broken >= MIN_SAMPLES) & (n_broken > n_works)
    return np.select(
        [~gap, measured],
        [EvidenceStatus.LIKELY_SIGNAL.value, EvidenceStatus.MEASURED_GAP.value],
        EvidenceStatus.UNVERIFIED_GAP.value,
    )


def unmet_demand(p_calibrated: Floats, demand_weight: Floats) -> Floats:
    """Demand in gap cells, the colour scale of the gap map. Cells with signal are 0."""
    return np.asarray(np.where(p_calibrated < GAP_THRESHOLD, demand_weight * (1 - p_calibrated), 0.0))
