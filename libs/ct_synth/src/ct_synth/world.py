"""OWNER: M2. Deterministic synthetic district bundle (layout: docs/02_CONTRACTS.md section 7).
Same seed + config => byte-identical bundle (uuid5 ids, PCG64 streams, rounded floats, sorted JSON, no wall-clock)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .config import make_config
from .geography import Ids, build_flow, build_static
from .simulate import simulate

GENERATOR_VERSION = "1.0.0"


def _dump(obj: Any, pretty: bool = False) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, indent=1 if pretty else None,
                      separators=None if pretty else (",", ":")) + "\n"


def _fc(features: list[dict[str, Any]]) -> dict[str, Any]:
    return {"type": "FeatureCollection", "features": features}


def _pt(lon: float, lat: float, props: dict[str, Any]) -> dict[str, Any]:
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]}, "properties": props}


def build_world(seed: int, config: dict[str, Any] | None = None, scenario: str | None = None) -> dict[str, Any]:
    """In-memory world (used by the evaluation harness); generate() writes it to disk."""
    cfg = make_config(config, scenario)
    ids = Ids(seed)
    static = build_static(cfg, seed, ids)
    sim = simulate(cfg, seed, ids, static)
    flow = build_flow(cfg, seed, ids)
    return dict(seed=seed, cfg=cfg, scenario=scenario or "baseline", static=static, sim=sim, flow=flow)


def generate(seed: int, config: dict[str, Any] | None = None, out_dir: str | Path = "data/synthetic", *,
             scenario: str | None = None) -> Path:
    w = build_world(seed, config, scenario)
    st, sim, flow, cfg = w["static"], w["sim"], w["flow"], w["cfg"]
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    files: dict[str, str] = {}
    files["geography.json"] = _dump(dict(districts=[dict(id="demo", name="Demo District")], blocks=st["blocks"],
                                         panchayats=st["panchayats"]), True)
    files["habitations.geojson"] = _dump(_fc([_pt(h["lon"], h["lat"], dict(id=h["id"], pop=h["pop"], deprivation_idx=h["deprivation_idx"],
                                                                     panchayat_id=h["panchayat_id"], block_id=h["block_id"]))
                                              for h in st["habitations"]]))
    files["assets.geojson"] = _dump(_fc([_pt(a["lon"], a["lat"], dict(id=a["id"], asset_class=a["asset_class"], name=a["name"],
                                                                 install_date=a["install_date"], panchayat_id=a["panchayat_id"],
                                                                 block_id=a["block_id"], source_ref=a["source_ref"],
                                                                 source_type=a["source_type"], pop_served=a["hab_pop"]))
                                         for a in st["assets"]]))
    files["technicians.json"] = _dump([dict(id=t["id"], skills=t["skills"], home=t["home"], capacity=t["capacity"]) for t in st["technicians"]], True)
    files["raters.json"] = _dump([dict(id=r["id"], **{"class": r["cls"]}, phone_hash=r["phone_hash"], home_panchayat_id=r["panchayat_id"],
                                       cluster_key=r["cluster_key"], truth_kind=r["truth_kind"], truth_tpr=r["truth_tpr"],
                                       truth_fpr=r["truth_fpr"]) for r in st["raters"]])
    files["tickets.jsonl"] = "".join(_dump(t) for t in sim["tickets"])
    files["evidence.jsonl"] = "".join(_dump(e) for e in sim["evidence"])
    files["towers.geojson"] = _dump(_fc([_pt(t["lon"], t["lat"], dict(id=t["id"], operator=t["operator"], tech=t["tech"], source=t["source"],
                                                                 conf=t["conf"], truth_exists=t["truth_exists"])) for t in st["towers"]]))
    nid = {n["id"]: n for n in flow["flow_nodes"]}
    files["flow_nodes.geojson"] = _dump(_fc([_pt(n["lon"], n["lat"], dict(id=n["id"], kind=n["kind"], storage_m3=n["storage_m3"], cascade=n["cascade"]))
                                             for n in flow["flow_nodes"]]))
    files["flow_edges.geojson"] = _dump(_fc([{"type": "Feature", "geometry": {"type": "LineString", "coordinates": [
        [nid[e["src"]]["lon"], nid[e["src"]]["lat"]], [nid[e["dst"]]["lon"], nid[e["dst"]]["lat"]]]},
        "properties": dict(id=e["id"], src=e["src"], dst=e["dst"], capacity_q=e["capacity_q"], cascade=e["cascade"],
                           truth_blocked=e["truth_blocked"])} for e in flow["flow_edges"]]))
    files["truth.json"] = _dump(dict(
        asset_timelines=sim["timelines"], cycles=sim["cycles"], asset_reach={a["id"]: a["truth_reach"] for a in st["assets"]},
        colluding_technicians=[t["id"] for t in st["technicians"] if t["truth_colluding"]], phantom_towers=[t["id"] for t in st["towers"] if not t["truth_exists"]],
        signal_truth="not generated in v1 (optional signal_truth.tif is produced by M3 tooling)"), True)
    for name, text in files.items():
        # Keep the exact bytes used in manifest hashes on Windows too; text
        # mode's default newline translation would otherwise rewrite LF as CRLF.
        (out / name).write_text(text, encoding="utf-8", newline="")
    manifest = dict(seed=seed, generator_version=GENERATOR_VERSION, scenario=w["scenario"], config=cfg,
                    counts=dict(assets=len(st["assets"]), tickets=len(sim["tickets"]), evidence=len(sim["evidence"]),
                                raters=len(st["raters"]), habitations=len(st["habitations"])),
                    files={n: hashlib.sha256(t.encode("utf-8")).hexdigest() for n, t in sorted(files.items())})
    (out / "manifest.json").write_text(_dump(manifest, True), encoding="utf-8")
    return out
