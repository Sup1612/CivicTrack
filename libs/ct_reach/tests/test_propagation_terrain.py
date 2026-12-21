"""Path loss, diffraction and line of sight (M3-V09, M3-V10)."""

import numpy as np
import pytest
from ct_reach.propagation import (
    is_extrapolated,
    knife_edge_loss_db,
    path_loss,
    path_loss_db,
    signal_probability,
)
from ct_reach.viewshed import terrain_effect
from hypothesis import given
from hypothesis import strategies as st

pytestmark = pytest.mark.m3
frequency, height = st.floats(150, 2600), st.floats(10, 200)


def test_propagation_matches_textbook_values():
    """The widely quoted urban forms for a 30 m mast: 126.4 + 35.2 log d (900 MHz), 136.2 + 35.2 log d (1800)."""
    for d_km in (1, 5, 10):
        slope = 35.22 * np.log10(d_km)
        assert path_loss_db(d_km * 1000, 900, 30, 1.5, "urban") == pytest.approx(126.4 + slope, abs=0.1)
        assert path_loss_db(d_km * 1000, 1800, 30, 1.5, "urban") == pytest.approx(136.2 + slope, abs=0.1)
    # Open-area correction at 900 MHz: 4.78 * 2.954^2 - 18.33 * 2.954 + 40.94 = 28.5 dB
    assert path_loss_db(5000, 900, 30, environment="urban") - path_loss_db(5000, 900, 30) == pytest.approx(28.5, abs=0.1)


@given(f=frequency, h=height, env=st.sampled_from(["urban", "suburban", "rural"]))
def test_propagation_is_monotone_and_never_below_free_space(f, h, env):
    d = np.geomspace(20, 50_000, 60)
    loss = path_loss(d, f, h, 1.5, env)
    assert (np.diff(loss) > 0).all()
    assert (loss >= 32.45 + 20 * np.log10(f) + 20 * np.log10(d / 1000) - 1e-9).all()
    assert (path_loss(d[d >= 1000], f, h * 1.2, 1.5, env) <= loss[d >= 1000] + 1e-9).all()


def test_propagation_range_flags_and_bad_inputs():
    assert not is_extrapolated(5000, 900, 40)
    assert is_extrapolated(500, 900, 40) and is_extrapolated(5000, 2300, 40) and is_extrapolated(5000, 900, 15)
    for bad in ((1000, 0, 30), (1000, 900, 0)):
        with pytest.raises(ValueError):
            path_loss_db(*bad)
    with pytest.raises(ValueError, match="environment"):
        path_loss_db(1000, 900, 30, environment="moon")


def test_knife_edge_known_points():
    assert knife_edge_loss_db([-1, 0]) == pytest.approx([0, 6.0], abs=0.1)  # grazing a ridge costs 6 dB
    assert (np.diff(knife_edge_loss_db(np.linspace(-0.7, 10, 50))) >= 0).all()


def test_signal_probability():
    assert signal_probability([-110, -102, -118], -110, 8) == pytest.approx([0.5, 0.841, 0.159], abs=1e-3)


ROW, COL = np.array([50.0, 50.0]), np.array([30.0, 90.0])


def test_viewshed_ridge_blocks_only_what_is_behind_it():
    ridge = np.zeros((101, 101))
    ridge[:, 60] = 150
    effect = terrain_effect(ridge, 100, (50, 10), 40, ROW, COL, 1.5, 900)
    assert effect.line_of_sight.tolist() == [True, False]
    assert effect.loss_db[1] > 10 and effect.loss_db[0] < 10
    taller = terrain_effect(ridge, 100, (50, 10), 400, ROW, COL, 1.5, 900)
    assert taller.loss_db[1] < effect.loss_db[1]


def test_viewshed_flat_ground_and_earth_curvature():
    flat = np.full((3, 600), 700.0)
    near = terrain_effect(flat, 100, (1, 0), 40, np.array([1.0]), np.array([50.0]), 1.5, 900)
    far = terrain_effect(flat, 100, (1, 0), 40, np.array([1.0]), np.array([590.0]), 1.5, 900)
    assert near.line_of_sight.all() and not far.line_of_sight.any()
    same_cell = terrain_effect(flat, 100, (1, 5), 40, np.array([1.0]), np.array([5.0]), 1.5, 900)
    assert same_cell.loss_db.tolist() == [0]
    assert terrain_effect(flat, 100, (1, 0), 40, np.array([]), np.array([]), 1.5, 900).loss_db.size == 0
