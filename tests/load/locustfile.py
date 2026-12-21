"""OWNER: M1. Load test (M1-V30 / IT-15): 200 rps ingest, p95 < 400 ms; dashboards p95 < 400 ms.
    make seed-scale && make load
Uses dev tokens (CT_ENV != prod). Assets are read once from the API."""
import random
import subprocess
import sys
import uuid
from pathlib import Path

from locust import HttpUser, between, events, task

ROOT = Path(__file__).resolve().parents[2]
ASSETS: list[dict] = []
PANCHAYATS: list[str] = []


def _tok(role: str) -> str:
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "dev_token.py"), role], capture_output=True,
                          text=True, check=True).stdout.strip()


@events.test_start.add_listener
def _load(environment, **_kw):
    import httpx

    h = {"Authorization": f"Bearer {_tok('dispatcher')}"}
    with httpx.Client(base_url=environment.host, timeout=30) as c:
        for off in range(0, 2000, 1000):
            ASSETS.extend(c.get(f"/v1/assets?limit=1000&offset={off}", headers=h).json()["items"])
        PANCHAYATS.extend(p["id"] for p in c.get("/v1/panchayats", headers=h).json())


class Citizen(HttpUser):
    wait_time = between(0.5, 1.5)
    weight = 4

    def on_start(self):
        r = self.client.post("/v1/auth/device", json={"device_key": uuid.uuid4().hex * 2})
        self.h = {"Authorization": f"Bearer {r.json()['access_token']}"}

    @task
    def confirm(self):
        a = random.choice(ASSETS)
        self.client.post("/v1/ingest/confirmation", name="/v1/ingest/confirmation", headers=self.h, json={
            "client_event_id": f"load-{uuid.uuid4().hex}", "kind": "citizen_confirmation", "asset_id": a["id"],
            "channel": "qr_pwa", "vote": random.choice(["works", "broken"]), "geom": a["geom"], "gps_accuracy_m": 15,
            "t": "2026-12-18T05:00:00Z"})


class Officer(HttpUser):
    wait_time = between(1, 3)
    weight = 1

    def on_start(self):
        self.h = {"Authorization": f"Bearer {_tok('district_officer')}"}

    @task(3)
    def dashboard(self):
        self.client.get(f"/v1/panchayats/{random.choice(PANCHAYATS)}/dashboard", headers=self.h,
                        name="/v1/panchayats/{id}/dashboard")

    @task(1)
    def tickets(self):
        self.client.get("/v1/tickets?open_only=true&limit=100", headers=self.h, name="/v1/tickets")
