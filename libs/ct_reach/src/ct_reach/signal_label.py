"""OWNER: M3. Turn field samples into yes/no signal labels for calibration.

The works/broken rule belongs to M2 (ct_belief.evidence_map.sample_to_vote), so it is passed in, not copied here.
"""

from collections.abc import Callable, Sequence

import numpy as np
from civictrack_contracts.enums import Vote
from civictrack_contracts.models import SignalSampleIn
from numpy.typing import NDArray


def signal_labels(
    samples: Sequence[SignalSampleIn], sample_to_vote: Callable[[SignalSampleIn], Vote]
) -> NDArray[np.bool_]:
    """True where the sample shows working signal."""
    return np.array([sample_to_vote(s) == Vote.WORKS for s in samples], dtype=bool)


def measured_rsrp(samples: Sequence[SignalSampleIn]) -> NDArray[np.float64]:
    """Real RSRP readings, NaN for browser samples (browsers cannot read RSRP)."""
    return np.array([np.nan if s.rsrp_dbm is None else s.rsrp_dbm for s in samples], dtype=np.float64)
