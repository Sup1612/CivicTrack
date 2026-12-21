"""Copernicus GLO-30 elevation, about 40 MB per 1-degree tile.
Run: uv run python libs/ct_reach/scripts/fetch_dem.py --bbox 77.6 13.3 77.9 13.6"""

from download import area, fetch, tile_corners, tile_name

for lat, lon in tile_corners(area(__doc__ or ""), 1):
    ns, ew = tile_name(lat, lon)
    tile = f"Copernicus_DSM_COG_10_{ns}_00_{ew}_00_DEM"
    fetch(
        f"https://copernicus-dem-30m.s3.amazonaws.com/{tile}/{tile}.tif",
        f"{tile}.tif", "copernicus_glo30", "2021", "Copernicus DEM licence (free, attribution required)",
    )  # fmt: skip
