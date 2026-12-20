"""OWNER: M3. Deterministic tank-cascade water balance: S(t+1)=S(t)+inflow-evap-draw-spill; spill routed on edges capped by Q_max*(1-blockage)."""


def simulate(graph, rainfall_mm, blocked: dict[str, bool], dt_h: float = 1.0):
    raise NotImplementedError("M3")
