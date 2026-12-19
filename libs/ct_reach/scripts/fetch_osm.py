"""OpenStreetMap buildings, roads, streams and water bodies for a small area, through the Overpass API.
Run: uv run python libs/ct_reach/scripts/fetch_osm.py --bbox 77.6 13.3 77.7 13.4"""

import urllib.parse
from datetime import UTC, datetime

from download import area, fetch

west, south, east, north = area(__doc__ or "")
box, today = f"({south},{west},{north},{east})", datetime.now(UTC).date().isoformat()
query = f"""[out:json][timeout:240];
(way["building"]{box}; way["highway"]{box}; way["waterway"]{box}; nwr["natural"="water"]{box};
 nwr["amenity"~"^(school|clinic|hospital|drinking_water)$"]{box};);
out tags geom;"""
fetch(
    "https://overpass-api.de/api/interpreter", f"osm_{west}_{south}_{east}_{north}_{today}.json",
    "openstreetmap", today, "ODbL 1.0", body=urllib.parse.urlencode({"data": query}).encode(),
)  # fmt: skip
