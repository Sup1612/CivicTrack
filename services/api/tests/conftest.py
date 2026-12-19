"""M1 test harness: SQLite (aiosqlite) + fakeredis + in-memory object storage + sandbox SMS gateway.
PostgreSQL-only behaviour (ledger trigger, partitions, MVs, PostGIS KNN) is covered by tests marked `integration`
that run against `docker compose up` (see tests/integration/)."""
from __future__ import annotations

import os

os.environ.setdefault("CT_ENV", "test")

import uuid  # noqa: E402
from collections.abc import AsyncIterator  # noqa: E402
from dataclasses import dataclass, field  # noqa: E402
from typing import Any  # noqa: E402

import fakeredis  # noqa: E402
import httpx  # noqa: E402
import pytest  # noqa: E402
from app.core import all_models  # noqa: E402,F401
from app.core.db import Base, init_engine, sessionmaker  # noqa: E402
from app.core.foreign import foreign_metadata  # noqa: E402
from app.core.redis import set_redis  # noqa: E402
from app.core.security import create_token, hash_password  # noqa: E402
from app.core.storage import MemoryStorage, set_storage  # noqa: E402
from app.domains.channels.sms import SandboxGateway, set_gateway  # noqa: E402
from civictrack_contracts import Role  # noqa: E402

BASE_LON, BASE_LAT = 77.4500, 13.2200


@dataclass
class World:
    district: str = "dst-tumakuru"
    block: str = "blk-gubbi"
    panchayats: list[str] = field(default_factory=lambda: ["pch-a", "pch-b"])
    assets: list[uuid.UUID] = field(default_factory=list)
    technicians: list[uuid.UUID] = field(default_factory=list)
    users: dict[str, uuid.UUID] = field(default_factory=dict)
    tokens: dict[str, str] = field(default_factory=dict)
    tech_tokens: list[str] = field(default_factory=list)

    def h(self, role: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.tokens[role]}"}


@pytest.fixture
async def db(tmp_path: Any) -> AsyncIterator[None]:
    eng = init_engine(f"sqlite+aiosqlite:///{tmp_path / 'ct.db'}")
    async with eng.begin() as c:
        await c.run_sync(Base.metadata.create_all)
        await c.run_sync(foreign_metadata.create_all)
    set_redis(fakeredis.FakeAsyncRedis())
    set_storage(MemoryStorage())
    set_gateway(SandboxGateway())
    from app.domains.ticketing.priority import load_config

    load_config.cache_clear()
    yield
    await eng.dispose()


@pytest.fixture
async def client(db: None) -> AsyncIterator[httpx.AsyncClient]:
    from app.main import app

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def build_world(n_assets: int = 4, n_tech: int = 2, tech_capacity: int = 4) -> World:
    from app.domains.registry.models import Block, District, Panchayat, Technician, User
    from app.domains.registry.service import create_asset

    w = World()
    async with sessionmaker()() as s:
        s.add(District(id=w.district, name="Tumakuru"))
        s.add(Block(id=w.block, district_id=w.district, name="Gubbi"))
        for p in w.panchayats:
            s.add(Panchayat(id=p, block_id=w.block, district_id=w.district, name=p.upper()))
        await s.flush()
        roles = {"admin": Role.ADMIN, "dispatcher": Role.DISPATCHER, "district": Role.DISTRICT_OFFICER,
                 "panchayat": Role.PANCHAYAT_OFFICER, "auditor": Role.AUDITOR, "mitra": Role.WATER_MITRA,
                 "auditor_b": Role.AUDITOR}
        for key, role in roles.items():
            u = User(id=uuid.uuid4(), username=key, password_hash=hash_password("password123"), role=role.value,
                     full_name=key, district_id=w.district, block_id=w.block,
                     panchayat_id="pch-a" if key in ("panchayat", "auditor") else "pch-b",
                     home_lon=BASE_LON, home_lat=BASE_LAT)
            s.add(u)
            w.users[key] = u.id
            extra = {"panchayat_id": u.panchayat_id, "district_id": w.district}
            w.tokens[key] = create_token(str(u.id), role, extra=extra)
        for i in range(n_tech):
            u = User(id=uuid.uuid4(), username=f"tech{i}", role=Role.TECHNICIAN.value, home_lon=BASE_LON,
                     home_lat=BASE_LAT)
            s.add(u)
            await s.flush()
            k = Technician(id=uuid.uuid4(), user_id=u.id, name=f"Tech {i}", skills=["water_atm"],
                           home_lon=BASE_LON + 0.01 * i, home_lat=BASE_LAT, capacity=tech_capacity)
            s.add(k)
            w.technicians.append(k.id)
            w.tech_tokens.append(create_token(str(u.id), Role.TECHNICIAN))
        w.tokens["tech"] = w.tech_tokens[0] if w.tech_tokens else ""
        taken: set[str] = set()
        for i in range(n_assets):
            a = await create_asset(s, asset_class="water_atm", name=f"ATM {i}", lon=BASE_LON + 0.002 * i,
                                   lat=BASE_LAT, panchayat_id=w.panchayats[i % 2], taken_codes=taken)
            w.assets.append(a.id)
        await s.commit()
    return w


@pytest.fixture
async def world(db: None) -> World:
    return await build_world()


async def citizen(client: httpx.AsyncClient, key: str | None = None) -> dict[str, str]:
    r = await client.post("/v1/auth/device", json={"device_key": key or uuid.uuid4().hex + uuid.uuid4().hex})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def report_body(asset_id: uuid.UUID, *, cid: str | None = None, lon: float | None = BASE_LON,
                lat: float | None = BASE_LAT, acc: float | None = 10.0, fault: str = "PUMP_FAILURE") -> dict[str, Any]:
    body: dict[str, Any] = {"client_event_id": cid or f"dev-{uuid.uuid4().hex[:12]}", "kind": "citizen_report",
                            "asset_id": str(asset_id), "channel": "qr_pwa", "t": "2026-12-18T05:00:00Z",
                            "value": {"fault_code": fault}}
    if lon is not None:
        body["geom"] = {"lon": lon, "lat": lat}
        body["gps_accuracy_m"] = acc
    return body


def vote_body(ticket_id: str, vote: str, *, cid: str | None = None) -> dict[str, Any]:
    return {"client_event_id": cid or f"dev-{uuid.uuid4().hex[:12]}", "kind": "citizen_confirmation",
            "ticket_id": ticket_id, "channel": "qr_pwa", "t": "2026-12-18T06:00:00Z", "vote": vote,
            "geom": {"lon": BASE_LON, "lat": BASE_LAT}, "gps_accuracy_m": 15.0}
