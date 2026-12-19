"""OWNER: M3. Rough tower cost = capex + backhaul + power. All unit costs are placeholders (config/costs.yaml)."""

from dataclasses import dataclass

from ct_reach.config import load


@dataclass(frozen=True)
class CostEstimate:
    capex_inr: int
    backhaul_inr: int
    power_inr: int
    backhaul: str
    power: str

    @property
    def total_inr(self) -> int:
        return self.capex_inr + self.backhaul_inr + self.power_inr


def estimate_cost(
    site_type: str, fibre_distance_m: float, grid_distance_m: float, microwave_distance_m: float | None = None
) -> CostEstimate:
    """Cheapest way to connect and power a site.

    site_type: new_macro, new_small or upgrade. microwave_distance_m: distance to a site in line of sight with
    backhaul, or None if there is none.
    """
    if fibre_distance_m < 0 or grid_distance_m < 0:
        raise ValueError("distances must be >= 0")
    config = load("costs")
    backhaul = {"fibre": fibre_distance_m * config["backhaul"]["fibre_inr_per_m"]}
    if microwave_distance_m is not None and microwave_distance_m <= config["backhaul"]["microwave_max_m"]:
        backhaul["microwave"] = config["backhaul"]["microwave_hop_inr"]
    power = {"grid": grid_distance_m * config["power"]["grid_inr_per_m"], "solar": config["power"]["solar_inr"]}
    link, source = min(backhaul, key=backhaul.__getitem__), min(power, key=power.__getitem__)
    return CostEstimate(
        int(config["tower_capex_inr"][site_type]), round(backhaul[link]), round(power[source]), link, source
    )
