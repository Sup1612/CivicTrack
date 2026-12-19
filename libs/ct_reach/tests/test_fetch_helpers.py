"""Download helpers, tested with a local file instead of the internet."""

import hashlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from download import fetch, secret, tile_corners, tile_name  # noqa: E402

pytestmark = pytest.mark.m3


def test_tiles_cover_the_area():
    pilot = (77.6, 13.3, 78.1, 13.6)
    assert tile_corners(pilot, 1) == [(13, 77), (13, 78)]
    assert tile_corners(pilot, 3) == [(12, 75), (12, 78)]
    assert tile_corners((77.0, 13.0, 78.0, 14.0), 1) == [(13, 77)]
    assert tile_name(13, 77) == ("N13", "E077") and tile_name(-3, -70) == ("S03", "W070")


def test_download_is_recorded_once_and_hides_keys(tmp_path, monkeypatch):
    source = tmp_path / "source.txt"
    source.write_text("towers")
    raw = tmp_path / "raw"
    args = dict(dataset="d", version="1", licence="CC BY 4.0", raw=raw, public_url="https://example.org/file")
    first = fetch(source.as_uri(), "a.txt", **args)
    source.unlink()
    assert fetch(source.as_uri(), "a.txt", **args) == first  # already there, so nothing is downloaded
    row = json.loads((raw / "manifest.json").read_text())["a.txt"]
    assert row["sha256"] == hashlib.sha256(b"towers").hexdigest()
    assert row["source_url"] == "https://example.org/file"
    assert {"dataset", "version", "licence", "source_url", "sha256", "fetched_at"} == set(row)
    monkeypatch.delenv("OPENCELLID_TOKEN", raising=False)
    with pytest.raises(SystemExit, match="OPENCELLID_TOKEN"):
        secret("OPENCELLID_TOKEN")
