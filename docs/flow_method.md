# FLOW method (owner: M3)
Screening model. A shortlist must be checked with a hydraulic model (HEC-RAS or SWMM) and in the field.

## Simulator
Hourly water balance from the highest node to the lowest: storage + inflow + runoff - evaporation - use - spill. Runoff follows the SCS
curve number method. A channel carries at most `capacity x (1 - blockage)`; the rest floods that node. Water in and water out
agree within 1e-6 m3 on random networks.

## Repairs
- Blocked segments in one unbranched channel form one **repair unit**, because clearing half of it moves no extra water.
- Up to 14 units every combination is simulated: the plan is exact. Above that, CP-SAT solves a simplified problem and the plan is
  marked as not proven (no gap on the card).
- Two objectives: flood exposure avoided (flood water x households nearby) and water kept in tanks (`water_security`).
- Harm is a count of households per segment. Names, parcels and single properties are never stored.

## How much does greedy lose?
200 invented cascades, 189 where a repair helps, 2-12 repair units

| Loss compared with the exact plan | Greedy | Greedy with pair seeds |
|---|---|---|
| Exact plan found | 80% of cascades | 100% |
| Median | 0.0% | 0.0% |
| 90th percentile | 7.3% | 0.0% |
| Worst | 71.0% | 0.0% |
| Average | 2.8% | 0.0% |

Plain greedy fails when two culverts block the same stream: repairing only one gains nothing, so greedy never starts. In the two-culvert
test it loses 99%. "Pair seeds" means greedy is also started from every pair of repairs; with at most 12 units that found the best plan
every time, which need not hold for larger networks. Repeat with `uv run python -m ct_flow.study`.

## Limits
- Channel sizes, storms (120 mm on average) and evaporation are assumptions marked `[VERIFY]`.
- A blocked channel counts as fully blocked.
- Flow directions from 30 m elevation data are unreliable on flat land; `recon_conf` is lower there.
- We do not claim that FLOW repairs make Water ATMs more reliable. That is a hypothesis.
