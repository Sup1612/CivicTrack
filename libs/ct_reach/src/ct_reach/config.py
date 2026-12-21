"""OWNER: M3. Loads the YAML assumptions in libs/ct_reach/config/."""

from functools import cache
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"


@cache
def load(name: str) -> dict[str, Any]:
    """Read config/<name>.yaml once. Treat the result as read-only."""
    data = yaml.safe_load((CONFIG_DIR / f"{name}.yaml").read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{name}.yaml must contain a mapping")
    return data
