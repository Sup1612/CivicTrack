"""OWNER: M1. Routes the Service Desk and the citizen app rely on: region, QR link, photo view, proof in the claim event."""
import pytest
from app.domains.registry import qr as qrmod
from tests.test_m1_api import _to_verifying

pytestmark = pytest.mark.m1


async def test_region_is_public(client):
    r = await client.get("/v1/region")
    assert r.status_code == 200
    reg = r.json()
    ring = reg["boundary"]["coordinates"][0]
    assert reg["id"] and reg["district"]["id"] and reg["block"]["id"]
    assert ring[0] == ring[-1] and len(ring) >= 4
    x0, y0, x1, y1 = reg["bbox"]
    assert all(x0 <= p[0] <= x1 and y0 <= p[1] <= y1 for p in ring)


async def test_qr_link_round_trips(client, world):
    aid = world.assets[0]
    r = await client.get(f"/v1/qr/{aid}/link", headers=world.h("dispatcher"))
    assert r.status_code == 200, r.text
    link = r.json()
    assert link["url"].endswith("/r/" + link["token"])
    assert qrmod.parse_token(link["token"]) == aid
    res = (await client.get(f"/v1/qr/resolve/{link['token']}")).json()
    assert res["asset_id"] == str(aid) and res["short_code"] == link["short_code"]
    assert (await client.get(f"/v1/qr/{aid}/link")).status_code == 401


async def test_claim_event_carries_proof_and_photo_is_viewable(client, world):
    tid = await _to_verifying(client, world)
    evs = (await client.get(f"/v1/tickets/{tid}/events", headers=world.h("dispatcher"))).json()
    claim = next(e for e in evs if e["to_state"] == "CLAIMED_FIXED")
    assert claim["payload"]["geom"]["lat"] and claim["payload"]["gps_accuracy_m"] == 8
    mid = claim["payload"]["media_ids"][0]
    img = await client.get(f"/v1/media/{mid}/view", headers=world.h("dispatcher"))
    assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg"
    assert img.content[:2] == b"\xff\xd8"  # re-encoded JPEG (EXIF stripped, faces blurred)
    assert (await client.get(f"/v1/media/{mid}/view")).status_code == 401
