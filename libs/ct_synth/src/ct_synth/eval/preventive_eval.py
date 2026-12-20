"""OWNER: M2. Preventive visits: failure-model ranking vs random vs oldest-asset-first (avoided downtime-days per visit).
Train on days 0-120 (truth timelines are the observed failure log), play weekly rounds on days 120-180 with K visits per round.
A visit avoids the asset's next failure if it would occur within 14 days (counted once per failure)."""
from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd
from ct_belief.reliability import FEATURES, build_spells, fit_failure_model
from lifelines.utils import concordance_index

from .common import world

HORIZON_VISIT_DAYS = 14.0


def evaluate_world(seed: int, k_visits: int = 10, train_days: int = 120, total_days: int = 180) -> dict[str, Any]:
    w = world(seed); start = pd.Timestamp(w["cfg"]["start"].replace("Z", ""))
    a_rows, f_rows = [], []
    for a in w["static"]["assets"]:
        a_rows.append(dict(asset_id=a["id"], install_date=start - pd.Timedelta(days=365.25 * a["age_years"]), source_type=a["source_type"],
                           pop_served=a["hab_pop"], observation_start=start))
        for f in w["sim"]["timelines"][a["id"]]:
            if f["fail_h"] < train_days * 24:
                rest = f["restored_h"] if (f["restored_h"] is not None and f["restored_h"] < train_days * 24) else train_days * 24
                f_rows.append(dict(asset_id=a["id"], opened_at=start + pd.Timedelta(hours=f["fail_h"]), restored_at=start + pd.Timedelta(hours=rest)))
    assets = pd.DataFrame(a_rows); fails = pd.DataFrame(f_rows, columns=["asset_id", "opened_at", "restored_at"])
    obs_end = start + pd.Timedelta(days=train_days)
    spells = build_spells(assets, fails, obs_end.to_pydatetime())
    model = fit_failure_model(spells, seed=seed)
    # ORACLE ceiling (evaluation-only): rank spells by the generator's true Weibull scale; the hazard process itself limits discrimination
    sf = {"borewell": 0.8, "tank": 1.2, "pipeline": 1.0}
    true_scale = {a["id"]: w["cfg"]["failure_scale_days"] * sf[a["source_type"]] * math.exp(-0.08 * a["age_years"]) for a in w["static"]["assets"]}
    oracle = float(concordance_index(spells["duration"], spells["asset_id"].map(true_scale), spells["event"]))
    downs = [(f["restored_h"] - f["fail_h"]) / 24.0 for tl in w["sim"]["timelines"].values() for f in tl
             if f["fail_h"] < train_days * 24 and f["restored_h"] is not None]
    mean_down = float(np.mean(downs)) if downs else 1.0
    tl = w["sim"]["timelines"]; amap = {a["id"]: a for a in w["static"]["assets"]}
    res: dict[str, dict[str, float]] = {p: dict(avoided_days=0.0, avoided_pop_days=0.0, visits=0, avoided_failures=0) for p in ("random", "oldest_first", "risk_model")}
    avoided: dict[str, set[tuple[str, float]]] = {p: set() for p in res}
    rng = np.random.default_rng(seed)
    for day in range(train_days, total_days - 7, 7):
        h = day * 24.0
        cand = []
        for aid, fl in tl.items():
            broken_now = any(f["fail_h"] <= h and (f["restored_h"] is None or f["restored_h"] > h) for f in fl)
            if broken_now:
                continue
            past = [f for f in fl if f["fail_h"] <= h]
            last_rest = max([f["restored_h"] for f in past if f["restored_h"] is not None], default=0.0)
            a = amap[aid]
            cand.append(dict(asset_id=aid, elapsed=(h - last_rest) / 24.0, n_prev=len(past), age_years=a["age_years"] + day / 365.25,
                             src_borewell=float(a["source_type"] == "borewell"), src_tank=float(a["source_type"] == "tank"),
                             log_pop=float(np.log1p(a["hab_pop"])), monsoon=float((start + pd.Timedelta(days=day)).month in (6, 7, 8, 9)), pop=a["hab_pop"]))
        if not cand:
            continue
        df = pd.DataFrame(cand)
        risk = model.risk(df[FEATURES], df["elapsed"].to_numpy(), 30.0)
        picks = {"random": list(rng.choice(len(df), size=min(k_visits, len(df)), replace=False)),
                 "oldest_first": list(np.argsort(-df["age_years"].to_numpy())[:k_visits]),
                 "risk_model": list(np.argsort(-(risk * mean_down * df["pop"].to_numpy()))[:k_visits])}
        for pol, idxs in picks.items():
            for ix in idxs:
                aid = df.loc[ix, "asset_id"]; res[pol]["visits"] += 1
                nxt = [f for f in tl[aid] if f["fail_h"] > h]
                if nxt and nxt[0]["fail_h"] <= h + HORIZON_VISIT_DAYS * 24 and (aid, nxt[0]["fail_h"]) not in avoided[pol]:
                    f = nxt[0]; end = f["restored_h"] if f["restored_h"] is not None else total_days * 24.0
                    d = (end - f["fail_h"]) / 24.0
                    avoided[pol].add((aid, f["fail_h"]))
                    res[pol]["avoided_days"] += d; res[pol]["avoided_pop_days"] += d * amap[aid]["hab_pop"] / 1000.0; res[pol]["avoided_failures"] += 1
    return dict(seed=seed, model=model.kind, concordance=model.concordance, oracle_concordance=oracle, policies=res)


def evaluate_all(seeds: list[int]) -> dict[str, Any]:
    per = [evaluate_world(s) for s in seeds]
    pol: dict[str, Any] = {}
    for p in ("random", "oldest_first", "risk_model"):
        v = sum(x["policies"][p]["visits"] for x in per)
        pol[p] = dict(visits=v, avoided_downtime_days_per_visit=sum(x["policies"][p]["avoided_days"] for x in per) / v,
                      avoided_pop_weighted_per_visit=sum(x["policies"][p]["avoided_pop_days"] for x in per) / v,
                      avoided_failures_per_visit=sum(x["policies"][p]["avoided_failures"] for x in per) / v)
    return dict(seeds=seeds, held_out_concordance=[x["concordance"] for x in per], oracle_concordance=[x["oracle_concordance"] for x in per], models=[x["model"] for x in per], policies=pol)
