"""OWNER: M3. The water network: tanks, junctions and culverts joined by channel segments (flow edges)."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import cached_property

import networkx as nx  # type: ignore[import-untyped]

NODE_KINDS = ("tank", "junction", "culvert")


@dataclass(frozen=True)
class FlowNode:
    node_id: str
    kind: str
    storage_m3: float = 0.0
    """Capacity. Only tanks store water."""
    initial_m3: float = 0.0
    catchment_m2: float = 0.0
    """Land draining directly into this node."""
    surface_m2: float = 0.0
    draw_m3_per_h: float = 0.0
    """Water taken for irrigation and supply."""
    curve_number: float = 75.0
    """SCS runoff curve number, 1-100."""
    exposed_households: int = 0
    """Aggregate count near the node. Never names, parcels or single properties."""
    x_m: float = 0.0
    y_m: float = 0.0

    def __post_init__(self) -> None:
        if self.kind not in NODE_KINDS:
            raise ValueError(f"{self.node_id}: unknown kind {self.kind!r}")
        if self.kind != "tank" and self.storage_m3 > 0:
            raise ValueError(f"{self.node_id}: only tanks can store water")
        amounts = (self.catchment_m2, self.surface_m2, self.draw_m3_per_h, self.exposed_households)
        if not 0 <= self.initial_m3 <= self.storage_m3 or min(amounts) < 0:
            raise ValueError(f"{self.node_id}: amounts must be >= 0 and initial_m3 at most storage_m3")
        if not 1 <= self.curve_number <= 100:
            raise ValueError(f"{self.node_id}: curve_number must be 1-100")


@dataclass(frozen=True)
class FlowEdge:
    edge_id: str
    src: str
    dst: str
    capacity_q: float
    """Flow in m3/s when clear."""
    recon_conf: float = 1.0
    """Confidence that this channel exists as drawn."""
    repair_cost_inr: int = 0
    displaced_households: float = 0.0
    """Aggregate estimate if the channel is cleared. Must be checked in the field."""
    encroachment_m2: float = 0.0


@dataclass(frozen=True)
class FlowGraph:
    nodes: Sequence[FlowNode]
    edges: Sequence[FlowEdge] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        if len({n.node_id for n in self.nodes}) != len(self.nodes):
            raise ValueError("node ids must be unique")
        if len({e.edge_id for e in self.edges}) != len(self.edges):
            raise ValueError("edge ids must be unique")
        known = {n.node_id for n in self.nodes}
        for e in self.edges:
            if e.src not in known or e.dst not in known:
                raise ValueError(f"{e.edge_id}: unknown node")
            if e.capacity_q < 0:
                raise ValueError(f"{e.edge_id}: capacity must be >= 0")
        if not nx.is_directed_acyclic_graph(self.network):
            raise ValueError("water cannot flow in a circle")

    @cached_property
    def network(self) -> nx.MultiDiGraph:
        g = nx.MultiDiGraph()
        g.add_nodes_from(n.node_id for n in self.nodes)
        g.add_edges_from((e.src, e.dst, e.edge_id) for e in self.edges)
        return g

    @cached_property
    def node(self) -> dict[str, FlowNode]:
        return {n.node_id: n for n in self.nodes}

    @cached_property
    def edge(self) -> dict[str, FlowEdge]:
        return {e.edge_id: e for e in self.edges}

    @cached_property
    def downstream_order(self) -> list[str]:
        """Nodes so that water always moves to a later one. Ties go by id to keep runs repeatable."""
        return list(nx.lexicographical_topological_sort(self.network))

    def out_edges(self, node_id: str) -> list[FlowEdge]:
        return sorted((self.edge[k] for _, _, k in self.network.out_edges(node_id, keys=True)), key=lambda e: e.edge_id)

    def in_edges(self, node_id: str) -> list[FlowEdge]:
        return sorted((self.edge[k] for _, _, k in self.network.in_edges(node_id, keys=True)), key=lambda e: e.edge_id)

    def catchment_above_m2(self, edge_id: str) -> float:
        """Total land draining through an edge."""
        src = self.edge[edge_id].src
        return sum(self.node[n].catchment_m2 for n in nx.ancestors(self.network, src) | {src})

    def edge_centrality(self) -> dict[str, float]:
        """Betweenness: how many upstream-downstream routes use each edge."""
        scores = nx.edge_betweenness_centrality(self.network, normalized=False)
        return {edge_id: float(v) for (_, _, edge_id), v in scores.items()}
