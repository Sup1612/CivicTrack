"""OWNER: M3. Correct the physical signal model with field samples, and measure honestly how good it is.

Steps: (1) if there are enough real RSRP readings, LightGBM learns the error in dB; (2) a small LightGBM classifier
learns from yes/no labels, starting from the physical prediction; (3) a logistic curve makes the result a true
probability. Scores come from spatially blocked cross-validation: neighbouring samples look alike, so a random
split would let the model peek at the answers. Blocks are 2 km squares; blocks next to each other can touch.

CLI: python -m ct_reach.calibration evaluate --seed 42   (needs M2's data/synthetic/seed-42/ bundle)
"""

import argparse
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import lightgbm as lgb
import numpy as np
import rasterio  # type: ignore[import-untyped]
from numpy.typing import NDArray
from scipy.special import logit  # type: ignore[import-untyped]
from sklearn.linear_model import LogisticRegression  # type: ignore[import-untyped]
from sklearn.metrics import roc_auc_score  # type: ignore[import-untyped]
from sklearn.model_selection import GroupKFold  # type: ignore[import-untyped]

from ct_reach.config import load
from ct_reach.grid import Grid, to_lonlat, to_metric
from ct_reach.propagation import signal_probability
from ct_reach.signal_model import SiteSignal, Terrain, assumed_site, predict

Floats = NDArray[np.float64]
BLOCK_M = 2000.0
MIN_NATIVE_SAMPLES = 30
CIRCLE_RADIUS_M = 3000.0  # fixed-radius baseline, OpenCelliD style
_TREES: dict[str, Any] = dict(
    n_estimators=80, learning_rate=0.05, num_leaves=7, min_child_samples=20, reg_lambda=5.0,
    random_state=0, n_jobs=2, deterministic=True, force_row_wise=True, verbose=-1,
)  # fmt: skip


@dataclass(frozen=True)
class Samples:
    """One row per field sample."""

    x_m: Floats
    y_m: Floats
    features: Floats
    """See FEATURES. Values describe the strongest predicted site."""
    rsrp_model: Floats
    works: NDArray[np.bool_]
    rsrp_measured: Floats
    """NaN for browser samples."""

    def take(self, rows: NDArray[Any]) -> "Samples":
        return Samples(
            self.x_m[rows], self.y_m[rows], self.features[rows], self.rsrp_model[rows], self.works[rows],
            self.rsrp_measured[rows],
        )  # fmt: skip


FEATURES = ("distance_m", "height_above_receiver_m", "line_of_sight", "land_cover", "frequency_mhz", "rsrp_model")
NO_SITE_RSRP = -150.0


def cell_features(terrain: Terrain, signals: list[SiteSignal]) -> tuple[Floats, Floats]:
    """(features, strongest predicted RSRP) for every cell. Cells no site reaches get NO_SITE_RSRP."""
    n = terrain.grid.n_cells
    best = np.full(n, NO_SITE_RSRP)
    table = np.full((n, len(FEATURES)), np.nan)
    for s in signals:
        stronger = s.rsrp_dbm > best[s.cells]
        cells = s.cells[stronger]
        best[cells] = s.rsrp_dbm[stronger]
        table[cells, 0] = s.distance_m[stronger]
        table[cells, 1] = s.height_above_receiver_m[stronger]
        table[cells, 2] = s.line_of_sight[stronger]
        table[cells, 4] = s.site.frequency_mhz
    table[:, 3] = terrain.land_cover.ravel()
    table[:, 5] = best
    return table, best


def block_ids(x_m: Floats, y_m: Floats, block_m: float = BLOCK_M) -> NDArray[np.int64]:
    """Number of the square block each sample lies in."""
    squares = np.column_stack([np.floor(x_m / block_m), np.floor(y_m / block_m)])
    return np.asarray(np.unique(squares, axis=0, return_inverse=True)[1].ravel(), dtype=np.int64)


def blocked_folds(
    x_m: Floats, y_m: Floats, n_folds: int = 5
) -> list[tuple[NDArray[np.int64], NDArray[np.int64]]]:
    """(train rows, test rows) per fold. All samples of one block are always on the same side."""
    blocks = block_ids(x_m, y_m)
    n_folds = min(n_folds, len(np.unique(blocks)))
    if n_folds < 2:
        raise ValueError("samples must cover at least two 2 km blocks")
    return list(GroupKFold(n_folds).split(x_m, groups=blocks))


@dataclass
class SignalCalibrator:
    threshold_dbm: float = field(default_factory=lambda: float(load("propagation")["signal_threshold_dbm"]))
    sigma_db: float = field(default_factory=lambda: float(load("propagation")["shadow_sigma_db"]))
    _residual: Any = None
    _classifier: Any = None
    _curve: Any = None

    def fit(self, samples: Samples) -> "SignalCalibrator":
        if samples.works.all() or not samples.works.any():
            raise ValueError("calibration needs samples with and without signal")
        native = np.isfinite(samples.rsrp_measured)
        if native.sum() >= MIN_NATIVE_SAMPLES:
            error = samples.rsrp_measured[native] - samples.rsrp_model[native]
            self._residual = lgb.LGBMRegressor(**_TREES).fit(samples.features[native], error)
        # The probability curve must be learnt from predictions on unseen blocks, or it would be overconfident.
        unseen = np.empty(len(samples.works))
        for train, test in blocked_folds(samples.x_m, samples.y_m):
            part = samples.take(train)
            model = self._boost(part) if 0 < part.works.sum() < len(train) else None
            rest = samples.take(test)
            unseen[test] = self._score(rest.features, rest.rsrp_model, model)
        self._classifier = self._boost(samples)
        self._curve = LogisticRegression(C=10.0).fit(unseen[:, None], samples.works)
        return self

    def predict(self, features: Floats, rsrp_model: Floats) -> Floats:
        """p_calibrated."""
        score = self._score(features, rsrp_model, self._classifier)
        return np.asarray(self._curve.predict_proba(score[:, None])[:, 1], dtype=np.float64)

    def _start(self, features: Floats, rsrp_model: Floats) -> Floats:
        """Log-odds of the physical prediction, after the dB correction if there is one."""
        rsrp = rsrp_model if self._residual is None else rsrp_model + self._residual.predict(features)
        p = signal_probability(rsrp, self.threshold_dbm, self.sigma_db)
        return np.asarray(logit(np.clip(p, 0.01, 0.99)), dtype=np.float64)

    def _boost(self, samples: Samples) -> Any:
        start = self._start(samples.features, samples.rsrp_model)
        return lgb.LGBMClassifier(**_TREES).fit(samples.features, samples.works, init_score=start)

    def _score(self, features: Floats, rsrp_model: Floats, classifier: Any) -> Floats:
        start = self._start(features, rsrp_model)
        if classifier is None:
            return start
        return np.asarray(start + classifier.predict(features, raw_score=True), dtype=np.float64)


@dataclass(frozen=True)
class CalibrationReport:
    n_samples: int
    auc: float
    auc_circles: float
    auc_physical_model: float
    rmse_db: float | None
    """Error of the physical model in dB. None without real RSRP readings."""
    ece: float
    reliability: list[tuple[float, float, int]]
    """(average prediction, share that really had signal, samples) per probability bin."""


def evaluate(samples: Samples, n_folds: int = 5) -> CalibrationReport:
    """Score on held-out 2 km blocks only."""
    predicted = np.empty(len(samples.works))
    for train, test in blocked_folds(samples.x_m, samples.y_m, n_folds):
        rest = samples.take(test)
        predicted[test] = SignalCalibrator().fit(samples.take(train)).predict(rest.features, rest.rsrp_model)
    ece, bins = reliability(predicted, samples.works)
    circles = np.nan_to_num(samples.features[:, 0], nan=np.inf) <= CIRCLE_RADIUS_M
    native = np.isfinite(samples.rsrp_measured)
    error = (samples.rsrp_measured - samples.rsrp_model)[native]
    return CalibrationReport(
        n_samples=len(samples.works),
        auc=float(roc_auc_score(samples.works, predicted)),
        auc_circles=float(roc_auc_score(samples.works, circles)),
        auc_physical_model=float(roc_auc_score(samples.works, samples.rsrp_model)),
        rmse_db=float(np.sqrt((error**2).mean())) if native.any() else None,
        ece=ece,
        reliability=bins,
    )


def reliability(
    predicted: Floats, works: NDArray[np.bool_], n_bins: int = 10
) -> tuple[float, list[tuple[float, float, int]]]:
    """Expected calibration error and its bins: when we say 70%, is it right 70% of the time?"""
    which = np.minimum((predicted * n_bins).astype(int), n_bins - 1)
    bins = [
        (float(predicted[which == b].mean()), float(works[which == b].mean()), int((which == b).sum()))
        for b in range(n_bins)
        if (which == b).any()
    ]
    return float(sum(n * abs(p - w) for p, w, n in bins) / len(predicted)), bins


def samples_from_bundle(
    bundle: Path, n_samples: int, seed: int, elevation: Path | None, land_cover: Path | None
) -> Samples:
    """Draw virtual field samples from a synthetic bundle. Evaluation only: reads the true coverage raster.

    The bundle has no elevation or land cover, so flat grassland is assumed unless files are given.
    """
    towers = json.loads((bundle / "towers.geojson").read_text(encoding="utf-8"))["features"]
    lon, lat = np.array([t["geometry"]["coordinates"][:2] for t in towers], dtype=np.float64).T
    tx, ty = to_metric(lon, lat)
    grid = Grid.covering(tx, ty, margin_m=5000)
    shape = (grid.n_rows, grid.n_cols)
    terrain = Terrain(
        grid,
        np.zeros(shape) if elevation is None else grid.read_raster(elevation, "bilinear"),
        np.full(shape, 30) if land_cover is None else grid.read_raster(land_cover, "mode"),
    )
    signals = [predict(terrain, assumed_site(str(i), x, y)) for i, (x, y) in enumerate(zip(tx, ty, strict=True))]
    features, rsrp = cell_features(terrain, signals)

    x, y = grid.centres()
    cells = np.random.default_rng(seed).choice(grid.n_cells, min(n_samples, grid.n_cells), replace=False)
    lon, lat = to_lonlat(x[cells], y[cells])
    with rasterio.open(bundle / "signal_truth.tif") as raster:
        values = np.array([v[0] for v in raster.sample(zip(lon, lat, strict=True), masked=True)], dtype=object)
    known = np.array([v is not np.ma.masked for v in values])
    cells, level = cells[known], values[known].astype(np.float64)
    works = np.random.default_rng(seed + 1).random(len(level)) < level
    return Samples(x[cells], y[cells], features[cells], rsrp[cells], works, np.full(len(cells), np.nan))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m ct_reach.calibration")
    command = parser.add_subparsers(dest="command", required=True).add_parser("evaluate")
    command.add_argument("--seed", type=int, default=42)
    command.add_argument("--data", type=Path, default=Path("data/synthetic"))
    command.add_argument("--samples", type=int, default=2000)
    command.add_argument("--elevation", type=Path)
    command.add_argument("--land-cover", type=Path)
    args = parser.parse_args(argv)
    bundle = args.data / f"seed-{args.seed}"
    for name in ("towers.geojson", "signal_truth.tif"):
        if not (bundle / name).exists():
            raise SystemExit(f"{bundle / name} not found. M2's synthetic bundle is needed for this check.")
    report = evaluate(samples_from_bundle(bundle, args.samples, args.seed, args.elevation, args.land_cover))
    passed = report.auc >= max(0.75, report.auc_circles + 0.10)
    print(json.dumps({**report.__dict__, "meets_go_no_go_b": passed}, indent=2))


if __name__ == "__main__":
    main()
