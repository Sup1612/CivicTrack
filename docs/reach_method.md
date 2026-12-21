# REACH method (owner: M3)
Decision support only. Every result must be field-checked.

## From tower to probability
1. **Grid:** 100 m cells in UTM 43N, named by row and column from the UTM origin.
2. **Path loss:** Okumura-Hata below 1500 MHz, COST-231 above, open-area correction, never below free-space loss.
   Distances under 1 km, masts under 30 m and frequencies over 2000 MHz are outside the published range (`is_extrapolated`).
3. **Terrain:** worst obstacle between tower and receiver (one knife edge, ITU-R P.526), with Earth curvature.
4. **Land cover:** fixed loss per WorldCover class.
5. **Probability:** `Phi((predicted level - threshold) / 8 dB)`. Several towers combine as `1 - product(1 - p)`.

## Calibration
LightGBM corrects the physical model with yes/no field samples (and real dB readings if there are at least 30). A logistic
curve then makes the output a probability. Scores use 2 km blocks that are never split between training and testing.
Neighbouring blocks may touch, so a little leakage across a border is still possible.

| Check on one made-up district | Result | Limit |
|---|---|---|
| AUC, unseen blocks | 0.953 | at least 0.75 and circles + 0.10 |
| AUC of 3 km circles | 0.709 | |
| AUC of the physical model alone | 0.941 | |
| Calibration error (ECE) | 0.024 | at most 0.08 |

This shows that the method works. **It is not the official M3-V13 result**, which needs M2's seed-42 bundle:
`uv run python -m ct_reach.calibration evaluate --seed 42`.

## Gap map
A missing entry in a tower list never proves missing signal. A gap is `measured_gap` only with at least two field samples
of which most show no signal. Otherwise it is `unverified_gap`.

## Reporting reachability R(a)
Best cell within a 500 m walk, per channel: `R = 1 - (1-P_data)(1-P_sms)(1-P_voice)`. The channels use the same towers and are not
independent, so R is on the optimistic side. Operators without data count as no signal.

## Tower decisions
100 scenarios vary the signal model, each tower's power, height and position, whether a doubtful tower exists, and demand.
Known field beliefs replace the model. On three made-up 12 x 12 km regions with 25 candidates greedy matched the exact plan (gap 0.00%).
Measured on the development laptop at 200 000 cells, 300 candidates, 100 scenarios: 48 s for the first run
(39 s preparing, 9 s solving), **8.6 GB of memory at the peak**. Only one decision runs at a time for that reason.

## Open
- **Field test (M3-V16):** not done. Needs the pilot area and at least 30 real samples.
- All values marked `[VERIFY]` in `libs/ct_reach/config/`: costs, market shares, tower heights and power, land-cover losses.
