"""Cell grid, demand layer and tower merging (M3-V11)."""

import numpy as np
import pytest
import rasterio
from ct_reach.config import load
from ct_reach.demand import Facility, facility_criticality, habitations_from_buildings
from ct_reach.grid import Grid, cell_centre, cell_id_at, to_lonlat, to_metric
from ct_reach.towers import SOURCE_QUALITY, TowerRecord, infer_site, merge_sources
from rasterio.transform import from_origin

pytestmark = pytest.mark.m3


def test_coordinates_round_trip_near_the_pilot_region():
    lon, lat = np.array([77.4512, 77.7]), np.array([13.2231, 13.6])
    x, y = to_metric(lon, lat)
    back = to_lonlat(x, y)
    np.testing.assert_allclose(back, (lon, lat), atol=1e-8)
    cx, cy = cell_centre(cell_id_at(x[0], y[0]))
    assert abs(cx - x[0]) <= 50 and abs(cy - y[0]) <= 50
    with pytest.raises(ValueError):
        cell_centre("12/34/56")


def test_grid_ids_do_not_depend_on_the_window():
    small, large = Grid.covering([700_050], [1_460_050]), Grid.covering([700_050], [1_460_050], margin_m=1000)
    assert small.n_cells == 1 and large.n_cells == 21 * 21
    assert small.cell_id(0) == large.cell_id(int(large.index(700_050, 1_460_050))) == "r14600c7000"
    x, y = large.centres()
    assert large.index(x, y).tolist() == list(range(large.n_cells))
    assert large.index(0, 0) == -1


def test_cells_within_radius():
    grid = Grid(0, 0, 50, 50)
    x, y = grid.centres()
    for px, py, r in ((2512, 2480, 500), (10, 10, 730), (4990, 100, 60), (-900, -900, 100)):
        expected = np.flatnonzero(np.hypot(x - px, y - py) <= r)
        assert sorted(grid.within(px, py, r)) == expected.tolist()


def test_rasters_land_on_the_right_cells(tmp_path):
    """A 200 m population raster whose only people live in its north-west pixel."""
    people = np.zeros((5, 5), dtype="float32")
    people[0, 0] = 80
    path = tmp_path / "pop.tif"
    profile = dict(driver="GTiff", width=5, height=5, count=1, dtype="float32", crs="EPSG:32643")
    with rasterio.open(path, "w", transform=from_origin(700_000, 1_461_000, 200, 200), **profile) as f:
        f.write(people, 1)
    grid = Grid(14600, 7000, 10, 10)
    out = grid.read_raster(path, "sum")
    assert np.nansum(out) == pytest.approx(80)
    assert np.nansum(out[8:, :2]) == pytest.approx(80)  # north = last rows, west = first columns
    assert np.isnan(Grid(0, 0, 2, 2).read_raster(path, "bilinear")).all()


def test_blind_water_atms_weigh_more():
    grid, weight = Grid(0, 0, 2, 2), load("criticality")["facility_weight"]
    facilities = [
        Facility("water_atm", 50, 50, 0.2),
        Facility("water_atm", 150, 50, 0.9),
        Facility("school", 150, 50, 0.1),
        Facility("phc", 9999, 50),
    ]
    blind, seen_and_school = facility_criticality(grid, facilities)[:2]
    assert blind == 2 * weight["water_atm"]
    assert seen_and_school == weight["water_atm"] + weight["school"]


def test_habitations_are_building_clusters():
    rng = np.random.default_rng(0)
    x = np.concatenate([rng.normal(0, 60, 40), rng.normal(5000, 60, 30), [20_000]])
    found = habitations_from_buildings(x, np.zeros_like(x))
    assert [h.n_buildings for h in found] == [40, 30]
    assert found[1].x_m == pytest.approx(5000, abs=40)
    assert habitations_from_buildings(np.array([]), np.array([])) == []


def test_three_sources_one_tower():
    records = [
        TowerRecord("jio", "4g", "opencellid", 60, 0),
        TowerRecord("jio", "4g", "field_survey", 0, 0),
        TowerRecord("jio", "2g", "dbn", 0, 70),
        TowerRecord("airtel", "4g", "dbn", 0, 0),
        TowerRecord("jio", "4g", "dbn", 500, 0),
    ]
    merged = merge_sources(records)
    assert merge_sources(records[::-1]) == merged
    assert len(merged) == 3
    jio = merged[0]
    assert jio.sources == ("dbn", "field_survey", "opencellid") and jio.techs == {"2g", "4g"}
    assert max(SOURCE_QUALITY.values()) < jio.conf < 1
    repeated = merge_sources([records[0]] * 5)
    assert repeated[0].conf == SOURCE_QUALITY["opencellid"]  # repeating one source adds no confidence
    with pytest.raises(ValueError, match="unknown"):
        merge_sources([TowerRecord("jio", "4g", "rumour", 0, 0)])


def test_inferred_site_follows_the_strongest_signal():
    x, y = infer_site(np.array([0.0, 1000, 2000]), np.zeros(3), np.array([-70.0, -90, -110]))
    assert 0 <= x < 50 and y == 0
    with pytest.raises(ValueError):
        infer_site(np.zeros(2), np.zeros(2), np.zeros(2))
