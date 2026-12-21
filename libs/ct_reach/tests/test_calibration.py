"""Calibration on a made-up district (method checks for M3-V13, V14, V15).

The official M3-V13 run needs M2's seed-42 bundle. These tests show the method works, not the final score."""

import json

import numpy as np
import pytest
import rasterio
from civictrack_contracts.enums import Vote
from civictrack_contracts.models import SignalSampleIn
from ct_reach.calibration import SignalCalibrator, block_ids, blocked_folds, evaluate, main, reliability
from ct_reach.grid import to_lonlat
from ct_reach.signal_label import measured_rsrp, signal_labels
from rasterio.transform import from_bounds
from reach_world import make_samples

pytestmark = pytest.mark.m3


@pytest.fixture(scope="module")
def samples():
    return make_samples()


def test_spatial_cv_never_shares_a_block(samples):
    blocks = block_ids(samples.x_m, samples.y_m)
    seen = np.zeros(len(blocks), dtype=int)
    for train, test in blocked_folds(samples.x_m, samples.y_m):
        assert not set(blocks[train]) & set(blocks[test])
        seen[test] += 1
    assert (seen == 1).all()
    for b in np.unique(blocks):
        assert np.ptp(samples.x_m[blocks == b]) < 2000 and np.ptp(samples.y_m[blocks == b]) < 2000
    with pytest.raises(ValueError, match="two"):
        blocked_folds(np.zeros(5), np.zeros(5))


def test_calibration_beats_the_baselines(samples):
    report = evaluate(samples)
    print(f"\nAUC {report.auc:.3f}, circles {report.auc_circles:.3f}, physics {report.auc_physical_model:.3f}, "
          f"ECE {report.ece:.3f}")  # fmt: skip
    assert report.auc >= max(0.75, report.auc_circles + 0.10)
    assert report.auc >= report.auc_physical_model
    assert report.ece <= 0.08
    assert report.rmse_db is None  # browser samples carry no RSRP, so no dB error may be claimed


def test_native_readings_teach_the_db_correction():
    data = make_samples(seed=3, native=1500)
    train, test = blocked_folds(data.x_m, data.y_m)[0]
    model = SignalCalibrator().fit(data.take(train))
    rest = data.take(test)
    native = np.isfinite(rest.rsrp_measured)
    before = rest.rsrp_measured[native] - rest.rsrp_model[native]
    after = before - model._residual.predict(rest.features[native])
    assert np.sqrt((after**2).mean()) < np.sqrt((before**2).mean())
    assert evaluate(data).rmse_db == pytest.approx(
        np.sqrt(np.nanmean((data.rsrp_measured - data.rsrp_model) ** 2))
    )


def test_calibration_repeats_exactly(samples):
    a, b = (SignalCalibrator().fit(samples).predict(samples.features, samples.rsrp_model) for _ in range(2))
    assert np.array_equal(a, b) and ((a >= 0) & (a <= 1)).all()


def test_calibration_needs_both_outcomes(samples):
    with pytest.raises(ValueError, match="with and without"):
        SignalCalibrator().fit(samples.take(np.flatnonzero(samples.works)))


def test_reliability_error():
    ece, bins = reliability(np.array([0.1, 0.1, 0.9, 1.0]), np.array([False, False, True, False]))
    assert bins[0] == (pytest.approx(0.1), 0.0, 2)
    assert ece == pytest.approx(0.5 * 0.1 + 0.5 * 0.45)


def test_labels_use_the_rule_that_is_passed_in():
    fields = dict(client_event_id="sample-1", geom={"lon": 77, "lat": 13}, t="2026-12-19T00:00:00Z")
    consent = "c0c0c0c0-0000-4000-8000-000000000001"
    good = SignalSampleIn(**fields, consent_id=consent, bars_reported=3)
    native = SignalSampleIn(**fields, consent_id=consent, rsrp_dbm=-120)

    def rule(s):
        return Vote.WORKS if (s.bars_reported or 0) >= 2 else Vote.BROKEN

    assert signal_labels([good, native], rule).tolist() == [True, False]
    assert np.array_equal(measured_rsrp([good, native]), [np.nan, -120], equal_nan=True)


def test_evaluate_command(tmp_path, capsys):
    """A tiny bundle in the agreed layout: one tower, and signal only around it."""
    with pytest.raises(SystemExit, match="bundle"):
        main(["evaluate", "--data", str(tmp_path)])
    bundle = tmp_path / "seed-42"
    bundle.mkdir()
    lon, lat = (float(v) for v in to_lonlat(706_000, 1_466_000))
    tower = {"type": "Feature", "properties": {}, "geometry": {"type": "Point", "coordinates": [lon, lat]}}
    (bundle / "towers.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [tower]}))
    row, col = np.mgrid[0:100, 0:100]
    level = np.clip(1.3 - np.hypot(row - 49.5, col - 49.5) / 30, 0.02, 0.98).astype("float32")
    place = from_bounds(lon - 0.05, lat - 0.05, lon + 0.05, lat + 0.05, 100, 100)
    profile = dict(driver="GTiff", width=100, height=100, count=1, dtype="float32", crs="EPSG:4326")
    with rasterio.open(bundle / "signal_truth.tif", "w", transform=place, **profile) as f:
        f.write(level, 1)
    main(["evaluate", "--data", str(tmp_path), "--samples", "1500"])
    report = json.loads(capsys.readouterr().out)
    assert report["n_samples"] > 1000 and report["auc"] > 0.75
