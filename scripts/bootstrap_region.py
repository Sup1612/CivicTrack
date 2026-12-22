"""OWNER: M1. Start a clean deployment for one real region: no synthetic data.

    python scripts/bootstrap_region.py                       # region from config/region.json, admin password prompted
    python scripts/bootstrap_region.py --password 's3cret'   # non-interactive

Creates the district, block and panchayat named in config/region.json and one `admin` login. Nothing else:
assets, technicians, complaints and verifications are all created through the apps. Idempotent."""
from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "api"))

from app.core import all_models  # noqa: E402,F401
from app.core.db import sessionmaker  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.domains.registry.models import Block, District, Panchayat, User  # noqa: E402
from sqlalchemy import select  # noqa: E402


async def bootstrap(region: dict, username: str, password: str) -> list[str]:
    done: list[str] = []
    d, b = region["district"], region["block"]
    async with sessionmaker()() as s:
        if await s.get(District, d["id"]) is None:
            s.add(District(id=d["id"], name=d["name"]))
            done.append(f"district {d['name']}")
        if await s.get(Block, b["id"]) is None:
            s.add(Block(id=b["id"], district_id=d["id"], name=b["name"]))
            done.append(f"block {b['name']}")
        if await s.get(Panchayat, region["id"]) is None:
            s.add(Panchayat(id=region["id"], block_id=b["id"], district_id=d["id"], name=region["name"]))
            done.append(f"panchayat {region['name']}")
        await s.flush()
        if not (await s.execute(select(User.id).where(User.username == username))).first():
            c = region["center"]
            s.add(User(id=uuid.uuid4(), username=username, password_hash=hash_password(password), role="admin",
                       full_name="Administrator", district_id=d["id"], block_id=b["id"], panchayat_id=region["id"],
                       home_lon=c["lon"], home_lat=c["lat"]))
            done.append(f"user {username} (admin)")
        await s.commit()
    return done


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--region", type=Path, default=ROOT / "config" / "region.json")
    ap.add_argument("--username", default="admin")
    ap.add_argument("--password", default=None)
    a = ap.parse_args()
    password = a.password or getpass.getpass(f"password for {a.username}: ")
    if len(password) < 8:
        raise SystemExit("use a password of at least 8 characters")
    region = json.loads(a.region.read_text(encoding="utf-8"))
    done = asyncio.run(bootstrap(region, a.username, password))
    print("created: " + (", ".join(done) if done else "nothing (already set up)"))


if __name__ == "__main__":
    main()
