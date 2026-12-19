"""IT-05 (owner M1): window expires with 0 votes -> UNVERIFIED_CLOSED, never verified. Runs the window job
in-process against the stack's database with `now` shifted past the window."""
import asyncio
import os
import sys
from datetime import timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "services" / "api"))


def test_silence_is_not_consent(api, staff):
    os.environ.setdefault("CT_DATABASE_URL", "postgresql+asyncpg://ct:ct@localhost:5432/civictrack")
    page = api.get("/v1/tickets?state=VERIFYING&limit=1", headers=staff["dispatcher"]).json()
    if not page["items"]:
        pytest.skip("no VERIFYING ticket (run IT-02 or the demo first)")
    tid = page["items"][0]["id"]
    from app.core.db import init_engine, utcnow
    from app.domains.ticketing.jobs import verification_window_job

    init_engine(os.environ["CT_DATABASE_URL"])
    asyncio.run(verification_window_job(utcnow() + timedelta(hours=73)))
    t = api.get(f"/v1/tickets/{tid}", headers=staff["dispatcher"]).json()
    assert t["state"] == "UNVERIFIED_CLOSED"
