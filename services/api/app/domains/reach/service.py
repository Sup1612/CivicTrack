"""OWNER: M3. REACH use cases: coverage, calibration, reachability and signal samples."""

from datetime import datetime
from typing import Any
from uuid import UUID

import numpy as np
from civictrack_contracts import EventName
from civictrack_contracts.enums import Channel, EvidenceKind, Vote
from civictrack_contracts.models import EvidenceIn, GeoPoint, SignalSampleIn
from ct_reach.calibration import NO_SITE_RSRP, Samples, SignalCalibrator, cell_features, evaluate
from ct_reach.config import load
from ct_reach.gap_map import evidence_status
from ct_reach.grid import cell_id_at, to_lonlat, to_metric
from ct_reach.propagation import signal_probability
from ct_reach.reachability import asset_reachability, mix_operators
from ct_reach.signal_model import combined_probability, predict

from app.domains.reach import platform
from app.domains.reach import repository as repo

SAMPLE_GRID_M = 50
SAMPLE_MINUTES = 15
MIN_CALIBRATION_SAMPLES = 100
MIN_AUC = 0.75
_AT_LEAST_3G = {"3g", "4g", "5g"}


def coarsen(sample: SignalSampleIn) -> tuple[SignalSampleIn, str]:
    """Privacy (M3-V20): 15-minute bucket and the middle of a 50 m square. Returns the sample and its cell_id."""
    x, y = (float(v) for v in to_metric(sample.geom.lon, sample.geom.lat))
    x, y = ((v // SAMPLE_GRID_M + 0.5) * SAMPLE_GRID_M for v in (x, y))
    lon, lat = to_lonlat(x, y)
    t: datetime = sample.t
    t = t.replace(minute=t.minute - t.minute % SAMPLE_MINUTES, second=0, microsecond=0)
    place = GeoPoint(lon=float(lon), lat=float(lat))
    return sample.model_copy(update={"geom": place, "t": t}), cell_id_at(x, y)


def as_evidence(sample: SignalSampleIn, cell_id: str) -> EvidenceIn:
    """What M2 gets to see. It carries the coarse place and time only. M1 needs the consent id, also to erase it."""
    readings = sample.model_dump(
        mode="json", include={"operator", "tech", "rsrp_dbm", "bars_reported", "rtt_ms", "effective_type", "device_class"}
    )
    return EvidenceIn(
        client_event_id=sample.client_event_id,
        kind=EvidenceKind.SIGNAL_SAMPLE,
        cell_id=cell_id,
        channel=Channel.QR_PWA if sample.device_class == "pwa" else Channel.API,
        geom=sample.geom,
        gps_accuracy_m=sample.gps_accuracy_m,
        t=sample.t,
        value={"consent_id": str(sample.consent_id), **{k: v for k, v in readings.items() if v is not None}},
    )


async def ingest_sample(raw: SignalSampleIn, user: Any = None) -> bool:
    """Store one sample and hand it to M1 as evidence, or do neither. False for a repeated client_event_id."""
    sample, cell_id = coarsen(raw)
    async with platform.transaction() as db:
        if not await repo.consent_is_valid(db, sample.consent_id):
            raise PermissionError("no valid consent for signal samples")
        works = platform.sample_to_vote()(sample) == Vote.WORKS
        if not await repo.add_sample(db, sample, cell_id, works):
            return False
        await platform.record_evidence(as_evidence(sample, cell_id), db, user)  # an error here also undoes the stored row
    return True


async def forget_samples(consent_id: UUID) -> int:
    """Erase place and time of all samples of a withdrawn consent. Returns how many were changed."""
    async with platform.transaction() as db:
        if not await repo.consent_is_revoked(db, consent_id):
            raise ValueError("this consent has not been withdrawn")
        return await repo.forget_consent(db, consent_id)


async def update_coverage(district_id: str) -> None:
    """Predict signal for every operator and for the mix of all of them."""
    async with platform.transaction() as db:
        cells = await repo.load_cells(db, district_id)
        towers = await repo.load_towers(db, district_id)
        n = cells.terrain.grid.n_cells
        config = load("propagation")
        threshold, sigma = config["signal_threshold_dbm"], config["shadow_sigma_db"]
        parts: dict[tuple[str, str], list[tuple[np.ndarray, np.ndarray]]] = {}
        for tower in towers:
            signal = predict(cells.terrain, tower.site)
            p = tower.site.conf * signal_probability(signal.rsrp_dbm, threshold, sigma)
            parts.setdefault((tower.operator, "basic"), []).append((signal.cells, p))
            if tower.techs & _AT_LEAST_3G:
                parts.setdefault((tower.operator, "data"), []).append((signal.cells, p))

        good, bad = await repo.sample_counts(db, cells)
        for service in ("basic", "data"):
            by_operator = {}
            for operator in load("operators")["market_share"]:
                by_operator[operator] = combined_probability(n, parts.get((operator, service), []))
                await repo.save_coverage(db, cells, operator, service, by_operator[operator])
            mix = mix_operators(by_operator)
            status = evidence_status(mix, good, bad) if service == "basic" else None
            await repo.save_coverage(db, cells, "any", service, mix, status=status)


async def calibrate(district_id: str) -> dict[str, float] | None:
    """Correct the operator mix with field samples. Returns the scores, or None if the result may not be used.

    Nothing is replaced if there are too few samples or if the corrected map fails the AUC limit on unseen blocks.
    The 3G+ map gets the same relative correction, because browser samples do not say which service was missing.
    """
    async with platform.transaction() as db:
        cells = await repo.load_cells(db, district_id)
        rows = await repo.calibration_rows(db, cells)
        outcomes = {r.works for r in rows}
        if len(rows) < MIN_CALIBRATION_SAMPLES or len(outcomes) < 2:
            return None
        towers = await repo.load_towers(db, district_id)
        features, rsrp = cell_features(cells.terrain, [predict(cells.terrain, t.site) for t in towers])
        index = dict(zip(cells.cell_ids, cells.index.tolist(), strict=True))
        at = np.array([index[r.cell_id] for r in rows])
        x, y = to_metric([r.lon for r in rows], [r.lat for r in rows])
        measured = np.array([np.nan if r.rsrp_dbm is None else r.rsrp_dbm for r in rows], dtype=np.float64)
        samples = Samples(x, y, features[at], rsrp[at], np.array([r.works for r in rows], dtype=bool), measured)
        try:
            report = evaluate(samples)
        except ValueError:  # all samples in one place, or one part of the map has only one outcome
            return None
        scores = {"auc": report.auc, "auc_circles": report.auc_circles, "ece": report.ece, "n": float(len(rows))}
        if report.auc < MIN_AUC:
            return None
        before = await repo.load_coverage(db, district_id, cells, use_beliefs=False)
        p = SignalCalibrator().fit(samples).predict(features, rsrp)
        p = np.where(rsrp <= NO_SITE_RSRP, np.minimum(p, before.basic), p)  # do not invent signal without any tower
        data = np.clip(before.data * p / np.maximum(before.basic, 1e-6), 0, p)
        good, bad = await repo.sample_counts(db, cells)
        await repo.save_coverage(db, cells, "any", "basic", before.basic, p, evidence_status(p, good, bad))
        await repo.save_coverage(db, cells, "any", "data", before.data, data)
    return scores


async def update_reachability(district_id: str) -> list[UUID]:
    """Fill asset_context for all assets of a district and tell M1."""
    async with platform.transaction() as db:
        cells = await repo.load_cells(db, district_id)
        coverage = await repo.load_coverage(db, district_id, cells)
        grid = cells.terrain.grid
        assets = await repo.assets_inside(db, grid)
        results = asset_reachability(grid, coverage.data, coverage.basic, cells.population, assets)
        at = [int(grid.index(x, y)) for _, x, y in assets]
        await repo.save_reachability(db, district_id, results, [float(cells.deprivation[i]) for i in at])
    ids = [a for a, _, _ in assets]
    if ids:
        await platform.publisher()(EventName.REACHABILITY_UPDATED, {"asset_ids": [str(i) for i in ids]})
    return ids
