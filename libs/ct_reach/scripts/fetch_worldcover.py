"""ESA WorldCover 2021 land cover, about 130 MB per 3-degree tile.
Run: uv run python libs/ct_reach/scripts/fetch_worldcover.py --bbox 77.6 13.3 77.9 13.6"""

from download import area, fetch, tile_corners, tile_name

for lat, lon in tile_corners(area(__doc__ or ""), 3):
    name = f"ESA_WorldCover_10m_2021_v200_{''.join(tile_name(lat, lon))}_Map.tif"
    fetch(
        f"https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/{name}",
        name, "esa_worldcover", "2021-v200", "CC BY 4.0",
    )  # fmt: skip
