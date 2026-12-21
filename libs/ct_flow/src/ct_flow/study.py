"""OWNER: M3. How much does plain greedy lose on tank cascades? (M3-V31, table in docs/flow_method.md)

Run: uv run python -m ct_flow.study
The cascades are invented. The numbers describe the method, not any real place.
"""

import argparse
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass

import numpy as np
from ct_engine.cascade_plugin import CascadeObjective
from ct_engine.optimiser import Constraints, constrained_greedy, greedy_with_seeds

from ct_flow.bundles import downstream_bundles, repair_units
from ct_flow.graph import FlowEdge, FlowGraph, FlowNode
from ct_flow.optimise import RepairEvaluator
from ct_flow.rainfall import storm_scenarios


def random_cascade(seed: int, n_tanks: int) -> FlowGraph:
    """A tree of tanks: each one drains through two culverts into a lower tank, the last one out of the area."""
    rng = np.random.default_rng(seed)
    nodes, edges = [FlowNode("outlet", "junction")], []
    for i in range(n_tanks):
        size = float(rng.uniform(20_000, 120_000))
        nodes.append(
            FlowNode(
                f"tank{i:02}", "tank", storage_m3=size, initial_m3=size * float(rng.uniform(0.3, 0.9)),
                catchment_m2=float(rng.uniform(0.5, 4)) * 1e6, surface_m2=size / 2,
                draw_m3_per_h=float(rng.uniform(0, 50)), curve_number=float(rng.integers(70, 90)),
                exposed_households=int(rng.integers(0, 200)),
            )
        )  # fmt: skip
        below = "outlet" if i == 0 else f"tank{rng.integers(max(0, i - 3), i):02}"
        nodes.append(FlowNode(f"culvert{i:02}", "culvert", exposed_households=int(rng.integers(0, 60))))
        for part, (src, dst) in enumerate([(f"tank{i:02}", f"culvert{i:02}"), (f"culvert{i:02}", below)]):
            edges.append(
                FlowEdge(
                    f"e{i:02}{'ab'[part]}", src, dst, capacity_q=float(rng.uniform(3, 15)),
                    repair_cost_inr=int(rng.integers(1, 10)) * 100_000,
                    displaced_households=float(rng.integers(0, 4)), encroachment_m2=float(rng.uniform(0, 500)),
                )
            )  # fmt: skip
    return FlowGraph(nodes, edges)


@dataclass(frozen=True)
class Outcome:
    n_units: int
    greedy_gap: float
    seeded_gap: float


def compare(seed: int) -> Outcome | None:
    """Plain greedy, greedy with pair seeds, and the exact plan. None if no repair helps at all."""
    rng = np.random.default_rng([7, seed])
    graph = random_cascade(seed, int(rng.integers(4, 13)))
    blocked = [e.edge_id for e in graph.edges if rng.random() < 0.5]
    units = repair_units(graph, blocked)
    state = np.array([[e.edge_id in blocked] for e in graph.edges]).repeat(5, axis=1)
    evaluator = RepairEvaluator(graph, units, storm_scenarios(seed, 5), state)
    objective = CascadeObjective(
        [u.unit_id for u in units], lambda c: evaluator.benefits(c)[0], 5, downstream_bundles(graph, units)
    )
    cost: dict[str, float] = {
        u.unit_id: sum(graph.edge[e].repair_cost_inr for e in u.edge_ids) for u in units
    }
    harm = {u.unit_id: sum(graph.edge[e].displaced_households for e in u.edge_ids) for u in units}
    limits = Constraints(0.4 * sum(cost.values()), harm=harm, harm_cap=0.5 * sum(harm.values()))
    best = objective.solve(cost, limits).value
    if best <= 0:
        return None
    ids = list(objective.candidate_ids)
    plain = constrained_greedy(ids, cost, objective.gain, limits).value
    seeded = greedy_with_seeds(ids, cost, objective.gain, limits).value
    return Outcome(len(units), max(0.0, 1 - plain / best), max(0.0, 1 - seeded / best))


def run(n: int, workers: int = 4) -> list[Outcome]:
    with ProcessPoolExecutor(workers) as pool:
        return [o for o in pool.map(compare, range(n), chunksize=5) if o is not None]


def table(outcomes: list[Outcome]) -> str:
    plain = np.array([o.greedy_gap for o in outcomes])
    seeded = np.array([o.seeded_gap for o in outcomes])
    lines = ["| Loss compared with the exact plan | Greedy | Greedy with pair seeds |", "|---|---|---|"]
    lines.append(f"| Exact plan found | {(plain < 1e-9).mean():.0%} of cascades | {(seeded < 1e-9).mean():.0%} |")
    for name, share in {"Median": 0.5, "90th percentile": 0.9, "Worst": 1.0}.items():
        lines.append(f"| {name} | {np.quantile(plain, share):.1%} | {np.quantile(seeded, share):.1%} |")
    lines.append(f"| Average | {plain.mean():.1%} | {seeded.mean():.1%} |")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m ct_flow.study")
    parser.add_argument("--cascades", type=int, default=200)
    n = parser.parse_args().cascades
    outcomes = run(n)
    print(f"{n} invented cascades, {len(outcomes)} where a repair helps, "
          f"{min(o.n_units for o in outcomes)}-{max(o.n_units for o in outcomes)} repair units\n")  # fmt: skip
    print(table(outcomes))


if __name__ == "__main__":
    main()
