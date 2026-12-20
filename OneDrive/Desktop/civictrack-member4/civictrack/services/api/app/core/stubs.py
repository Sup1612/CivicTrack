"""OWNER: M1. Stub helper: endpoints return contract fixtures until the owner replaces them.
Replacing a stub = delete the stub_fixture() call in your own router. Header X-CT-Stub: 1 marks stub responses."""
import json
from pathlib import Path

from fastapi.responses import JSONResponse


def _fixtures_dir() -> Path:
    for p in Path(__file__).resolve().parents:
        if (p / "contracts" / "fixtures").is_dir():
            return p / "contracts" / "fixtures"
    raise RuntimeError("contracts/fixtures not found")


def stub_fixture(name: str) -> JSONResponse:
    return JSONResponse(json.loads((_fixtures_dir() / name).read_text()), headers={"X-CT-Stub": "1"})
