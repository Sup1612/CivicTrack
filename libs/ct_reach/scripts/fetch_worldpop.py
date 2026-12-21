"""WorldPop India population 2020. Run: uv run python libs/ct_reach/scripts/fetch_worldpop.py [--fine]
The default 1 km file is 19 MB. --fine gets the 100 m file, which is 1.8 GB."""

import sys

from download import fetch

BASE = "https://data.worldpop.org/GIS/Population"
if "--fine" in sys.argv:
    fetch(f"{BASE}/Global_2000_2020/2020/IND/ind_ppp_2020.tif", "ind_ppp_2020.tif", "worldpop", "2020-100m", "CC BY 4.0")
else:
    name = "ind_ppp_2020_1km_Aggregated.tif"
    fetch(f"{BASE}/Global_2000_2020_1km/2020/IND/{name}", name, "worldpop", "2020-1km", "CC BY 4.0")
