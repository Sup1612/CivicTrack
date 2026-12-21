"""OWNER: M3. Reporting reachability R(a): can a citizen standing near asset a send a report at all?

R = 1 - prod over channels (1 - P_channel). The channels share the same towers, so they are not truly independent
and R is somewhat optimistic. The formula is fixed by the spec; compare assets with it rather than reading it as an
exact probability.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import numpy as np
from civictrack_contracts.enums import Channel
from civictrack_contracts.models import GeoPoint, ReachabilityItem
from numpy.typing import NDArray

from ct_reach.config import load
from ct_reach.grid import Grid, to_lonlat

Floats = NDArray[np.float64]
WALK_M = 500.0
SERVED_M = 1000.0
SPOT_MIN_PROB = 0.8
SPOT_SEARCH_M = 5000.0
PUBLIC_DETOUR = 1.25
"""A public place is preferred over a nearer private one if it is at most this many times as far."""


def mix_operators(per_operator: Mapping[str, Floats]) -> Floats:
    """Chance that a random resident's phone has signal. Operators without data count as no signal."""
    share = load("operators")["market_share"]
    unknown = set(per_operator) - set(share)
    if unknown or not per_operator:
        raise ValueError(f"operators missing from operators.yaml or no data: {sorted(unknown)}")
    return np.asarray(sum(share[o] * p for o, p in per_operator.items()), dtype=np.float64)


@dataclass(frozen=True)
class AssetReach:
    item: ReachabilityItem
    pop_served: float


def asset_reachability(
    grid: Grid,
    data_prob: Floats,
    basic_prob: Floats,
    population: Floats,
    assets: Sequence[tuple[UUID, float, float]],
    public_cells: NDArray[Any] | None = None,
) -> list[AssetReach]:
    """data_prob: >= 3G per cell, for the web app. basic_prob: >= 2G per cell, for calls and SMS.

    assets: (asset_id, easting, northing). The best cell within a 500 m walk counts for each channel.
    """
    success = load("operators")["channel_success"]
    threshold = float(load("criticality")["reachability_threshold"])
    is_public = np.zeros(grid.n_cells, dtype=bool)
    if public_cells is not None:
        is_public[public_cells] = True
    x, y = grid.centres()
    results = []
    for asset_id, ax, ay in assets:
        walk = grid.within(ax, ay, WALK_M)
        data = float(data_prob[walk].max(initial=0)) * success["data"]
        basic = float(basic_prob[walk].max(initial=0))
        channel = {Channel.SMS: basic * success["sms"], Channel.IVR: basic * success["voice"], Channel.QR_PWA: data}
        r = 1 - float(np.prod([1 - p for p in channel.values()]))
        # With no signal at all only the web app still helps: it stores the report and sends it later.
        best = max(channel, key=channel.__getitem__) if max(channel.values()) >= 0.05 else Channel.QR_PWA

        near = grid.within(ax, ay, SPOT_SEARCH_M)
        spots = near[basic_prob[near] >= SPOT_MIN_PROB]
        spot, distance = None, None
        if spots.size:
            away = np.hypot(x[spots] - ax, y[spots] - ay)
            public = np.where(is_public[spots] & (away <= away.min() * PUBLIC_DETOUR), away, np.inf)
            pick = int(np.argmin(public if np.isfinite(public).any() else away))
            lon, lat = to_lonlat(x[spots[pick]], y[spots[pick]])
            spot, distance = GeoPoint(lon=float(lon), lat=float(lat)), float(away[pick])
        item = ReachabilityItem(
            asset_id=asset_id,
            reporting_reachability=r,
            below_threshold=r < threshold,
            best_fallback_channel=best,
            nearest_signal_spot=spot,
            nearest_signal_spot_distance_m=distance,
        )
        results.append(AssetReach(item, float(population[grid.within(ax, ay, SERVED_M)].sum())))
    return results
