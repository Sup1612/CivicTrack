"""OWNER: M1 (loader). Input: data/synthetic/seed-<seed>/ produced by M2's ct_synth (layout: docs/02_CONTRACTS.md §7).

    python scripts/seed_synthetic.py --seed 42                  # load the bundle (idempotent: existing ids skipped)
    python scripts/seed_synthetic.py --seed 42 --generate 10000 # no bundle yet: deterministic M1 fallback world
    python scripts/seed_synthetic.py --generate 10000 --evidence 300000   # IT-15 scale smoke data

Order: districts/blocks/panchayats -> assets -> technicians (+ users) -> raters -> tickets(+events) -> evidence ->
habitations/towers/asset_context (M3 tables, seed values until H5). Staff demo users are created with password
`civictrack-dev` (dev only). `truth_*` fields are never loaded (CI greps for this)."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import random
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "api"))

from app.core import all_models  # noqa: E402,F401
from app.core.db import is_postgres, sessionmaker  # noqa: E402
from app.core.ledger_repo import register_data_version  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.domains.channels.ingest import _row_hash  # noqa: E402
from app.domains.channels.models import Evidence, IdempotencyKey  # noqa: E402
from app.domains.registry.models import Asset, Block, District, Panchayat, Rater, Technician, User  # noqa: E402
from app.domains.registry.qr import keypad_digits, short_code_for  # noqa: E402
from app.domains.ticketing import sla  # noqa: E402
from app.domains.ticketing.models import Ticket, TicketEvent  # noqa: E402
from app.domains.ticketing.priority import load_config  # noqa: E402
from sqlalchemy import select, text  # noqa: E402

DEMO_PASSWORD = "civictrack-dev"
DEMO_USERS = [("admin", "admin"), ("dispatcher", "dispatcher"), ("district", "district_officer"),
              ("panchayat", "panchayat_officer"), ("auditor", "auditor"), ("auditor2", "auditor"),
              ("mitra", "water_mitra"), ("mitra2", "water_mitra")]
FAULTS = ["PUMP_FAILURE", "POWER_FAILURE", "PAYMENT_MODULE", "FILTER_RO", "SOURCE_DRY", "LEAK", "VANDALISM", "OTHER"]


def _ts(v: Any) -> datetime | None:
    if v in (None, ""):
        return None
    d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=UTC)


class Loader:
    def __init__(self, s: Any) -> None:
        self.s = s
        self.codes: set[str] = set(c for c in [])
        self.n: dict[str, int] = {}

    def count(self, k: str, n: int = 1) -> None:
        self.n[k] = self.n.get(k, 0) + n

    async def exists(self, model: Any, pk: Any) -> bool:
        return await self.s.get(model, pk) is not None

    async def code(self, aid: uuid.UUID) -> str:
        for attempt in range(50):
            c = short_code_for(aid, attempt)
            if c not in self.codes and (await self.s.execute(select(Asset.id).where(Asset.short_code == c))).first() is None:
                self.codes.add(c)
                return c
        raise RuntimeError("short code space exhausted")

    async def geography(self, g: dict[str, Any]) -> None:
        for d in g.get("districts", []):
            if not await self.exists(District, d["id"]):
                self.s.add(District(id=d["id"], name=d.get("name", d["id"])))
                self.count("districts")
        await self.s.flush()
        for b in g.get("blocks", []):
            if not await self.exists(Block, b["id"]):
                self.s.add(Block(id=b["id"], district_id=b["district_id"], name=b.get("name", b["id"])))
                self.count("blocks")
        await self.s.flush()
        for p in g.get("panchayats", []):
            if not await self.exists(Panchayat, p["id"]):
                self.s.add(Panchayat(id=p["id"], block_id=p["block_id"], district_id=p["district_id"],
                                     name=p.get("name", p["id"])))
                self.count("panchayats")
        await self.s.flush()

    async def asset(self, f: dict[str, Any]) -> None:
        pr, (lon, lat) = f["properties"], f["geometry"]["coordinates"][:2]
        aid = uuid.UUID(str(pr["id"]))
        if await self.exists(Asset, aid):
            return
        p = await self.s.get(Panchayat, pr["panchayat_id"])
        code = await self.code(aid)
        self.s.add(Asset(id=aid, asset_class=pr.get("asset_class", "water_atm"), name=pr.get("name", code),
                         lon=float(lon), lat=float(lat), install_date=_ts(pr.get("install_date")),
                         district_id=p.district_id, block_id=p.block_id, panchayat_id=p.id,
                         source_type=pr.get("source_type"), source_ref=pr.get("source_ref"), short_code=code,
                         ivr_digits=keypad_digits(code)))
        self.count("assets")

    async def technician(self, t: dict[str, Any], i: int) -> None:
        tid = uuid.UUID(str(t["id"]))
        if await self.exists(Technician, tid):
            return
        u = User(id=uuid.uuid5(tid, "user"), username=t.get("username", f"tech{i:03d}"),
                 password_hash=hash_password(DEMO_PASSWORD), role="technician", full_name=t.get("name", f"Tech {i}"),
                 home_lon=t["home"]["lon"], home_lat=t["home"]["lat"])
        if (await self.s.execute(select(User.id).where(User.username == u.username))).first() is None:
            self.s.add(u)
            await self.s.flush()
        self.s.add(Technician(id=tid, user_id=u.id, name=t.get("name", f"Tech {i}"), skills=list(t.get("skills", [])),
                              home_lon=t["home"]["lon"], home_lat=t["home"]["lat"], capacity=int(t.get("capacity", 4)),
                              block_id=t.get("block_id")))
        self.count("technicians")

    async def rater(self, r: dict[str, Any]) -> None:
        rid = uuid.UUID(str(r["id"]))
        if await self.exists(Rater, rid):
            return
        self.s.add(Rater(id=rid, rater_class=r.get("class", "citizen"), phone_hash=r.get("phone_hash"),
                         panchayat_id=r.get("panchayat_id")))  # truth_tpr / truth_fpr deliberately NOT loaded
        self.count("raters")

    async def ticket(self, t: dict[str, Any]) -> None:
        """History-faithful insert: final state + one ticket_events row per history step."""
        tid = uuid.UUID(str(t["id"]))
        if await self.exists(Ticket, tid):
            return
        a = await self.s.get(Asset, uuid.UUID(str(t["asset_id"])))
        if a is None:
            return
        hist = sorted(t.get("history") or [{"state": t.get("state", "REPORTED"), "t": t["opened_at"]}],
                      key=lambda h: h["t"])
        opened = _ts(t.get("opened_at") or hist[0]["t"])
        fc = t.get("fault_code", "OTHER")
        sev = int(t.get("severity") or load_config().severity(fc))
        final = hist[-1]["state"]
        closed = _ts(hist[-1]["t"]) if final in ("VERIFIED_CLOSED", "UNVERIFIED_CLOSED") else None
        cause = t.get("delay_cause") or "none"
        row = Ticket(id=tid, asset_id=a.id, district_id=a.district_id, block_id=a.block_id,
                     panchayat_id=a.panchayat_id, state=final, fault_code=fc, severity=sev,
                     priority=float(t.get("priority", 1.0)), opened_at=opened,
                     sla_deadline=sla.initial_deadline(opened, sev),
                     stage="none" if closed else "repair", escalation_level=int(t.get("escalation_level", 0)),
                     delay_cause=cause, delay_hours_by_cause={cause: float(t.get("delay_h", 0))} if cause != "none" else {},
                     paused_h=float(t.get("delay_h", 0)) if cause in ("parts", "budget", "access", "power") else 0.0,
                     assigned_technician_id=uuid.UUID(str(t["technician_id"])) if t.get("technician_id") else None,
                     claimed_by_technician_id=uuid.UUID(str(t["technician_id"])) if t.get("technician_id") else None,
                     reporter_rater_id=uuid.UUID(str(t["reporter_rater_id"])) if t.get("reporter_rater_id") else None,
                     closed_at=closed, version=1)
        self.s.add(row)
        await self.s.flush()
        prev = None
        for i, h in enumerate(hist, start=1):
            self.s.add(TicketEvent(ticket_id=tid, seq=i, event_key=f"seed:{i}", kind="seed", from_state=prev,
                                   to_state=h["state"], actor="seed", payload={}, at=_ts(h["t"])))
            prev = h["state"]
        self.count("tickets")

    async def evidence(self, e: dict[str, Any]) -> None:
        key = e["client_event_id"]
        if await self.s.get(IdempotencyKey, key) is not None:
            return
        tk = "ticket" if e.get("ticket_id") else "asset" if e.get("asset_id") else "edge" if e.get("edge_id") else "cell"
        g = e.get("geom") or {}
        row = Evidence(id=uuid.UUID(str(e["id"])) if e.get("id") else uuid.uuid4(), client_event_id=key,
                       kind=e["kind"], target_kind=tk,
                       ticket_id=uuid.UUID(str(e["ticket_id"])) if e.get("ticket_id") else None,
                       asset_id=uuid.UUID(str(e["asset_id"])) if e.get("asset_id") else None,
                       edge_id=uuid.UUID(str(e["edge_id"])) if e.get("edge_id") else None, cell_id=e.get("cell_id"),
                       rater_id=uuid.UUID(str(e["rater_id"])) if e.get("rater_id") else None,
                       channel=e.get("channel", "qr_pwa"), lon=g.get("lon"), lat=g.get("lat"),
                       gps_accuracy_m=e.get("gps_accuracy_m"), t=_ts(e["t"]), vote=e.get("vote"),
                       value={k: v for k, v in (e.get("value") or {}).items() if not k.startswith("truth_")},
                       media_ids=[], integrity_weight=float(e.get("integrity_weight", 1.0)),
                       flags=list(e.get("flags") or []), cluster_key=e.get("cluster_key"),
                       received_at=_ts(e.get("received_at") or e["t"]), hash="")
        row.hash = _row_hash(row)
        self.s.add(row)
        self.s.add(IdempotencyKey(key=key, ref_id=row.id))
        self.count("evidence")


async def demo_users(s: Any, district: str, block: str, panchayat: str, lon: float, lat: float) -> None:
    pans = [r for r in (await s.execute(select(Panchayat.id).order_by(Panchayat.id).limit(2))).scalars()]
    for i, (name, role) in enumerate(DEMO_USERS):
        if (await s.execute(select(User.id).where(User.username == name))).first():
            continue
        s.add(User(id=uuid.uuid5(uuid.NAMESPACE_DNS, f"civictrack-{name}"), username=name,
                   password_hash=hash_password(DEMO_PASSWORD), role=role, full_name=name.title(), district_id=district,
                   block_id=block, panchayat_id=pans[i % len(pans)] if pans else panchayat,
                   home_lon=lon + 0.01 * i, home_lat=lat))


def generate(seed: int, n_assets: int, n_evidence: int, out: Path) -> Path:
    """Deterministic fallback bundle (same layout as M2's) until ct_synth lands. NOT the benchmark."""
    rng = random.Random(seed)
    out.mkdir(parents=True, exist_ok=True)
    d = {"id": "dst-tumakuru", "name": "Tumakuru"}
    blocks = [{"id": f"blk-{i:02d}", "district_id": d["id"], "name": f"Block {i}"} for i in range(4)]
    pans = [{"id": f"pch-{b['id'][4:]}-{j:02d}", "block_id": b["id"], "district_id": d["id"],
             "name": f"Panchayat {b['id'][4:]}-{j}"} for b in blocks for j in range(max(1, n_assets // 250 // 4 or 3))]
    centre = (77.10, 13.34)
    pcentre = {p["id"]: (centre[0] + rng.uniform(-0.4, 0.4), centre[1] + rng.uniform(-0.4, 0.4)) for p in pans}
    feats = []
    for i in range(n_assets):
        p = pans[i % len(pans)]
        cx, cy = pcentre[p["id"]]
        aid = uuid.UUID(int=rng.getrandbits(128), version=4)
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [cx + rng.gauss(0, 0.02),
                                                                                       cy + rng.gauss(0, 0.02)]},
                      "properties": {"id": str(aid), "asset_class": "water_atm", "name": f"Water ATM {i:05d}",
                                     "install_date": f"20{rng.randint(15, 24)}-0{rng.randint(1, 9)}-15",
                                     "panchayat_id": p["id"], "block_id": p["block_id"], "source_type": "borewell"}})
    techs = [{"id": str(uuid.UUID(int=rng.getrandbits(128), version=4)), "name": f"Technician {i:03d}",
              "username": f"tech{i:03d}", "skills": rng.choice([["water_atm"], ["water_atm", "POWER_FAILURE"], []]),
              "home": {"lon": centre[0] + rng.uniform(-0.4, 0.4), "lat": centre[1] + rng.uniform(-0.4, 0.4)},
              "capacity": rng.randint(3, 6), "block_id": blocks[i % 4]["id"]} for i in range(max(10, n_assets // 300))]
    now = datetime(2026, 12, 15, tzinfo=UTC)
    tickets, evidence = [], []
    for f in rng.sample(feats, k=min(len(feats), max(5, n_assets // 20))):
        tid = str(uuid.UUID(int=rng.getrandbits(128), version=4))
        t0 = now - timedelta(hours=rng.uniform(24, 24 * 80))
        tech = rng.choice(techs)["id"]
        steps = ["REPORTED", "TRIAGED", "ASSIGNED", "IN_REPAIR", "CLAIMED_FIXED", "VERIFYING"]
        steps += [rng.choice(["VERIFIED_CLOSED", "VERIFIED_CLOSED", "UNVERIFIED_CLOSED"])]
        hist, t = [], t0
        for st in steps:
            hist.append({"state": st, "t": t.isoformat()})
            t += timedelta(hours=rng.uniform(0.2, 20))
        cause = rng.choice(["none", "none", "parts", "power", "access"])
        tickets.append({"id": tid, "asset_id": f["properties"]["id"], "fault_code": rng.choice(FAULTS),
                        "opened_at": t0.isoformat(), "history": hist, "technician_id": tech, "delay_cause": cause,
                        "delay_h": round(rng.uniform(2, 30), 2) if cause != "none" else 0})
        evidence.append({"client_event_id": f"seed-{tid}", "kind": "citizen_report", "asset_id": f["properties"]["id"],
                         "ticket_id": tid, "channel": rng.choice(["qr_pwa", "sms", "ivr"]), "t": t0.isoformat()})
    for k in range(n_evidence - len(evidence)):
        f = feats[k % len(feats)]
        lon, lat = f["geometry"]["coordinates"]
        evidence.append({"client_event_id": f"seed-ev-{seed}-{k}", "kind": "citizen_confirmation",
                         "asset_id": f["properties"]["id"], "channel": "qr_pwa", "vote": rng.choice(["works", "broken"]),
                         "geom": {"lon": lon, "lat": lat}, "gps_accuracy_m": 20.0,
                         "t": (now - timedelta(minutes=k)).isoformat()})
    files = {
        "geography.json": json.dumps({"districts": [d], "blocks": blocks, "panchayats": pans}),
        "assets.geojson": json.dumps({"type": "FeatureCollection", "features": feats}),
        "technicians.json": json.dumps(techs),
        "raters.json": json.dumps([]),
        "tickets.jsonl": "\n".join(json.dumps(t) for t in tickets) + "\n",
        "evidence.jsonl": "\n".join(json.dumps(e) for e in evidence) + "\n",
    }
    for name, body in files.items():
        (out / name).write_text(body, encoding="utf-8")
    manifest = {"seed": seed, "generator_version": "m1-fallback-0.1", "config": {"n_assets": n_assets},
                "files": {n: hashlib.sha256(b.encode()).hexdigest() for n, b in files.items()}}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return out


async def load(bundle: Path, batch: int = 2000) -> dict[str, int]:
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    async with sessionmaker()() as s:
        L = Loader(s)
        geo = json.loads((bundle / "geography.json").read_text(encoding="utf-8"))
        await L.geography(geo)
        for i, f in enumerate(json.loads((bundle / "assets.geojson").read_text(encoding="utf-8"))["features"]):
            await L.asset(f)
            if i % batch == batch - 1:
                await s.flush()
        await s.flush()
        for i, t in enumerate(json.loads((bundle / "technicians.json").read_text(encoding="utf-8"))):
            await L.technician(t, i)
        if (bundle / "raters.json").is_file():
            for r in json.loads((bundle / "raters.json").read_text(encoding="utf-8")):
                await L.rater(r)
        await s.flush()
        with (bundle / "tickets.jsonl").open(encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    await L.ticket(json.loads(line))
        await s.commit()
        n = 0
        with (bundle / "evidence.jsonl").open(encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    await L.evidence(json.loads(line))
                    n += 1
                    if n % batch == 0:
                        await s.commit()
        d0, b0 = geo["districts"][0]["id"], geo["blocks"][0]["id"]
        p0 = geo["panchayats"][0]["id"]
        first = json.loads((bundle / "assets.geojson").read_text(encoding="utf-8"))["features"][0]["geometry"]
        await demo_users(s, d0, b0, p0, *first["coordinates"][:2])
        sha = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
        await register_data_version(s, f"synthetic/seed-{manifest.get('seed')}",
                                    str(manifest.get("generator_version", "unknown")), sha,
                                    licence="CC-BY-4.0 (synthetic)")
        await s.commit()
        if is_postgres(s):
            for v in ("mv_panchayat_kpi", "mv_district_kpi"):
                await s.execute(text(f"REFRESH MATERIALIZED VIEW {v}"))
            await s.commit()
        return L.n


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--dir", type=Path, default=None, help="bundle dir (default data/synthetic/seed-<seed>)")
    ap.add_argument("--generate", type=int, default=0, metavar="N_ASSETS",
                    help="write a deterministic fallback bundle first (used only if no M2 bundle exists)")
    ap.add_argument("--evidence", type=int, default=0, help="with --generate: total evidence rows")
    a = ap.parse_args()
    bundle = a.dir or ROOT / "data" / "synthetic" / f"seed-{a.seed}"
    if not (bundle / "manifest.json").is_file():
        if not a.generate:
            raise SystemExit(f"{bundle} has no manifest.json. Run M2's generator, or pass --generate 2000 for the "
                             "M1 fallback world.")
        generate(a.seed, a.generate, a.evidence, bundle)
        print(f"generated fallback bundle in {bundle}")
    counts = asyncio.run(load(bundle))
    print("loaded:", json.dumps(counts), f"| demo staff password: {DEMO_PASSWORD}")


if __name__ == "__main__":
    main()
