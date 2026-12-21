"""Integration scenarios: need `docker compose up` + `make seed`. Base URL from CT_API (default localhost:8000).
Skipped automatically when the stack is not reachable."""
import os
import subprocess
import sys
import uuid
from pathlib import Path

import httpx
import pytest

API = os.getenv("CT_API", "http://localhost:8000")
ROOT = Path(__file__).resolve().parents[2]
SECRET = {"X-CT-Webhook-Secret": os.getenv("CT_WEBHOOK_SECRET", "dev-only-webhook-secret")}


HERE = Path(__file__).resolve().parent


def pytest_collection_modifyitems(items):
    for it in items:  # the hook sees the whole session: only mark tests in this folder
        if HERE in Path(str(it.fspath)).resolve().parents:
            it.add_marker(pytest.mark.integration)


@pytest.fixture(scope="session")
def api():
    try:
        httpx.get(f"{API}/healthz", timeout=2).raise_for_status()
    except Exception:
        msg = f"stack not reachable at {API} (run docker compose up && make seed)"
        if os.getenv("CT_REQUIRE_STACK"):  # CI sets this so a dead stack fails instead of skipping green
            pytest.fail(msg)
        pytest.skip(msg)
    with httpx.Client(base_url=API, timeout=20) as c:
        yield c


def token(role: str, sub: str | None = None) -> dict:
    args = [sys.executable, str(ROOT / "scripts" / "dev_token.py"), role] + (["--sub", sub] if sub else [])
    out = subprocess.run(args, capture_output=True, text=True, check=True).stdout.strip()
    return {"Authorization": f"Bearer {out}"}


@pytest.fixture(scope="session")
def token_for():
    return token


@pytest.fixture(scope="session")
def secret():
    return SECRET


@pytest.fixture(scope="session")
def staff():
    return {r: token(r) for r in ("dispatcher", "district_officer", "admin")}


@pytest.fixture
def citizen(api):
    r = api.post("/v1/auth/device", json={"device_key": uuid.uuid4().hex * 2})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def free_asset(api, staff):
    """An asset without an open ticket."""
    page = api.get("/v1/assets?limit=500", headers=staff["dispatcher"]).json()["items"]
    for a in page:
        if api.get(f"/v1/qr/code/{a['short_code']}").json()["open_ticket_id"] is None:
            return a
    pytest.skip("no free asset; reseed")
