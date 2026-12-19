"""IT-13 (owner M1): committed OpenAPI == generated; every fixture parses (tests/contract)."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_openapi_has_no_drift(api):
    path = ROOT / "contracts" / "openapi" / "civictrack.v1.json"
    before = path.read_text(encoding="utf-8")
    subprocess.run([sys.executable, str(ROOT / "scripts" / "export_openapi.py")], check=True, capture_output=True)
    assert path.read_text(encoding="utf-8") == before, "run make openapi and commit"
    live = api.get("/openapi.json").json()
    assert set(live["paths"]) == set(json.loads(before)["paths"])
