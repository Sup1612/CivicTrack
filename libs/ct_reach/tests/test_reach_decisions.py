"""Reachability, gap map, candidate sites, costs and siting (library parts of M3-V12, V17, V22 to V26)."""

from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID

import numpy as np
import pytest
from civictrack_contracts.models import BeliefState, DecisionRequest, ReachabilityItem
from ct_engine.coverage_plugin import CoverageObjective
from ct_engine.decision_card import build_card
from ct_engine.equity import equity_frontier
from ct_engine.exact import greedy_gap, solve_exact
from ct_engine.optimiser import Constraints, greedy_with_seeds
from ct_reach.candidates import SiteOption, feasible_options, hilltops
from ct_reach.config import load
from ct_reach.costs import estimate_cost
from ct_reach.gap_map import EvidenceStatus, evidence_status, unmet_demand
from ct_reach.grid import Grid, to_metric
from ct_reach.reachability import asset_reachability, mix_operators
from ct_reach.signal_model import Terrain, combined_probability, predict
from ct_reach.siting import CandidateSite, Demand, SignalScenarios, SitingWorld, prepare
from reach_world import make_sites, make_terrain, make_world

pytestmark = pytest.mark.m3
A, B = UUID(int=1), UUID(int=2)
NOW = datetime(2026, 12, 19, tzinfo=UTC)


def request(**changes):
    fields = dict(module="reach", problem="tower_siting", district_id="demo", budget_inr=20_000_000, n_scenarios=40)
    return DecisionRequest(**{**fields, **changes})


# ---------------------------------------------------------------- reachability
def test_reachability_formula_and_blind_spot():
    grid = Grid(14600, 7000, 60, 60)
    basic, data, people = np.zeros(3600), np.zeros(3600), np.ones(3600)
    good, east = int(grid.index(701_050, 1_461_050)), int(grid.index(704_050, 1_461_050))
    basic[good], data[good] = 0.9, 0.6
    basic[east] = 0.95
    # A stands 300 m from the good cell; B is about 1.1 km from the nearest usable cell.
    assets = [(A, 701_350.0, 1_461_050.0), (B, 702_950.0, 1_461_050.0)]
    near, blind = asset_reachability(grid, data, basic, people, assets)
    ok = load("operators")["channel_success"]
    r = 1 - (1 - 0.6 * ok["data"]) * (1 - 0.9 * ok["sms"]) * (1 - 0.9 * ok["voice"])
    assert near.item.reporting_reachability == pytest.approx(r) and not near.item.below_threshold
    assert near.item.best_fallback_channel == "sms"
    assert near.item.nearest_signal_spot_distance_m == pytest.approx(300)
    assert blind.item.reporting_reachability == 0 and blind.item.below_threshold
    assert blind.item.best_fallback_channel == "qr_pwa"  # works offline
    assert blind.item.nearest_signal_spot_distance_m == pytest.approx(1100)
    x, y = to_metric(blind.item.nearest_signal_spot.lon, blind.item.nearest_signal_spot.lat)
    assert (x, y) == (pytest.approx(704_050, abs=0.1), pytest.approx(1_461_050, abs=0.1))
    assert near.pop_served == grid.within(701_350, 1_461_050, 1000).size
    assert ReachabilityItem.model_validate_json(near.item.model_dump_json()) == near.item
    nowhere = asset_reachability(grid, data * 0, basic * 0, people, assets[:1])[0].item
    assert nowhere.nearest_signal_spot is None and nowhere.nearest_signal_spot_distance_m is None


def test_public_places_are_preferred_if_not_much_farther():
    grid, basic = Grid(14600, 7000, 60, 60), np.zeros(3600)
    cells = [int(grid.index(x, 1_463_050)) for x in (702_050, 704_150, 705_550)]  # 1000, 1100, 2500 m away
    basic[cells] = 0.9
    args = (grid, basic, basic, basic, [(A, 703_050.0, 1_463_050.0)])
    distance = [
        asset_reachability(*args, public_cells=np.array(p, dtype=int))[0].item.nearest_signal_spot_distance_m
        for p in ([], [cells[1]], [cells[2]])
    ]
    assert distance == pytest.approx([1000, 1100, 1000])


def test_operator_mix():
    share = load("operators")["market_share"]
    assert sum(share.values()) == pytest.approx(1)
    assert mix_operators({"jio": np.array([1.0]), "bsnl": np.array([0.5])})[0] == pytest.approx(
        share["jio"] + share["bsnl"] / 2
    )
    for bad in ({}, {"unknown": np.array([1.0])}):
        with pytest.raises(ValueError):
            mix_operators(bad)


# ---------------------------------------------------------------- gap map
def test_gaps_are_only_measured_when_samples_agree():
    p = np.array([0.9, 0.1, 0.1, 0.1, 0.1])
    works, broken = np.array([0, 0, 3, 0, 1]), np.array([5, 0, 0, 1, 2])
    # cell 2: no listed tower but people measured signal -> must not be called a confirmed gap (M3-V12)
    assert evidence_status(p, works, broken).tolist() == [
        EvidenceStatus.LIKELY_SIGNAL, "unverified_gap", "unverified_gap", "unverified_gap", "measured_gap"
    ]  # fmt: skip
    assert unmet_demand(p[:2], np.array([100.0, 100.0])).tolist() == pytest.approx([0, 90])


# ---------------------------------------------------------------- candidates and costs
def test_candidate_filters():
    grid = Grid(0, 0, 100, 100)
    elevation, cover = np.zeros((100, 100)), np.full((100, 100), 40)
    row, col = np.mgrid[0:100, 0:100]
    elevation += 60 * np.exp(-((row - 50) ** 2 + (col - 50) ** 2) / 200)
    elevation[:, 90:] += np.arange(10) * 60  # a steep slope in the east
    cover[:5] = 80  # a lake in the south
    terrain = Terrain(grid, elevation, cover)
    assert (5050, 5050) in {(o.x_m, o.y_m) for o in hilltops(terrain)}
    assert hilltops(Terrain(grid, np.zeros((100, 100)), cover)) == []

    school, hill = SiteOption(5250, 5050, "public_building"), SiteOption(5050, 5050, "hilltop")
    lake, steep = SiteOption(5050, 250, "existing_site"), SiteOption(9550, 5050, "hilltop")
    outside = SiteOption(-500, 0, "hilltop")
    gap = grid.within(5050, 5050, 300)
    options = [hill, lake, steep, outside, school]
    assert feasible_options(terrain, options, gap, 1000) == [school]  # the hill is too close to the school
    assert feasible_options(terrain, options, gap, 100) == [school, hill]
    assert feasible_options(terrain, [SiteOption(50, 9950, "hilltop")], gap, 100) == []  # no gap nearby


def test_costs_take_the_cheapest_connection():
    c = load("costs")
    near = estimate_cost("new_macro", 100, 10)
    assert (near.backhaul, near.power) == ("fibre", "grid")
    assert near.total_inr == c["tower_capex_inr"]["new_macro"] + 100 * 600 + 10 * 500
    far = estimate_cost("upgrade", 50_000, 50_000, microwave_distance_m=8000)
    assert (far.backhaul, far.power) == ("microwave", "solar")
    assert estimate_cost("upgrade", 50_000, 0, microwave_distance_m=90_000).backhaul == "fibre"
    with pytest.raises(ValueError):
        estimate_cost("upgrade", -1, 0)


# ---------------------------------------------------------------- signal scenarios and siting
def test_signal_scenarios_surround_the_prediction():
    terrain, (site,) = make_terrain(), make_sites(5, 1, "s")
    signal = predict(terrain, site)
    draws = SignalScenarios(42, 400).probability(signal)
    assert draws.shape == (signal.cells.size, 400) and ((draws >= 0) & (draws <= 1)).all()
    assert np.array_equal(draws, SignalScenarios(42, 400).probability(signal))
    close, far = draws[signal.distance_m < 500].mean(), draws[signal.distance_m > 8000].mean()
    assert close > 0.9 > 0.2 > far
    doubtful = SignalScenarios(42, 400).probability(predict(terrain, replace(site, conf=0.3)))
    exists = doubtful.any(axis=0).mean()
    assert exists == pytest.approx(0.3, abs=0.08)  # a doubtful tower is missing in most scenarios
    both = combined_probability(terrain.grid.n_cells, [(signal.cells, draws[:, 0])] * 2)
    assert both[signal.cells] == pytest.approx(1 - (1 - draws[:, 0]) ** 2, abs=1e-6)


def test_tower_card_end_to_end():
    req, world = request(), make_world()
    card = build_card(req, *prepare(req, world))
    again = build_card(req, *prepare(req, world))
    assert [a.model_dump() for a in card.actions] == [a.model_dump() for a in again.actions]
    assert card.actions and card.cost_inr <= req.budget_inr
    assert {b.name for b in card.baselines} == {"random", "largest_first", "village_count", "exact_ilp"}
    assert {t.kind for t in card.pending_verification} == {"signal_check"}
    assert all(t.target_id.startswith("r") and t.geom for t in card.pending_verification)


def test_the_two_objectives_choose_different_towers():
    """One town of 5000 people in the west, four hamlets of 50 in the east, and money for one tower."""
    terrain = make_terrain()
    grid, (west, east) = terrain.grid, make_sites(5, 2, "site")
    sites = [replace(west, x_m=701_500, y_m=1_466_000), replace(east, x_m=710_500, y_m=1_466_000)]
    town = grid.index([701_550], [1_466_050])
    hamlets = grid.index([710_050, 710_950, 710_450, 710_550], [1_466_050, 1_466_050, 1_465_550, 1_466_550])
    people = np.zeros(grid.n_cells)
    people[town], people[hamlets] = 5000, 50
    demand = Demand(people, 0 * people, 0 * people, np.concatenate([town, hamlets]))
    options = [CandidateSite(s, 5_000_000, "block-01", s.site_id) for s in sites]
    world = SitingWorld(terrain, demand, [], options, [])
    chosen = {}
    for variant in ("people_and_facilities", "village_count"):
        req = request(objective_variant=variant, budget_inr=5_000_000)
        chosen[variant] = [a.candidate_id for a in build_card(req, *prepare(req, world)).actions]
    assert chosen == {"people_and_facilities": ["site-00"], "village_count": ["site-01"]}


class SamplerDouble:
    """Test double only; M2's real BeliefSampler is not implemented yet."""

    def draw(self, beliefs, n, seed):
        p = np.array([b.p_good for b in beliefs])
        return np.random.default_rng(seed).random((n, len(beliefs))) < p


def test_field_evidence_overrides_the_model():
    world = make_world()
    cells = world.demand.village_cells[:2]
    state = dict(object_kind="cell", ci_low=0, ci_high=1, n_effective_votes=5, updated_at=NOW)
    beliefs = {int(c): BeliefState(object_id="x", p_good=p, **state) for c, p in zip(cells, (1, 0), strict=True)}
    world = replace(world, beliefs=beliefs)
    with pytest.raises(ValueError, match="BeliefSampler"):
        prepare(request(), world)
    _, inputs = prepare(request(), world, SamplerDouble())
    unmet = inputs.objective.problem.unmet_demand[cells]
    assert (unmet[0] == 0).all() and (unmet[1] > 0).all()
    with pytest.raises(ValueError, match="objective_variant"):
        prepare(request(objective_variant="best"), world, SamplerDouble())


def test_siting_greedy_vs_exact_on_three_sub_regions():
    gaps = []
    for seed in range(3):
        req = request()
        candidates, inputs = prepare(req, make_world(seed, n_candidates=25))
        cost = {c.candidate_id: c.cost_inr for c in candidates}
        limits = Constraints(req.budget_inr, positions_m=inputs.positions_m, min_spacing_m=inputs.min_spacing_m)
        exact = solve_exact(inputs.exact_problem, cost, limits)
        gain = CoverageObjective(inputs.exact_problem).gain
        assert exact.proven_optimal
        gaps.append(greedy_gap(greedy_with_seeds(list(cost), cost, gain, limits).value, exact))
    print(f"\nsiting gaps on 3 sub-regions: {', '.join(f'{g:.2%}' for g in gaps)}")
    assert max(gaps) <= 0.10


def test_equity_frontier_on_towers():
    world = make_world()
    d = world.demand
    only_people = replace(world, demand=replace(d, criticality=0 * d.criticality, population=d.population * d.deprivation))
    plain, deprived = (
        prepare(request(equity_lambda=0), w)[1].objective.benefit_by_scenario for w in (world, only_people)
    )

    def solve(lam):
        req = request(equity_lambda=lam)
        return [a.candidate_id for a in build_card(req, *prepare(req, world)).actions]

    points = equity_frontier(solve, lambda s: plain(s).mean(), lambda s: deprived(s).mean())
    assert points[-1].deprived_benefit >= points[0].deprived_benefit
    assert points[-1].efficiency <= points[0].efficiency


def test_terrain_input_checks():
    grid = Grid(0, 0, 2, 2)
    with pytest.raises(ValueError, match="shape"):
        Terrain(grid, np.zeros((3, 3)), np.zeros((2, 2)))
    with pytest.raises(ValueError, match="gaps"):
        Terrain(grid, np.full((2, 2), np.nan), np.zeros((2, 2)))
