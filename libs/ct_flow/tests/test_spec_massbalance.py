"""M3-V28: no water may appear or disappear in the simulator."""

import numpy as np
import pytest
from ct_flow.graph import FlowEdge, FlowGraph, FlowNode
from ct_flow.rainfall import runoff_mm, storm_scenarios
from ct_flow.simulator import simulate, simulate_batch
from ct_flow.study import random_cascade
from hypothesis import given, settings
from hypothesis import strategies as st

pytestmark = pytest.mark.m3


def tank(name, **values):
    fields = dict(storage_m3=10_000, initial_m3=5_000, catchment_m2=1e6, surface_m2=8_000, draw_m3_per_h=20)
    return FlowNode(name, "tank", **{**fields, **values})


def chain():
    return FlowGraph([tank("a"), tank("b"), tank("c")], [FlowEdge("ab", "a", "b", 4), FlowEdge("bc", "b", "c", 4)])


def test_mass_is_conserved_on_a_chain():
    """3-tank chain, storm: rain_in == delta_storage + evap + draw + spill_out_of_system (tolerance 1e-6)."""
    rain = np.array([0, 20, 60, 40, 0, 0.0])
    for blocked in ({}, {"ab": True}, {"ab": 0.5, "bc": True}):
        result = simulate(chain(), rain, blocked)
        water_in = result.runoff_in[0]
        assert water_in == pytest.approx(3 * runoff_mm(rain, 75).sum() / 1000 * 1e6)
        stored = result.final_storage.sum() - result.initial_storage.sum()
        left = result.evaporated + result.drawn + result.outflow + result.flooded.sum()
        assert abs(water_in - stored - left[0]) < 1e-6
        assert abs(result.balance_error()[0]) < 1e-6


@settings(max_examples=60, deadline=None)
@given(seed=st.integers(0, 10**6), tanks=st.integers(1, 12), dt=st.sampled_from([0.25, 1, 3]))
def test_mass_is_conserved_on_random_cascades(seed, tanks, dt):
    graph, rng = random_cascade(seed, tanks), np.random.default_rng(seed)
    blockage = rng.choice([0, 1, 0.4], (len(graph.edges), 4))
    result = simulate_batch(graph, storm_scenarios(seed, 4, hours=24), blockage, dt)
    assert np.abs(result.balance_error()).max() < 1e-6
    for part in (result.final_storage, result.flooded, result.outflow, result.evaporated, result.drawn):
        assert (part >= 0).all()
    capacity = np.array([graph.node[n].storage_m3 for n in result.node_ids])
    assert (result.final_storage <= capacity[:, None] + 1e-9).all()


def test_blocked_edge_carries_nothing():
    rain = np.full(6, 30.0)
    blocked = simulate(chain(), rain, {"ab": True})
    alone = simulate(FlowGraph([tank("b"), tank("c")], [FlowEdge("bc", "b", "c", 4)]), rain, {})
    b, c = (blocked.node_ids.index(n) for n in "bc")
    assert blocked.flooded[[b, c], 0] == pytest.approx(alone.flooded[:, 0])
    assert blocked.outflow == pytest.approx(alone.outflow)
    zero = FlowGraph([tank("a"), tank("b")], [FlowEdge("ab", "a", "b", 0)])
    assert simulate(zero, rain, {}).flooded[0, 0] > 0


def test_batch_equals_single_runs():
    graph, rain = random_cascade(3, 5), storm_scenarios(1, 3)
    blockage = np.random.default_rng(0).choice([0.0, 1.0], (len(graph.edges), 3))
    batch = simulate_batch(graph, rain, blockage)
    for z in range(3):
        one = simulate(graph, rain[:, z], {e.edge_id: blockage[i, z] for i, e in enumerate(graph.edges)})
        np.testing.assert_allclose(one.flooded[:, 0], batch.flooded[:, z])


def test_runoff_known_value_and_storms():
    # SCS example: CN 80 gives S = 63.5 mm; 100 mm of rain -> (100 - 12.7)^2 / (100 + 50.8) = 50.5 mm
    assert runoff_mm(np.full(10, 10.0), 80).sum() == pytest.approx(50.54, abs=0.01)
    assert runoff_mm(np.array([5.0, 5.0]), 80).sum() == 0
    assert runoff_mm(np.array([30.0]), 100).sum() == pytest.approx(30)
    storms = storm_scenarios(42, 2000)
    assert storms.sum(axis=0).mean() == pytest.approx(120, rel=0.05)
    assert np.array_equal(storms, storm_scenarios(42, 2000)) and (storms[12:] == 0).all()
    with pytest.raises(ValueError):
        storm_scenarios(1, 2, hours=5, rain_hours=6)


def test_bad_inputs_are_rejected():
    a, b = tank("a"), tank("b")
    for build in (
        lambda: FlowNode("x", "lake"),
        lambda: FlowNode("x", "culvert", storage_m3=5),
        lambda: tank("x", initial_m3=20_000),
        lambda: tank("x", curve_number=0),
        lambda: FlowGraph([a, a]),
        lambda: FlowGraph([a, b], [FlowEdge("e", "a", "b", 1), FlowEdge("e", "a", "b", 1)]),
        lambda: FlowGraph([a], [FlowEdge("e", "a", "z", 1)]),
        lambda: FlowGraph([a, b], [FlowEdge("e", "a", "b", -1)]),
        lambda: FlowGraph([a, b], [FlowEdge("e", "a", "b", 1), FlowEdge("f", "b", "a", 1)]),
        lambda: simulate(chain(), np.ones(3), {"zz": True}),
        lambda: simulate(chain(), np.ones(3), {"ab": 1.5}),
        lambda: simulate(chain(), -np.ones(3), {}),
    ):
        with pytest.raises(ValueError):
            build()
