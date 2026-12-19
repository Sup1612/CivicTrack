"""OWNER: M3. Shared helper for the fetch_*.py scripts. Files go to data/raw/, which git ignores.

Every download is listed in data/raw/manifest.json with the fields of M1's data_versions table, so the rows can be
registered as soon as M1's register_data_version() exists."""

import argparse
import hashlib
import json
import os
import shutil
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

RAW = Path(__file__).resolve().parents[3] / "data" / "raw"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; dataset-fetch/1.0)"}


def fetch(
    url: str, name: str, dataset: str, version: str, licence: str, raw: Path = RAW,
    body: bytes | None = None, public_url: str | None = None,
) -> Path:  # fmt: skip
    """Download once and record it. public_url replaces the address in the manifest if the real one holds a key."""
    raw.mkdir(parents=True, exist_ok=True)
    target = raw / name
    if not target.exists():
        partial = target.with_name(name + ".part")
        request = urllib.request.Request(url, data=body, headers=HEADERS)
        with urllib.request.urlopen(request, timeout=300) as reply, partial.open("wb") as out:
            shutil.copyfileobj(reply, out)
        partial.replace(target)
        _record(raw, name, {
            "dataset": dataset, "version": version, "licence": licence, "source_url": public_url or url,
            "sha256": _sha256(target), "fetched_at": datetime.now(UTC).isoformat(),
        })  # fmt: skip
    print(target)
    return target


def _sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _record(raw: Path, name: str, row: dict[str, str]) -> None:
    manifest = raw / "manifest.json"
    rows = json.loads(manifest.read_text()) if manifest.exists() else {}
    rows[name] = row
    manifest.write_text(json.dumps(rows, indent=2, sort_keys=True) + "\n")


def area(description: str) -> tuple[float, float, float, float]:
    """Read --bbox west south east north (degrees) from the command line."""
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--bbox", nargs=4, type=float, required=True, metavar=("WEST", "SOUTH", "EAST", "NORTH"))
    west, south, east, north = parser.parse_args().bbox
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        parser.error("expected west < east and south < north in degrees")
    return west, south, east, north


def tile_corners(bbox: tuple[float, float, float, float], size: int) -> list[tuple[int, int]]:
    """(lat, lon) of the south-west corner of every size-degree tile touching the box."""
    west, south, east, north = bbox
    return [
        (lat, lon)
        for lat in range(int(south // size) * size, int(-(-north // 1)), size)
        for lon in range(int(west // size) * size, int(-(-east // 1)), size)
    ]


def tile_name(lat: int, lon: int) -> tuple[str, str]:
    return f"{'N' if lat >= 0 else 'S'}{abs(lat):02}", f"{'E' if lon >= 0 else 'W'}{abs(lon):03}"


def secret(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise SystemExit(f"set the environment variable {name} first")
    return urllib.parse.quote(value)
