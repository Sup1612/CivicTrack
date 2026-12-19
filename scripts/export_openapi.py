"""OWNER: M1. Writes contracts/openapi/civictrack.v1.json. CI fails if the committed file drifts. M4 generates TS types from it."""
import json
from pathlib import Path

from app.main import app

out = Path(__file__).resolve().parents[1] / "contracts" / "openapi" / "civictrack.v1.json"
out.write_text(json.dumps(app.openapi(), indent=2, sort_keys=True) + "\n")
print("wrote", out)
