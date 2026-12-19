# MEMBER 3 · Spatial Intelligence & Decision Engine
**Role in one line:** you turn maps, terrain, towers, tanks and beliefs into **decisions**: where signal is missing, where reporting is impossible, which towers and repairs give the most verified benefit per rupee under budget and equity limits, and what to measure next. You own REACH, FLOW and the shared optimiser that all modules use.
Read first: `docs/02_CONTRACTS.md`, `docs/03_NAMING_AND_MERGE_RULES.md`. Project PDF sections: 4, 5, 6, 7, 8.1, 9 (REACH/FLOW rows), 13.1(2,4), 15 (go/no-go b).

---
## 1. What "done" looks like
For one pilot district: a calibrated signal-probability map, a gap map, reporting-reachability for every asset, a **Decision Card** for towers (budget slider, equity frontier, no-regret vs bet list, baselines, greedy-vs-exact gap), a FLOW-lite cascade simulator with a greedy-vs-exact result, and a VOI list that tells volunteers what to measure next. Every card is appended to the ledger and reproducible from its `data_versions`.

## 2. Priority order (so scope never bites you) 
1. **Shared engine + Decision Card** (needed by T1) → 2. **REACH** (T1) → 3. **FLOW-lite** (T2). Cut order from the project doc applies: T3 first, then FLOW reduced to a synthetic-cascade demo, then REACH calibration reduced to uncalibrated Hata + viewshed. **If you fall behind, tell the team in week 12, not week 17.**

## 3. You own (exclusive write access)
| Kind | Items |
|---|---|
| Folders | `libs/ct_engine/`, `libs/ct_reach/`, `libs/ct_flow/`, `services/api/app/domains/{reach,flow,decisions}/`, `services/api/migrations/versions/m3/` |
| Tables | `habitations, asset_context, demand_cells, towers, candidate_sites, coverage_cells, signal_samples, flow_nodes, flow_edges, decision_cards, scenario_runs` |
| Routes | `/v1/reach/*, /v1/flow/*, /v1/decisions/*`, Martin views `tiles_gap, tiles_towers, tiles_candidates, tiles_habitations, tiles_blind_spots, tiles_flow_edges` |
| Events you **produce** | `reachability.updated, decision.created, voi.tasks_proposed` |
| Events you **consume** | `belief.updated, ticket.opened, evidence.added (cell/edge kinds), volunteer_task.completed, ticket.state_changed` |
| Interfaces you implement | `Optimiser`, `VoiRanker` |
| Interfaces you call | `BeliefSampler.draw` (M2), `Ledger.append` (M1), `ct_belief.evidence_map.sample_to_vote` (M2), M1's public `record_evidence()` (for signal samples and satellite change) |
| Celery jobs | `domains/*/jobs.py`: `reach_pipeline_job`, `calibration_job` (nightly), `reachability_job`, `flow_graph_job`, `decision_job` (async runs) |

## 4. Tech stack (and why)
| Concern | Choice | Reason |
|---|---|---|
| Geospatial | **GeoPandas, Shapely 2, Rasterio, GDAL, pyproj**, WhiteboxTools (viewshed, fill pits) | standard, scriptable |
| Terrain/hydrology | **PySheds** (D8 flow, accumulation), Copernicus GLO-30 DEM, ESA WorldCover | |
| Propagation | Hata-class (Okumura-Hata/COST-231) + DEM line-of-sight + knife-edge diffraction penalty; Longley-Rice via an open tool as upgrade [VERIFY] | transparent, calibratable |
| Calibration ML | **LightGBM** (residual + classifier), spatial block CV (scikit-learn) | small data, tabular |
| Optimisation | NumPy/SciPy sparse (CSR), custom **lazy greedy**, **OR-Tools CP-SAT** (ILP), NetworkX | heuristic vs exact |
| Simulation | NumPy (+ Numba optional) deterministic water-balance | milliseconds per run |
| Tiles | **Martin** vector tiles from PostGIS views | map-first UI |
| Data catalogue | `data_versions.register()` (M1) | licences + hashes |
| Quality | mypy strict on `libs/*`, Hypothesis, coverage ≥ 80% | |

## 5. Inputs and outputs
### Inputs
| From | What | Where |
|---|---|---|
| Public data | WorldPop/GHSL, building footprints/OSM, Census village directory, GLO-30 DEM, WorldCover, OpenCelliD, Tarang Sanchar query results, DBN lists, BharatNet GP points, Sentinel-1/2 | `data/raw/` (git-ignored; fetch scripts `libs/ct_reach/scripts/fetch_*.py`) — **check every licence** (`docs/data_licences.md`) |
| M1 | `assets` (+ class, geom, source_ref), `evidence` (signal/culvert), `consents`, `Ledger`, `volunteer_task.completed` | tables, Protocol, stream |
| M2 | `belief_states` + `BeliefSampler.draw`; `/v1/risk/preventive-candidates`; synthetic bundle v1/v2 (towers, truth coverage, flow graph) | table, Protocol, route, files |
| M4 | `POST /v1/reach/signal-samples` (`SignalSampleIn`), `POST /v1/decisions` (`DecisionRequest`) | HTTP |
### Outputs
| To | What | Where |
|---|---|---|
| M1 | `asset_context` rows (`pop_served`, `reporting_reachability`, `best_fallback_channel`, `nearest_signal_spot`), `reachability.updated`, `voi.tasks_proposed`, `decision.created` | table, stream |
| M2 | cell/edge priors (`coverage_cells.p_model`, `flow_edges.recon_conf`), satellite-change evidence (through `record_evidence`) | tables |
| M4 | `ReachabilityItem[]`, gap-map tiles, towers/candidates GeoJSON, flow graph, `DecisionCard`, VOI tasks, equity frontier data | HTTP + tiles |
| Everyone | the **Decision Card** format and baseline numbers for the paper | `contracts` models |

## 6. Detailed specification
### 6.A Shared decision engine (`libs/ct_engine`)
**Formulation** (identical for every module):
```
ground set A : candidates (tower_site | culvert_bundle | preventive_visit)       -> contracts.Candidate
scenarios Z  : n_scenarios sampled worlds (belief draws, propagation draws, rainfall, demand, failures)
benefit(S,z) : module plug-in
maximise  E_z[benefit(S,z)] - rho * CVaR_z[-benefit(S,z)]                         # rho=0 default, risk-averse option
subject to cost(S) <= B, |S| <= K, harm(S) <= H, equity(S) >= e_min, spacing(S) >= s_min
```
| Case | Method | Notes |
|---|---|---|
| Tower coverage, preventive visits | **lazy cost-benefit greedy** + partial enumeration (seed sets of size ≤ 2) + compare with best single candidate | submodular ⇒ constant-factor guarantee |
| Cascade repairs | **bundle enumeration → exact**: full subset enumeration for sub-networks with ≤ 14 blocked edges (2¹⁴ simulator runs), **CP-SAT** on bundle-additive surrogate for larger; greedy only as baseline | complementarities break greedy |
| Two knapsacks (cost + displaced households) | density-ordered greedy with feasibility repair + CP-SAT check | |
| Equity | weighted objective `w_g = pop·(1+λ·deprivation)+Σcrit` + minimum-benefit share per block; sweep λ ∈ {0, 0.5, 1, 2} → **Pareto frontier** | publish the trade-off |
- **Fast marginal gain for coverage:** with noisy-OR union `C_g(S) = 1 − Π(1−p_gj)`, `gain(j|S) = Σ_g w_g · (1 − C_g(S)) · p_gj`. Keep vector `u_g = 1 − C_g(S)` and CSR matrix `P` (cells × candidates, drop p < 0.05). Update `u ← u ⊙ (1 − P[:,j])`. This makes 300 candidates × 200 000 cells × 100 scenarios feasible.
- **Decision Card** (`ct_engine/decision_card.py` → `contracts.DecisionCard`): actions with `expected_gain`, `p10_gain`, `selection_frequency`, `classification` (no_regret ≥ 0.80, bet 0.20–0.80, marginal < 0.20); totals; `equity_by_block` (share of benefit per block); `evidence_confidence` (benefit-weighted mean of `1 − (ci_high−ci_low)` of the beliefs involved); **baselines** computed on the *same scenarios* (`random, largest_first, nearest_first, centrality, catchment_rank, village_count, exact_ilp`); `greedy_vs_exact_gap`; `data_versions`; `ledger_ref` from `Ledger.append("decision_card", id, card)`; persisted in `decision_cards`.
- **Async runs:** `POST /v1/decisions` returns `202 {decision_id, status:"running"}`; `GET /v1/decisions/{id}` returns `202` until ready then `200 DecisionCard`. Budget-slider re-solves (`POST /v1/decisions/{id}/rerun?budget_inr=`) reuse cached scenario matrices (key = data hash + seed): **target ≤ 5 s**; cold run ≤ 60 s on the pilot district.
- **Value of information (`voi.py`):** `f` = selection frequency; `uncertainty = 4f(1−f)` (max at 0.5); `value_score = uncertainty / verification_cost_inr`. Tasks: `signal_check` (cell/habitation), `culvert_photo` (edge), `asset_recheck`. **No closure audits** (those are M2's uniform-random sampler; targeted audits bias the certificate). Publish `voi.tasks_proposed` with `VerificationTask[]`.
- **Preventive visits plug-in:** consume M2's candidates; scenario benefit = Bernoulli(`risk_30d`) failure × `expected_downtime_days_if_fail` × `pop_served` weight (additive ⇒ greedy is near-optimal; verify).
### 6.B REACH (`libs/ct_reach`)
1. **Demand layer.** 100 m grid in EPSG:32643 (`cell_id = r<row>c<col>`). `w_g = pop_g·(1+λ·deprivation_g) + Σ_{f∈g} crit_f` with `crit_f` for Water ATMs (×(1+μ·[R(a)<τ]) so towers that close **blind spots** score higher), schools, PHCs (weights in `config/criticality.yaml`). Populations from WorldPop/GHSL; habitations = DBSCAN (150 m) of building footprints when no official layer; `deprivation_idx` from Census-based composite [VERIFY] (synthetic: from bundle). Tables `habitations`, `demand_cells`.
2. **Supply layer.** Merge OpenCelliD (CC BY-SA 4.0, **derived public datasets must carry the same licence**), Tarang Sanchar query results (no bulk download found [VERIFY]), DBN scheme lists, field survey, and sites inferred from signal measurements (weighted centroid). Dedupe within 100 m per operator; `conf` per tower from agreement count and source quality; keep `source`. **Never declare "village X has no coverage" from tower lists alone.**
3. **Propagation model.** Okumura-Hata rural/open, COST-231 Hata above 1500 MHz [VERIFY validity ranges: 150–1500 MHz, 1–20 km, hb 30–200 m, hm 1–10 m]; viewshed (line of sight) on GLO-30; knife-edge diffraction penalty (Deygout single-edge) for NLOS; clutter loss by WorldCover class (`config/clutter.yaml`); link budget → predicted RSRP; `P(signal) = Φ((RSRP − threshold)/σ)` with shadow-fading σ = 8 dB. Tower heights/powers by class when unknown (config, **assumptions flagged**).
4. **Calibration.** LightGBM on residual (measured − predicted) with features: distance, tower–receiver elevation difference, LoS flag, clutter class, tower class, operator, tech. Proxy-only samples (`bars_reported`, `rtt_ms`, `effective_type`; PWA cannot read RSRP) are converted to a signal label via M2's `sample_to_vote` and fitted with a logistic head on predicted P. **Spatially blocked CV (2 km blocks)** to prevent leakage. Output `coverage_cells(cell_id, operator, p_model, p_calibrated, updated_at)`. Metrics: hold-out AUC, RMSE (dB, native samples only), reliability diagram; baselines: **fixed-radius circles** (OpenCelliD style) and Hata without terrain.
5. **Gap map.** Cells with `p_calibrated < τ` (0.5) weighted by `w_g`; per-habitation and per-facility reachability; vector tiles via Martin views at several zoom aggregations (`tiles_gap` aggregates 100 m → 500 m → 2 km).
6. **Candidate sites.** Government land/buildings (facility registry), DEM prominence peaks (≥ 20 m) near gap clusters, existing sites for upgrade/co-location; filters: ≥ s_min spacing, not water/forest, slope < 15°. **Cost** = capex + backhaul (distance to BharatNet GP/fibre or microwave LoS hop) + power (grid distance vs solar). All unit costs live in `config/costs.yaml` and are **placeholders marked `# [VERIFY]`** until you have operator/DBN estimates; never present them as facts.
7. **Objective and siting.** `C_g(S) = 1 − Π_{j∈E∪S}(1−p_gj)`; `F(S) = Σ_g w_g (C_g(S) − C_g(E))`; maximise F s.t. `Σcost ≤ B`, `|S| ≤ K`, spacing ≥ s_min. F is monotone submodular ⇒ lazy greedy + partial enumeration has a constant-factor guarantee. **Exact check**: CP-SAT with coverage thresholded at p ≥ 0.5 on sub-regions; report the gap. **Variants:** `people_and_facilities` (default) vs `village_count` (one binary unit per village) to show the two objectives pick *different* towers (one-slide insight).
8. **Robust siting.** 100 scenarios: propagation exponent/σ draws, tower height uncertainty, position error (≤ 300 m for low-`conf` towers), demand ±10% lognormal, cell beliefs from `BeliefSampler`. Report selection frequency, `no_regret` / `bet`, p10 benefit, CVaR when ρ>0.
9. **Reporting reachability `R(a)`** (the CARE coupling). For each asset: cells within 500 m walk; per channel probabilities `P_data` (≥3G), `P_voice`, `P_sms` (≥2G) from `coverage_cells` mixed over operators by market share (`config/operators.yaml`); `R = 1 − Π_ch (1 − P_ch)`; `below_threshold = R < 0.5`; `best_fallback_channel` = argmax of {sms, ivr, qr_pwa (offline queue)}; `nearest_signal_spot` = nearest cell centroid (prefer public places) with `P ≥ 0.8` + distance. Also `pop_served` = population within 1 000 m of the asset. Write `asset_context`, publish `reachability.updated`. Route `GET /v1/reach/reachability` returns `ReachabilityItem[]`.
10. **Signal-sample ingestion** `POST /v1/reach/signal-samples` (`SignalSampleIn`): auth (device token), **consent required** (`consents` table, M1), idempotent on `client_event_id`, store in `signal_samples`, then call M1's public `record_evidence()` so M2 sees it as `evidence(kind=signal_sample, cell_id=…)`. Coarsen stored time to 15 min and location to ≤ 50 m (privacy).
11. **Stretch (T3):** coverage claim audit using M2's `certificate()` on "declared covered but fails check"; operator-level results never published without permission.
### 6.C FLOW-lite (`libs/ct_flow`, T2)
1. **Graph reconstruction:** PySheds D8 (fill pits, accumulation threshold) on GLO-30; tanks from OSM (`water=reservoir|pond`, tank tags) + surface-water occurrence [VERIFY]; culverts from road × stream intersections (OSM); nodes `tank|junction|culvert` (`flow_nodes`), edges with `capacity_q` (Manning's with assumed section, flagged), `recon_conf`.
2. **Blockage belief:** Sentinel-2 change within a 30 m channel buffer → `satellite_change` evidence for the edge; volunteer photos via M4 task UI; the same belief engine (M2) gives `p_good` per edge (`blocked = 1 − p_good`). You never build a second belief engine.
3. **Simulator (build first, GNN later or never):** per node `S(t+1) = S(t) + inflow − evap − draw − spill`; runoff by SCS-CN from rainfall scenario; spill routed down edges capped by `Q_max·(1 − blockage)`; any excess becomes **flood exposure** at the node (× exposed households from footprints in the channel buffer; aggregate counts only). Mass balance must close to 1e-6. Validate a shortlist against 1D HEC-RAS/SWMM [VERIFY].
4. **Two objectives:** (a) flood-exposure reduction downstream, (b) water-security gain = retained storage + recharge proxy near supply assets; report Pareto.
5. **Optimisation:** bundles = minimal sets of blocked edges that must be repaired together along a downstream path; **displacement cap** `harm(S) ≤ H` (aggregate counts, edge-level only, never named properties). Exact vs greedy gap on synthetic cascades is a headline result; baselines: random, largest-encroachment-first, catchment-area rank, betweenness centrality, exact.
6. Do **not** claim FLOW→Water-ATM reliability link; it is a hypothesis (project doc 13.1(2)). Expose `source_ref` joins only.

## 7. Folder structure you create/maintain
```
libs/ct_engine/src/ct_engine/{optimiser,coverage_plugin,preventive_plugin,cascade_plugin,scenarios,equity,decision_card,baselines,voi,cache}.py
libs/ct_reach/src/ct_reach/{grid,demand,towers,propagation,viewshed,calibration,candidates,costs,reachability,signal_label}.py
libs/ct_reach/scripts/fetch_{worldpop,dem,worldcover,opencellid,osm}.py     libs/ct_reach/config/{criticality,clutter,costs,operators}.yaml
libs/ct_flow/src/ct_flow/{graph,crossings,blockage,rainfall,simulator,bundles,optimise}.py
services/api/app/domains/reach/{router,schemas,models,repository,service,consumer,jobs}.py   (+ flow/, decisions/)
services/api/migrations/versions/m3/m3_<ts>_<slug>.py     docs/{data_licences.md,pilot_site.md,reach_method.md,flow_method.md}
tests/integration/IT_07_offline_signal.py IT_08_reachability_qr.py IT_09_decision_evidence_pack.py IT_10_voi_loop.py
```
## 8. Week plan
| Weeks | Deliver | Exit check |
|---|---|---|
| S0 | pick **pilot taluk** (tanks + Water ATMs + gaps; with faculty), data audit + licences, fetch scripts, Hata unit tests | `docs/pilot_site.md`, `docs/data_licences.md` |
| 3–6 | `ct_engine` core: lazy greedy, scenario machinery, Decision Card with baselines (on synthetic), grid + demand layer | M3-V01…V08 |
| 7–10 | propagation + viewshed, supply merge, calibration with synthetic truth, `asset_context` seed values (**H5 early version**) | M3-V09…V16 |
| 9–14 | gap map + tiles, candidates + costs, siting objective, exact check, robustness, reachability real, signal-sample route, VOI | M3-V17…V26, **H7** |
| 13–17 | FLOW-lite: graph, simulator, bundles, greedy-vs-exact; unified Decision Card across modules | M3-V27…V31 |
| 15–18 | pilot calibration with real samples (30+ field samples), final baselines | Gate C |
| 18–20 | paper figures, benchmark tables | Gate D |

## 9. Testing strategy
- **Property tests (Hypothesis):** `F` monotone and submodular on random instances (check `F(A+j)−F(A) ≥ F(B+j)−F(B)` for `A⊂B`); lazy greedy ≡ naive greedy; solutions respect budget/spacing/harm; scenario results deterministic per seed; sparse gain formula equals brute-force `C_g` difference.
- **Exact vs heuristic:** small random instances (≤ 25 candidates) where CP-SAT is exact: greedy/exact ≥ 0.9 typical; log the distribution.
- **Propagation:** monotonic in distance, antenna height; known-value spot checks against published Hata tables [VERIFY].
- **Calibration:** blocked-CV AUC > circles baseline on synthetic truth (`signal_truth.tif`).
- **Simulator:** mass balance on random graphs; no flow through an edge at capacity zero; series-bottleneck test: clearing one culvert alone yields zero benefit when downstream culvert is blocked.
- **Performance:** cold decision ≤ 60 s, rerun ≤ 5 s at 200k cells × 300 candidates × 100 scenarios (`tests/perf`).

## 10. ✅ Verification checklist (automated via `./scripts/verify_member.sh m3`; manual items ✋)
| ID | Check | How to verify | Pass |
|---|---|---|---|
| M3-V01 | Greedy spec test | `pytest libs/ct_engine -k spec_greedy` | passes (xfail removed) |
| M3-V02 | Submodularity & monotonicity | `pytest -k submodular` (≥ 300 examples) | green |
| M3-V03 | Lazy ≡ naive | `pytest -k lazy_equals_naive` | identical selections |
| M3-V04 | Sparse gain formula | `pytest -k gain_formula` | equals brute force within 1e-9 |
| M3-V05 | Constraints | budget, K, spacing, harm cap property tests | never violated |
| M3-V06 | Scenario determinism | same seed twice | identical card JSON (except ids/timestamps) |
| M3-V07 | Decision Card contract | `POST /v1/decisions` on seed-42 | validates as `DecisionCard`; all baselines present |
| M3-V08 | Ledger link | card `ledger_ref` | `Ledger.verify_chain` true; payload hash matches stored card |
| M3-V09 | Propagation tests | `pytest libs/ct_reach -k propagation` | monotone distance/height; spot values [VERIFY] ok |
| M3-V10 | Viewshed | known synthetic ridge between tower and point | NLOS ⇒ extra loss > 10 dB |
| M3-V11 | Supply merge | 3 overlapping sources | 1 tower, `conf` higher than single-source |
| M3-V12 | No claim from tower lists | gap map for cell with zero towers but measured signal | marked "unverified gap" not "no coverage" in API field `evidence_status` |
| M3-V13 | Calibration vs baselines | `python -m ct_reach.calibration evaluate --seed 42` | **AUC ≥ circles + 0.10 and ≥ 0.75** (go/no-go b; tune after first real data) |
| M3-V14 | Spatial CV | check no train/test leakage unit test | blocks disjoint ≥ 2 km |
| M3-V15 | Calibration curve | reliability diagram | ECE ≤ 0.08 |
| M3-V16 | ✋ Field feasibility test | compute map for 1 taluk, compare 30 real signal samples | report AUC/RMSE in `docs/reach_method.md` (project checklist 15.7b) |
| M3-V17 | Reachability | run `reachability_job` on seed | every asset has R, fallback, nearest spot; `reachability.updated` emitted |
| M3-V18 | QR coupling | IT-08 | sticker shows nearest signal spot for blind-spot asset |
| M3-V19 | Signal-sample route | POST without consent / duplicate `client_event_id` | 403 / single row |
| M3-V20 | Privacy of samples | stored sample | time ≤ 15-min bucket, location rounded ≤ 50 m, no user id |
| M3-V21 | Tiles | `curl tiles:3000/tiles_gap/8/…` and in M4 map | tiles ≤ 300 ms, correct attributes |
| M3-V22 | Siting vs exact | CP-SAT on 3 sub-regions | gap reported; greedy ≥ 90% of exact (log if not) |
| M3-V23 | Objective variants | run `village_count` vs `people_and_facilities` | selected sets differ; demo slide data exported |
| M3-V24 | Equity frontier | λ ∈ {0,0.5,1,2} | monotone trade-off curve in card; min-benefit constraint honoured |
| M3-V25 | Robustness | 100 scenarios | selection frequencies in card; ≥ 1 no-regret and ≥ 1 bet classified correctly by thresholds |
| M3-V26 | VOI | run VOI on a card | tasks sorted by `uncertainty/cost`; **no `closure_audit`**; `voi.tasks_proposed` emitted; IT-10 improves certainty |
| M3-V27 | Performance | `pytest tests/perf` | cold ≤ 60 s, rerun ≤ 5 s |
| M3-V28 | Simulator mass balance | property test on random cascades | |Δ| < 1e-6 |
| M3-V29 | Series bottleneck | synthetic chain test | greedy < exact; gap logged |
| M3-V30 | Bundles + harm cap | cascade card with H set | harm ≤ H; aggregate counts only (no names/parcels) |
| M3-V31 | Greedy-vs-exact on cascades | run 200 synthetic cascades | gap distribution table in `docs/flow_method.md` |
| M3-V32 | ✋ Data licences | `docs/data_licences.md` lists every dataset, licence, version, hash | reviewed by M1 (`data_versions` rows exist) |
| M3-V33 | Contract compliance | all routes return contract models; stubs gone | `X-CT-Stub` absent |
| M3-V34 | ✋ Honest framing | UI/API text says "decision support; field-check" | present on every card (`disclaimer`) |
| M3-V35 | Typing/coverage | `mypy --strict libs/ct_engine libs/ct_reach libs/ct_flow`; coverage ≥ 80% | pass |

## 11. Merge-conflict notes
- You never write M1/M2 tables. Your reads of `evidence`, `belief_states`, `assets` are `SELECT` only.
- `DecisionCard` shape is a shared contract. Add fields only additively via a contract PR; M4 renders it.
- Config YAML in `ct_reach/config/` and the cost placeholders are yours; document changes in the PR because they alter card numbers.
- Big raster/data files stay out of git (`data/raw/` ignored). Share via `scripts/fetch_*.py` + hashes in `data_versions`.
- Martin views: names `tiles_*` only; don't rename (M4 hard-codes source ids).

## 12. Your moment in the 2-minute demo
1:15 coverage map: red cells = "where no one can report", list of N Water ATMs invisible to the platform · 1:30 budget slider → Decision Card with baselines and no-regret list · 1:50 toggle village-count objective → different towers.

## 13. Risks
| Risk | Mitigation |
|---|---|
| Breadth (REACH + FLOW + engine) | priority order §2; FLOW lowest; engine written once |
| Tower data incomplete/biased | confidence per tower; calibrate with measurements; "unverified gap" labelling |
| Propagation error | probabilities + scenarios + no-regret/bet lists; recommendations are *prioritisation for field measurement* |
| Compute time | sparse matrices, cache, coarse scenario draws, district tiling |
| Unit costs unknown | placeholders marked [VERIFY]; sensitivity shown via scenarios |

## 14. Reviewer's shortcut (30 minutes for a teammate)
`pytest libs/ct_engine libs/ct_reach -q` → `POST /v1/decisions` for towers on seed-42, poll until ready → open the card: check baselines, no-regret list, `greedy_vs_exact_gap` → move budget (rerun ≤ 5 s) → toggle `objective_variant=village_count` and compare selected sets → verify the card's ledger entry with M1's `verify_pack.py`.
