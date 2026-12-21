"""OWNER: M3. Which blocked channel segments only make sense to repair together.

Two levels:
- A repair unit is a run of blocked edges in one unbranched channel. Clearing only part of it moves no extra water,
  so a unit is always repaired as a whole. Units never overlap, and each one is a candidate on the Decision Card.
- A bundle is a set of units along one downstream path. Repairing them together can be worth more than the sum of
  the single repairs. Bundles guide the solver when there are too many units to try every combination.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from civictrack_contracts.enums import CandidateKind
from civictrack_contracts.models import Candidate

from ct_flow.graph import FlowGraph


@dataclass(frozen=True)
class RepairUnit:
    unit_id: str
    edge_ids: tuple[str, ...]
    """From upstream to downstream."""


def repair_units(graph: FlowGraph, blocked: Iterable[str]) -> list[RepairUnit]:
    blocked = set(blocked)
    unknown = blocked - set(graph.edge)
    if unknown:
        raise ValueError(f"unknown edges: {sorted(unknown)}")
    units = []
    for edge_id in sorted(blocked):
        if _previous_in_channel(graph, edge_id, blocked) is not None:
            continue  # not the first blocked edge of its run
        run, current = [edge_id], _next_in_channel(graph, edge_id)
        while current is not None:
            if current in blocked:
                run.append(current)
            current = _next_in_channel(graph, current)
        units.append(RepairUnit(f"unit-{run[0]}", tuple(run)))
    return units


def downstream_bundles(graph: FlowGraph, units: list[RepairUnit], max_bundles: int = 500) -> list[frozenset[str]]:
    """Sets of two or more units met one after another on the way downstream, shortest first."""
    unit_of = {e: u.unit_id for u in units for e in u.edge_ids}
    found: set[frozenset[str]] = set()
    for unit in units:
        paths = [(graph.edge[unit.edge_ids[-1]].dst, frozenset({unit.unit_id}))]
        seen = set(paths)
        while paths and len(found) < max_bundles:
            node, members = paths.pop()
            for e in graph.out_edges(node):
                grown = members | {unit_of[e.edge_id]} if e.edge_id in unit_of else members
                if len(grown) > 1:
                    found.add(grown)
                if (e.dst, grown) not in seen:
                    seen.add((e.dst, grown))
                    paths.append((e.dst, grown))
    return sorted(found, key=lambda b: (len(b), sorted(b)))


def as_candidates(graph: FlowGraph, units: list[RepairUnit], block_of_edge: dict[str, str]) -> list[Candidate]:
    """Candidates with summed cost and harm. Harm is an aggregate household count, never a list of properties."""
    candidates = []
    for u in units:
        edges = [graph.edge[e] for e in u.edge_ids]
        candidates.append(
            Candidate(
                candidate_id=u.unit_id,
                kind=CandidateKind.CULVERT_BUNDLE,
                cost_inr=sum(e.repair_cost_inr for e in edges),
                group_id=block_of_edge[u.edge_ids[0]],
                harm=sum(e.displaced_households for e in edges),
                label=f"Clear {len(edges)} channel segment{'s' if len(edges) > 1 else ''} from {u.edge_ids[0]}",
                payload={"edge_ids": list(u.edge_ids)},
            )
        )
    return candidates


def _next_in_channel(graph: FlowGraph, edge_id: str) -> str | None:
    """The following edge, if only a plain pass-through node lies between the two."""
    return _continue_through(graph, graph.edge[edge_id].dst, forward=True)


def _previous_in_channel(graph: FlowGraph, edge_id: str, blocked: set[str]) -> str | None:
    """The closest blocked edge upstream in the same unbranched channel."""
    previous = _continue_through(graph, graph.edge[edge_id].src, forward=False)
    while previous is not None and previous not in blocked:
        previous = _continue_through(graph, graph.edge[previous].src, forward=False)
    return previous


def _continue_through(graph: FlowGraph, node_id: str, forward: bool) -> str | None:
    """A node passes water straight on if it stores and adds nothing and has one way in and one way out."""
    node, into, out = graph.node[node_id], graph.in_edges(node_id), graph.out_edges(node_id)
    if node.kind == "tank" or node.catchment_m2 > 0 or len(into) != 1 or len(out) != 1:
        return None
    return out[0].edge_id if forward else into[0].edge_id
