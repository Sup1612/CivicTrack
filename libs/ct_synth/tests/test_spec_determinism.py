import hashlib
import tempfile
from pathlib import Path

import pytest
from ct_synth.world import generate


def _digest(p: Path) -> str:
    h = hashlib.sha256()
    for f in sorted(p.rglob("*")):
        if f.is_file():
            h.update(f.read_bytes())
    return h.hexdigest()


@pytest.mark.m2
@pytest.mark.xfail(raises=NotImplementedError, strict=False)
def test_same_seed_same_bytes():
    with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
        generate(42, {}, a)
        generate(42, {}, b)
        assert _digest(Path(a)) == _digest(Path(b))
