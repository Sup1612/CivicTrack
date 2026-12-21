"""A made-up 12 x 12 km district for tests. Its hidden truth differs from our model on purpose: signal fades faster,
forests block more, and shadowing is spatially correlated."""

import numpy as np
from civictrack_contracts.models import DataVersionRef
from ct_reach.calibration import Samples, cell_features
from ct_reach.grid import Grid
from ct_reach.propagation import signal_probability
from ct_reach.signal_model import Terrain, assumed_site, predict
from ct_reach.siting import CandidateSite, Demand, SitingWorld
from scipy.ndimage import gaussian_filter

SIDE = 120


def smooth(rng, scale, spread):
    field = gaussian_filter(rng.standard_normal((SIDE, SIDE)), scale, mode="wrap")
    return field / field.std() * spread


def make_terrain(seed=0):
    rng = np.random.default_rng(seed)
    forest = smooth(rng, 6, 1) > 0.8
    return Terrain(Grid(14600, 7000, SIDE, SIDE), 700 + smooth(rng, 9, 35), np.where(forest, 10, 40))


def make_sites(seed, n, prefix, conf=1.0, tower_class="small"):
    xy = np.random.default_rng(seed).uniform(0, SIDE * 100, (n, 2)) + (700_000, 1_460_000)
    return [assumed_site(f"{prefix}-{i:02}", x, y, tower_class, conf) for i, (x, y) in enumerate(xy)]


def make_samples(seed=0, n=2500, native=0):
    """Field samples from the hidden truth, with model features attached."""
    terrain, rng = make_terrain(seed), np.random.default_rng(seed + 100)
    signals = [predict(terrain, s) for s in make_sites(seed + 1, 5, "tower")]
    features, rsrp = cell_features(terrain, signals)
    distance = np.nan_to_num(features[:, 0], nan=20_000)
    truth = rsrp - 6 * np.log10(np.maximum(distance, 100) / 1000) - 10 * (terrain.land_cover.ravel() == 10)
    truth += smooth(rng, 4, 5).ravel()
    cells = rng.choice(terrain.grid.n_cells, n, replace=False)
    works = rng.random(n) < signal_probability(truth[cells], -110, 4)
    measured = np.full(n, np.nan)
    measured[:native] = truth[cells[:native]] + rng.normal(0, 3, native)
    x, y = terrain.grid.centres()
    return Samples(x[cells], y[cells], features[cells], rsrp[cells], works, measured)


def make_world(seed=0, n_candidates=15, beliefs=None):
    terrain, rng = make_terrain(seed), np.random.default_rng(seed + 200)
    n = terrain.grid.n_cells
    population, villages = np.zeros(n), rng.choice(n, 40, replace=False)
    population[villages] = rng.lognormal(5.5, 1, 40)
    criticality = np.zeros(n)
    criticality[villages[:10]] = 200
    east = np.arange(n) % SIDE >= SIDE // 2
    demand = Demand(population, np.where(east, 0.9, 0.1), criticality, villages)
    candidates = [
        CandidateSite(s, int(rng.integers(3, 9)) * 1_000_000, f"block-{int(s.x_m > 706_000) + 1:02}", s.site_id)
        for s in make_sites(seed + 2, n_candidates, "site")
    ]
    versions = [DataVersionRef(dataset="made-up", version=str(seed), sha256="0" * 64)]
    return SitingWorld(
        terrain, demand, make_sites(seed + 1, 2, "tower", conf=0.5), candidates, versions, beliefs or {}
    )
