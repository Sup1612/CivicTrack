"""OWNER: M1. Integrity checks -> integrity_weight in [0,1] + flags. Evidence is NEVER rejected for integrity
reasons, only down-weighted (M2 multiplies by reliability later). This is abuse/GPS/rate weighting, not reliability.

    GPS: within CT_GPS_RADIUS_M (150 m) of the asset AND gps_accuracy_m <= 100      -> 1.0
         no GPS, accuracy worse than 100 m, or outside radius                         -> 0.3 + flag remote_origin
         (IVR/SMS/panchayat-console evidence has no GPS by nature: weight 1.0, flag remote_channel)
    Rate limits (sliding windows): reports 5/h/device, votes 20/day/rater, signal 60/day/device
         exceeded -> weight 0.1 + flag rate_limited
    cluster_key = sha256(device_id or rater_id)[:12]; if same phone prefix(6) + same panchayat voted within
         10 min -> append "|pfx:<prefix>" and flag linked_device   (M2 collapses votes by cluster_key)
    tech_linked / reporter_linked: vote by the ticket's technician / by the original reporter (M2 down-weights)
Final weight = min over the components."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from civictrack_contracts import Channel, EvidenceKind

from app.core import ratelimit
from app.core.config import settings
from app.core.redis import get_redis
from app.domains.ticketing.priority import haversine_m

NO_GPS_CHANNELS = frozenset({Channel.IVR, Channel.SMS, Channel.PANCHAYAT_CONSOLE})


@dataclass
class IntegrityResult:
    weight: float = 1.0
    flags: list[str] = field(default_factory=list)
    cluster_key: str | None = None

    def down(self, w: float, flag: str) -> None:
        self.weight = min(self.weight, w)
        if flag not in self.flags:
            self.flags.append(flag)


def gps_weight(channel: Channel, lon: float | None, lat: float | None, accuracy_m: float | None,
               asset_lon: float | None, asset_lat: float | None) -> tuple[float, str | None, float | None]:
    """Returns (weight, flag, distance_m)."""
    if channel in NO_GPS_CHANNELS and lon is None:
        return 1.0, "remote_channel", None
    if lon is None or lat is None or asset_lon is None or asset_lat is None:
        return 0.3, "remote_origin", None
    d = haversine_m(lon, lat, asset_lon, asset_lat)
    if d <= settings.gps_radius_m and accuracy_m is not None and accuracy_m <= settings.gps_max_accuracy_m:
        return 1.0, None, d
    return 0.3, "remote_origin", d


def base_cluster_key(device_id: str | None, rater_id: str | None) -> str | None:
    ident = device_id or rater_id
    return hashlib.sha256(ident.encode()).hexdigest()[:12] if ident else None


async def rate_limited(kind: EvidenceKind, device_id: str | None, rater_id: str | None) -> bool:
    if kind == EvidenceKind.CITIZEN_REPORT and (device_id or rater_id):
        return not await ratelimit.hit(f"report:{device_id or rater_id}", settings.rl_reports_per_h_device, 3600)
    if kind == EvidenceKind.CITIZEN_CONFIRMATION and rater_id:
        return not await ratelimit.hit(f"vote:{rater_id}", settings.rl_votes_per_day_rater, 86400)
    if kind == EvidenceKind.SIGNAL_SAMPLE and (device_id or rater_id):
        return not await ratelimit.hit(f"signal:{device_id or rater_id}", settings.rl_signal_per_day_device, 86400)
    return False


async def phone_prefix_linked(prefix: str | None, panchayat_id: str | None, ticket_or_asset: str,
                              cluster: str | None) -> bool:
    """True if a *different* cluster with the same phone prefix voted on the same target in the same panchayat
    within 10 minutes."""
    if not prefix or not panchayat_id:
        return False
    r = get_redis()
    k = f"ct:pfx:{panchayat_id}:{prefix}:{ticket_or_asset}"
    seen = await r.smembers(k)
    await r.sadd(k, cluster or "-")
    await r.expire(k, 600)
    others = {s.decode() if isinstance(s, bytes) else s for s in seen} - {cluster or "-"}
    return bool(others)
