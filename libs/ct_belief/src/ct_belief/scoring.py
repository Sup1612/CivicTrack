"""OWNER: M2. Technician scoring (difficulty-adjusted, shrunk, verified outcomes only) and delay-cause mix.

Input rows (one per technician-ticket with a VERIFIED outcome; UNVERIFIED_CLOSED rows must NOT be passed):
  technician_id, block_id, first_time_fix (1 = verified and never reopened, else 0), reopened (0/1),
  sla_met (0/1, judged on the EFFECTIVE deadline = deadline + coded external-delay hours),
  fault_code, parts_wait_h, distance_m, severity

    expected_i = logistic(fault_code, parts_wait_h, distance_m, severity)           # difficulty model (ridge)
    oe         = (O + S*e_b) / (E + S*e_b)                  # shrinks the O/E ratio toward 1, S = 10 pseudo tickets
    core       = clip(block_mean_rate * oe, 0, 1)
    sla_adj    = 0.8 + 0.2 * shrunk_sla_rate ;  reopen_adj = 0.25 * shrunk_reopen_rate
    score      = core * sla_adj * (1 - reopen_adj)
Delays coded PARTS/BUDGET/ACCESS/POWER are never blamed on the technician (they only enter via parts_wait_h as difficulty).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

S_PSEUDO = 10.0
_NUM = ["parts_wait_h", "distance_m", "severity"]


def _design(df: pd.DataFrame, fault_levels: list[str]) -> np.ndarray:
    cols = [(df["fault_code"] == f).astype(float).to_numpy() for f in fault_levels[1:]]
    cols += [(df["parts_wait_h"] / 24.0).to_numpy(), (df["distance_m"] / 5000.0).to_numpy(), ((df["severity"] - 3) / 2.0).to_numpy()]
    return np.column_stack([np.ones(len(df))] + cols)


@dataclass
class DifficultyModel:
    fault_levels: list[str]
    coef: np.ndarray

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        fl = df["fault_code"].where(df["fault_code"].isin(self.fault_levels), self.fault_levels[0])
        x = _design(df.assign(fault_code=fl), self.fault_levels)
        return np.asarray(1.0 / (1.0 + np.exp(-np.clip(x @ self.coef, -30, 30))))


def fit_difficulty(df: pd.DataFrame, l2: float = 5.0, iters: int = 50) -> DifficultyModel:
    levels = sorted(df["fault_code"].unique())
    x = _design(df, levels); y = df["first_time_fix"].to_numpy(dtype=float)
    w = np.zeros(x.shape[1]); reg = np.eye(x.shape[1]) * l2; reg[0, 0] = 0.0
    for _ in range(iters):  # IRLS (ridge logistic)
        p = 1.0 / (1.0 + np.exp(-np.clip(x @ w, -30, 30)))
        g = x.T @ (y - p) - reg @ w
        h = (x * (p * (1 - p))[:, None]).T @ x + reg + 1e-6 * np.eye(x.shape[1])
        step = np.linalg.solve(h, g)
        w += step
        if np.abs(step).max() < 1e-8:
            break
    return DifficultyModel(levels, w)


def technician_scores(df: pd.DataFrame, shrink: float = S_PSEUDO) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame(columns=["technician_id", "block_id", "n", "observed_rate", "expected_rate", "score"])
    model = fit_difficulty(df)
    d = df.assign(expected=model.predict(df))
    blk = d.groupby("block_id").agg(b_rate=("first_time_fix", "mean"), b_exp=("expected", "mean"),
                                    b_sla=("sla_met", "mean"), b_reo=("reopened", "mean"))
    out = []
    for (tid, b), g in d.groupby(["technician_id", "block_id"]):
        n = len(g); bl = blk.loc[b]
        O, E = float(g["first_time_fix"].sum()), float(g["expected"].sum())
        oe = (O + shrink * bl.b_exp) / (E + shrink * bl.b_exp)
        core = float(np.clip(bl.b_rate * oe, 0.0, 1.0))
        sla = (g["sla_met"].sum() + shrink * bl.b_sla) / (n + shrink)
        reo = (g["reopened"].sum() + shrink * bl.b_reo) / (n + shrink)
        out.append(dict(technician_id=tid, block_id=b, n=n, observed_rate=O / n, expected_rate=E / n,
                        shrunk_core=core, sla_adj=0.8 + 0.2 * sla, reopen_adj=0.25 * reo,
                        score=core * (0.8 + 0.2 * sla) * (1 - 0.25 * reo)))
    return pd.DataFrame(out)


def delay_cause_mix(delay_hours: dict[str, float]) -> dict[str, float]:
    """Share of delay-hours by cause (parts | budget | access | power | technician). Empty => all zeros."""
    causes = ["parts", "budget", "access", "power", "technician"]
    tot = sum(max(delay_hours.get(c, 0.0), 0.0) for c in causes)
    return {c: (max(delay_hours.get(c, 0.0), 0.0) / tot if tot > 0 else 0.0) for c in causes}
