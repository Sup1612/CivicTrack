"""OWNER: M2. Static entities: geography, habitations, assets, technicians, raters, towers, flow graph."""
from __future__ import annotations

import hashlib
import uuid
from typing import Any

import numpy as np

BBOX = (77.45, 13.30, 77.95, 13.65)          # lon_min, lat_min, lon_max, lat_max (synthetic district "demo")
SOURCES = ["borewell", "tank", "pipeline"]
OPERATORS = ["opA", "opB", "opC"]


class Ids:
    def __init__(self, seed: int):
        self.ns = uuid.uuid5(uuid.NAMESPACE_URL, f"civictrack-synth-v1-{seed}")

    def __call__(self, kind: str, i: int | str) -> str:
        return str(uuid.uuid5(self.ns, f"{kind}-{i}"))


def r6(x: float) -> float:
    return round(float(x), 6)


def build_static(cfg: dict[str, Any], seed: int, ids: Ids) -> dict[str, Any]:
    rng = np.random.default_rng([seed, 1])
    lon0, lat0, lon1, lat1 = BBOX
    nb = cfg["n_blocks"]; side = int(np.ceil(np.sqrt(nb)))
    blocks = []
    for b in range(nb):
        gx, gy = b % side, b // side
        blocks.append(dict(id=f"block-{b+1:02d}", district_id="demo",
                           bbox=[r6(lon0 + (lon1 - lon0) * gx / side), r6(lat0 + (lat1 - lat0) * gy / side),
                                 r6(lon0 + (lon1 - lon0) * (gx + 1) / side), r6(lat0 + (lat1 - lat0) * (gy + 1) / side)]))
    pans = []
    per = [cfg["n_panchayats"] // nb + (1 if i < cfg["n_panchayats"] % nb else 0) for i in range(nb)]
    k = 0
    for b, n in zip(blocks, per):
        for _ in range(n):
            k += 1
            pans.append(dict(id=f"panchayat-{k:03d}", block_id=b["id"],
                             centre=[r6(rng.uniform(b["bbox"][0] + .02, b["bbox"][2] - .02)),
                                     r6(rng.uniform(b["bbox"][1] + .02, b["bbox"][3] - .02))]))
    habs = []
    for i in range(cfg["n_habitations"]):
        p = pans[i % len(pans)]
        lon = p["centre"][0] + rng.normal(0, 0.012); lat = p["centre"][1] + rng.normal(0, 0.012)
        habs.append(dict(id=ids("hab", i), lon=r6(lon), lat=r6(lat), pop=int(rng.lognormal(5.5, 0.6)),
                         deprivation_idx=r6(rng.beta(2, 3)), panchayat_id=p["id"], block_id=p["block_id"]))
    pop = np.array([h["pop"] for h in habs], float)
    assets = []
    reach_blind = rng.random(cfg["n_assets"]) < 0.20
    for i in range(cfg["n_assets"]):
        h = habs[int(rng.choice(len(habs), p=pop / pop.sum()))]
        age = rng.uniform(0.3, 7.0)
        assets.append(dict(id=ids("asset", i), asset_class="water_atm", name=f"Water ATM {i+1:03d}",
                           lon=r6(h["lon"] + rng.normal(0, 0.0008)), lat=r6(h["lat"] + rng.normal(0, 0.0008)),
                           install_date=f"{2026 - int(age)}-{int(rng.integers(1, 13)):02d}-15T00:00:00Z",
                           age_years=r6(age), panchayat_id=h["panchayat_id"], block_id=h["block_id"],
                           source_type=str(rng.choice(SOURCES, p=[0.5, 0.3, 0.2])), source_ref=None,
                           hab_id=h["id"], hab_pop=h["pop"],
                           truth_reach=r6(rng.uniform(0.12, 0.3) if reach_blind[i] else rng.uniform(0.6, 1.0))))
    techs = []
    for i in range(cfg["n_technicians"]):
        h = habs[int(rng.integers(len(habs)))]
        techs.append(dict(id=ids("tech", i), skills=sorted(rng.choice(["pump", "power", "payment", "filter", "plumbing"],
                          size=int(rng.integers(2, 5)), replace=False).tolist()), home=dict(lon=h["lon"], lat=h["lat"]),
                          capacity=6, truth_colluding=bool(i < cfg["collusion_techs"])))
    raters = []
    by_pan: dict[str, list[int]] = {p["id"]: [] for p in pans}
    for i in range(cfg["n_raters"]):
        h = habs[int(rng.integers(len(habs)))]
        u = rng.random()
        if u < cfg["frac_always_works"]:
            kind, tpr, fpr = "always_works", 1.0, 1.0
        elif u < cfg["frac_always_works"] + cfg["frac_spammers"]:
            kind, tpr, fpr = "spammer", 0.5, 0.5
        else:
            kind, tpr, fpr = "honest", float(rng.beta(8, 2)), float(rng.beta(2, 8))
        cls = "water_mitra" if (kind == "honest" and rng.random() < cfg["frac_water_mitra"] / (1 - cfg["frac_always_works"] - cfg["frac_spammers"])) else "citizen"
        if cls == "water_mitra":
            tpr, fpr = float(rng.beta(18, 2)), float(rng.beta(2, 18))
        hh = int(rng.integers(0, max(2, cfg["n_raters"] // 3))) if rng.random() < cfg["frac_household_clusters"] else None
        dev = f"hh-{hh}" if hh is not None else f"dev-{i}"
        raters.append(dict(id=ids("rater", i), cls=cls, phone_hash=hashlib.sha256(f"phone-{seed}-{i}".encode()).hexdigest()[:16],
                           panchayat_id=h["panchayat_id"], cluster_key=hashlib.sha256(dev.encode()).hexdigest()[:12],
                           truth_kind=kind, truth_tpr=r6(tpr), truth_fpr=r6(fpr)))
        by_pan[h["panchayat_id"]].append(i)
    towers = []
    for i in range(cfg["n_towers"]):
        towers.append(dict(id=ids("tower", i), lon=r6(rng.uniform(lon0, lon1)), lat=r6(rng.uniform(lat0, lat1)),
                           operator=OPERATORS[i % 3], tech=str(rng.choice(["4g", "3g"], p=[0.7, 0.3])),
                           source=str(rng.choice(["opencellid", "dot", "survey"])), conf=r6(rng.uniform(0.5, 0.95)),
                           truth_exists=bool(i < cfg["n_towers"] - 2)))
    return dict(blocks=blocks, panchayats=pans, habitations=habs, assets=assets, technicians=techs, raters=raters,
                raters_by_panchayat=by_pan, towers=towers)


def build_flow(cfg: dict[str, Any], seed: int, ids: Ids) -> dict[str, list[dict[str, Any]]]:
    """Series cascades: tank -> culvert -> tank ... Series bottlenecks make benefits complementary (greedy is unsafe)."""
    rng = np.random.default_rng([seed, 3])
    lon0, lat0, lon1, lat1 = BBOX
    nodes, edges = [], []
    n = 0
    for c in range(cfg["n_cascades"]):
        x0 = lon0 + (lon1 - lon0) * (0.15 + 0.3 * c); y0 = lat1 - 0.05
        prev = None
        for t in range(cfg["cascade_tanks"]):
            tank = dict(id=ids("fnode", n), kind="tank", lon=r6(x0 + 0.004 * t), lat=r6(y0 - 0.03 * t),
                        storage_m3=r6(rng.uniform(20_000, 120_000)), cascade=c); nodes.append(tank); n += 1
            if prev is not None:
                cul = dict(id=ids("fnode", n), kind="culvert", lon=r6((prev["lon"] + tank["lon"]) / 2),
                           lat=r6((prev["lat"] + tank["lat"]) / 2), storage_m3=0.0, cascade=c); nodes.append(cul); n += 1
                for a, b in ((prev, cul), (cul, tank)):
                    edges.append(dict(id=ids("fedge", len(edges)), src=a["id"], dst=b["id"], capacity_q=r6(rng.uniform(2, 12)),
                                      cascade=c, truth_blocked=bool(rng.random() < 0.28)))
            prev = tank
    return dict(flow_nodes=nodes, flow_edges=edges)
