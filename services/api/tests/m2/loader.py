"""Loads (a slice of) the synthetic bundle into the stand-in M1 tables. M1's real loader is scripts/seed_synthetic.py."""
from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa

from . import schema as S


def iso(x: str) -> datetime:
    return datetime.fromisoformat(x.replace("Z", "+00:00"))


async def load_static(session, w) -> None:
    st = w["static"]
    await session.execute(sa.insert(S.blocks), [dict(id=b["id"], district_id="demo") for b in st["blocks"]])
    await session.execute(sa.insert(S.panchayats), [dict(id=p["id"], block_id=p["block_id"]) for p in st["panchayats"]])
    await session.execute(sa.insert(S.assets), [dict(id=a["id"], name=a["name"], panchayat_id=a["panchayat_id"], block_id=a["block_id"],
                                                      install_date=iso(a["install_date"]), source_type=a["source_type"], asset_class="water_atm") for a in st["assets"]])
    await session.execute(sa.insert(S.raters), [{"id": r["id"], "rater_class": r["cls"]} for r in st["raters"]])
    await session.execute(sa.insert(S.asset_context), [dict(asset_id=a["id"], pop_served=a["hab_pop"]) for a in st["assets"]])


async def insert_evidence(session, e: dict) -> None:
    await session.execute(sa.insert(S.evidence), [dict(id=e["id"], kind=e["kind"], ticket_id=e["ticket_id"], asset_id=e["asset_id"], edge_id=e["edge_id"],
                                                        cell_id=e["cell_id"], rater_id=e["rater_id"], channel=e["channel"], t=iso(e["t"]), vote=e["vote"],
                                                        value=e["value"], integrity_weight=e["integrity_weight"], flags=e["flags"], cluster_key=e["cluster_key"])])


async def load_tickets(session, w, only_closed: bool = True) -> None:
    """Insert every ticket with its final state, state-history events, assignment and delay data (no evidence)."""
    for t in w["sim"]["tickets"]:
        h = t["history"]
        await session.execute(sa.insert(S.tickets), [dict(id=t["id"], asset_id=t["asset_id"], state=t["final_state"], fault_code=t["fault_code"], severity=t["severity"],
                                                           priority=1.0, opened_at=iso(t["opened_at"]), sla_deadline=iso(t["sla_deadline"]),
                                                           escalation_level=t["escalation_level"], paused_h=sum(v for k, v in t["delay_hours"].items()),
                                                           parts_wait_h=t["delay_hours"]["parts"], distance_m=t["distance_m"], delay_cause=t["delay_cause"], delay_hours=t["delay_hours"])])
        await session.execute(sa.insert(S.ticket_events), [dict(ticket_id=t["id"], to_state=x["state"], at=iso(x["at"])) for x in h])
        await session.execute(sa.insert(S.assignments), [dict(ticket_id=t["id"], technician_id=t["technician_id"], solved_at=iso(h[0]["at"]))])
