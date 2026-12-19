import pytest
from fastapi.testclient import TestClient


@pytest.mark.m1
def test_boot_and_stub_routes():
    from app.main import app

    c = TestClient(app)
    assert c.get("/healthz").json() == {"status": "ok"}
    for path in [
        "/v1/tickets/x",
        "/v1/belief/asset/x",
        "/v1/audits/certificate?scope=block:b",
        "/v1/decisions/x",
        "/v1/reach/reachability?district_id=d",
    ]:
        r = c.get(path)
        assert r.status_code == 200 and r.headers["X-CT-Stub"] == "1", path


@pytest.mark.m1
def test_ledger_chain_detects_tamper():
    import hashlib

    from app.core.ledger import GENESIS, compute_hash, payload_to_bytes, verify_entries

    es, prev = [], GENESIS
    for i in range(3):
        pb = payload_to_bytes({"i": i})
        ph = hashlib.sha256(pb).hexdigest()
        h = compute_hash(prev, "t", str(i), ph)
        es.append(
            dict(seq=i, kind="t", ref_id=str(i), payload_bytes=pb, payload_hash=ph, prev_hash=prev, hash=h)
        )
        prev = h
    assert verify_entries(es)
    es[1]["payload_bytes"] = b'{"i":99}'
    assert not verify_entries(es)
