# Data licences (owner: M3, reviewed by M1)
Scripts in `libs/ct_reach/scripts/` download to `data/raw/` (not in git) and write version, licence, address and SHA-256 of
every file to `data/raw/manifest.json`. Copy those rows into `data_versions` once M1's `register_data_version()` exists.

| Dataset | Used for | Licence | What we must do | Script |
|---|---|---|---|---|
| Copernicus GLO-30 | elevation, water flow | Copernicus DEM licence | credit Copernicus/ESA/Airbus | `fetch_dem.py` |
| ESA WorldCover 2021 | land cover | CC BY 4.0 | credit ESA WorldCover | `fetch_worldcover.py` |
| WorldPop India 2020 | population | CC BY 4.0 | credit WorldPop | `fetch_worldpop.py` |
| OpenStreetMap | buildings, roads, streams, tanks | ODbL 1.0 | credit OSM contributors; share derived databases under ODbL | `fetch_osm.py` |
| OpenCelliD | tower positions | CC BY-SA 4.0 | credit; **public derived data must also be CC BY-SA 4.0** | `fetch_opencellid.py` |

**Not collected yet, licence to be checked first [VERIFY]:** Tarang Sanchar query results, DBN scheme lists, BharatNet points,
Census village directory, Sentinel-1/2.

Operator-level results are never published without permission.
