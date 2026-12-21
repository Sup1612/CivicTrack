"""OWNER: M3. Evidence about blocked channels. The belief itself is M2's: blocked = 1 - p_good of the edge."""

from collections.abc import Mapping
from datetime import datetime
from uuid import UUID

import numpy as np
from civictrack_contracts.enums import Channel, EvidenceKind
from civictrack_contracts.models import BeliefState, EvidenceIn
from numpy.typing import NDArray

CHANGE_THRESHOLD = 0.2  # rise of the vegetation or built-up index   # [VERIFY] on known blocked channels
MIN_PIXELS = 5


def satellite_evidence(
    edge_id: UUID, index_before: NDArray[np.float64], index_after: NDArray[np.float64], observed_at: datetime
) -> EvidenceIn | None:
    """Evidence for M1's record_evidence() if the 30 m channel buffer changed strongly, else None.

    The arrays hold the same Sentinel-2 pixels at two dates; cloudy pixels are NaN. M2 decides what it is worth.
    """
    change = np.asarray(index_after) - np.asarray(index_before)
    change = change[np.isfinite(change)]
    if change.size < MIN_PIXELS or np.median(change) < CHANGE_THRESHOLD:
        return None
    return EvidenceIn(
        client_event_id=f"sat-{edge_id}-{observed_at:%Y%m%d}",
        kind=EvidenceKind.SATELLITE_CHANGE,
        edge_id=edge_id,
        channel=Channel.API,
        t=observed_at,
        value={"median_index_change": round(float(np.median(change)), 4), "n_pixels": int(change.size)},
    )


def possibly_blocked(beliefs: Mapping[str, BeliefState], min_p_blocked: float = 0.2) -> list[str]:
    """Edges worth considering for repair. Edges without any belief are not included."""
    return sorted(e for e, b in beliefs.items() if 1 - b.p_good >= min_p_blocked)
