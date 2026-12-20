"""OWNER: M2. Asset statistics (MTBF/MTTR/recurring flag) and the failure model (Weibull AFT vs Cox PH via lifelines)."""
from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd
from lifelines import CoxPHFitter, WeibullAFTFitter
from lifelines.utils import concordance_index

SEASON_MONSOON_MONTHS = {6, 7, 8, 9}
FEATURES = ["age_years", "n_prev", "src_borewell", "src_tank", "log_pop", "monsoon"]


def recurring_failure(fault_codes_90d: Sequence[str], threshold: int = 3) -> bool:
    """>= threshold failures with the SAME fault code inside the 90-day window the caller passes in."""
    return bool(fault_codes_90d) and max(Counter(fault_codes_90d).values()) >= threshold


@dataclass(frozen=True)
class AssetStats:
    n_failures: int
    mtbf_days: float | None
    mttr_h: float | None
    downtime_h: float
    recurring_failure: bool


def asset_stats(failures: Sequence[tuple[datetime, datetime | None, str]], install_date: datetime | None,
                now: datetime) -> AssetStats:
    """failures: (opened_at, restored_at|None, fault_code). MTBF = operating days per failure."""
    fs = sorted(failures, key=lambda f: f[0])
    n = len(fs)
    down = 0.0; repairs: list[float] = []
    for o, r, _ in fs:
        end = r or now
        h = max((end - o).total_seconds() / 3600.0, 0.0)
        down += h
        if r is not None:
            repairs.append(h)
    span_days = ((now - install_date).total_seconds() / 86400.0) if install_date else None
    mtbf = ((span_days - down / 24.0) / n) if (n and span_days is not None and span_days > down / 24.0) else None
    since = now - timedelta(days=90)
    recent = [c for o, _, c in fs if o >= since]
    return AssetStats(n_failures=n, mtbf_days=mtbf, mttr_h=(float(np.mean(repairs)) if repairs else None),
                      downtime_h=down, recurring_failure=recurring_failure(recent))


def build_spells(assets: pd.DataFrame, failures: pd.DataFrame, observation_end: datetime) -> pd.DataFrame:
    """One row per at-risk spell: from install/last restoration to next failure (event=1) or observation end (event=0).
    assets: asset_id, install_date, source_type, pop_served[, observation_start: first spell starts there if later than install].
    failures: asset_id, opened_at, restored_at."""
    rows = []
    f_by = {a: g.sort_values("opened_at") for a, g in failures.groupby("asset_id")}
    for a in assets.itertuples(index=False):
        start = pd.Timestamp(a.install_date)
        obs0 = getattr(a, "observation_start", None)
        if obs0 is not None and pd.notna(obs0):
            start = max(start, pd.Timestamp(obs0))
        fl = f_by.get(a.asset_id)
        n_prev = 0
        events = [] if fl is None else list(fl.itertuples(index=False))
        for e in events:
            dur = (pd.Timestamp(e.opened_at) - start).total_seconds() / 86400.0
            if dur > 0:
                rows.append(_spell(a, start, dur, 1, n_prev))
            n_prev += 1
            start = pd.Timestamp(e.restored_at) if pd.notna(e.restored_at) else pd.Timestamp(observation_end)
        dur = (pd.Timestamp(observation_end) - start).total_seconds() / 86400.0
        if dur > 0:
            rows.append(_spell(a, start, dur, 0, n_prev))
    return pd.DataFrame(rows)


def _spell(a: Any, start: pd.Timestamp, dur: float, event: int, n_prev: int) -> dict[str, Any]:
    age = max((start - pd.Timestamp(a.install_date)).total_seconds() / (86400.0 * 365.25), 0.0)
    return dict(asset_id=a.asset_id, start=start, duration=max(dur, 0.01), event=event, age_years=age, n_prev=n_prev,
                src_borewell=float(a.source_type == "borewell"), src_tank=float(a.source_type == "tank"),
                log_pop=float(np.log1p(a.pop_served)), monsoon=float(start.month in SEASON_MONSOON_MONTHS))


@dataclass
class FailureModel:
    kind: str                  # "weibull_aft" | "cox"
    fitter: object
    concordance: float         # held-out
    scores: dict[str, float]
    features: list[str] | None = None   # zero-variance features are dropped (e.g. 'monsoon' in a monsoon-only window)

    def risk(self, covariates: pd.DataFrame, elapsed_days: np.ndarray, horizon_days: float = 30.0) -> np.ndarray:
        """P(fail within horizon | survived `elapsed_days` since last restoration)."""
        t0 = np.asarray(elapsed_days, dtype=float); t1 = t0 + horizon_days
        if self.kind == "weibull_aft":
            p = self.fitter.params_  # type: ignore[attr-defined]
            feats = self.features or FEATURES
            x = covariates[feats]
            lam_coef = p.loc["lambda_"]
            lam = np.exp(x.to_numpy() @ lam_coef[feats].to_numpy() + lam_coef["Intercept"])
            rho = float(np.exp(p.loc[("rho_", "Intercept")]))
            haz = (t1 / lam) ** rho - (t0 / lam) ** rho
            return np.asarray(1.0 - np.exp(-haz))
        base = self.fitter.baseline_survival_  # type: ignore[attr-defined]
        times = base.index.to_numpy(); s0 = base.iloc[:, 0].to_numpy()

        def s_at(t: np.ndarray) -> np.ndarray:
            idx = np.searchsorted(times, t, side="right") - 1
            return np.where(idx < 0, 1.0, s0[np.clip(idx, 0, len(s0) - 1)])
        ph = np.asarray(self.fitter.predict_partial_hazard(covariates[self.features or FEATURES]))  # type: ignore[attr-defined]
        s_t0 = np.clip(s_at(t0) ** ph, 1e-12, 1.0); s_t1 = s_at(t1) ** ph
        return np.asarray(np.clip(1.0 - s_t1 / s_t0, 0.0, 1.0))


def fit_failure_model(spells: pd.DataFrame, seed: int = 0) -> FailureModel:
    """Fit Weibull AFT and Cox PH; choose by concordance on a deterministic 80/20 split BY ASSET."""
    assets = np.array(sorted(spells["asset_id"].unique(), key=str))
    rng = np.random.default_rng(seed)
    test_assets = set(rng.choice(assets, size=max(1, len(assets) // 5), replace=False))
    is_test = spells["asset_id"].isin(test_assets)
    tr, te = spells[~is_test], spells[is_test]
    feats = [f for f in FEATURES if spells[f].std() > 1e-9]
    cols = feats + ["duration", "event"]
    scores: dict[str, float] = {}
    aft = WeibullAFTFitter(penalizer=0.05).fit(tr[cols], "duration", "event")
    scores["weibull_aft"] = float(concordance_index(te["duration"], aft.predict_median(te[feats]), te["event"]))
    try:
        cox = CoxPHFitter(penalizer=0.05).fit(tr[cols], "duration", "event")
        scores["cox"] = float(concordance_index(te["duration"], -cox.predict_partial_hazard(te[feats]), te["event"]))
    except Exception:          # lifelines ConvergenceError etc.: Weibull remains a valid choice
        scores["cox"] = float("-inf")
    best = max(scores, key=lambda k: scores[k])
    final = (WeibullAFTFitter(penalizer=0.05) if best == "weibull_aft" else CoxPHFitter(penalizer=0.05)).fit(spells[cols], "duration", "event")
    return FailureModel(kind=best, fitter=final, concordance=scores[best], scores=scores, features=feats)
