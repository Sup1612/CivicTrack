"""OWNER: M1. Writes contracts/openapi/civictrack.v1.json. CI fails if the committed file drifts. M4 generates TS types from it."""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "api"))
os.environ.setdefault("CT_ENV", "test")

from app.main import app  # noqa: E402

out = ROOT / "contracts" / "openapi" / "civictrack.v1.json"
out.write_text(json.dumps(app.openapi(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
print("wrote", out)
