# M3 handoff: what the other members need to know
M3's libraries, routes, migration and tests are in place. The API was tested on a real PostGIS database with stand-ins for the
M1 and M2 parts listed below. IT-07 to IT-10 have not been run.

**Switch:** M3 routes use the database only with `CT_M3_LIVE=true`. Without it `/v1/decisions/{id}` and
`/v1/reach/reachability` still return the sample data (`X-CT-Stub: 1`) and all other M3 routes answer 503.

## Member 1 (platform)
| Needed | Exact expectation |
|---|---|
| Core migration | revision `m1_202612150001_core`, with `assets(id uuid, geom Point 4326)` and `consents(id uuid, purpose, revoked_at)`; also M2's `belief_states`. Our migration adds missing M3 tables and columns by itself. Existing primary keys must match: `cell_id`, `asset_id`, `decision_id`, `id`, and `(cell_id, operator, service)` for `coverage_cells` |
| Alembic names | a revision id may have **at most 32 characters** |
| Ledger | call `app.domains.reach.platform.set_ledger(...)` at start-up. `POST /v1/decisions` answers 503 until then |
| Evidence | `record_evidence(EvidenceIn)` in `app/domains/channels/ingest.py`, safe to repeat with the same `client_event_id` |
| Login | M3 routes have **no login check yet**. Do not expose them publicly before your role and device checks exist |
| Jobs | load `domains/*/jobs.py`; ours has `BEAT_SCHEDULE` (nightly calibration, hourly reachability) |
| Boot test | `test_app_boot.py` demands `X-CT-Stub` on two M3 routes. Remove those two lines when `CT_M3_LIVE` becomes the default |
| Consent withdrawn | call `app.domains.reach.repository.forget_consent(db, consent_id)`; a route needs a contract entry first |
| Decision hash | the ledger payload is the card **without** `ledger_ref`; the stored card then gets `ledger:<seq>` |
| Scripts | `verify_member.sh` is not executable and searches for `@m3`, which breaks with real GitHub names; `IT_*.py` files are not collected by pytest's default pattern |
| Memory | a full district (200 000 cells) needs about 9 GB in the API process |
| Shared files | `uv.lock` now includes scikit-learn (with joblib and threadpoolctl) for `ct_reach` |

## Member 2 (belief)
| Needed | Exact expectation |
|---|---|
| `ct_belief.sampling.draw(beliefs, n, seed)` | bool array of shape `(n, len(beliefs))`, True = good, same seed = same result. Needed for cascades and whenever cells have beliefs |
| `ct_belief.evidence_map.sample_to_vote(sample)` | `SignalSampleIn` -> `Vote`. Signal samples answer 503 until then |
| `belief_states` | cells: `object_kind='cell'`, `object_id='r<row>c<col>'`; channels: `'edge'` and the edge UUID. Update `updated_at` on every change, because our cache depends on it |
| Synthetic bundle seed 42 | `towers.geojson` and `signal_truth.tif` (chance of signal, 0 to 1) for the official check M3-V13 |
| Preventive candidates | payload `risk_30d` (0 to 1) and `expected_downtime_days_if_fail`. The engine is ready, but the API answers 501 until we agree how it reads them |

## Member 4 (web and app)
- `POST /v1/decisions` -> 202 `{decision_id, status}`. Poll `GET /v1/decisions/{id}`: 202 = running, 200 = card, **422 = failed, with the reason in `detail`**.
- Budget slider: `POST /v1/decisions/{id}/rerun?budget_inr=` returns a **new** `decision_id`.
- `objective_variant`: `people_and_facilities` or `village_count` for towers; `people_and_facilities` or `water_security` for cascades.
- `greedy_vs_exact_gap` can be null, and then the baseline `exact_ilp` is missing. Show "not proven", not 0%.
- Always show `disclaimer`. Say "unverified gap", never "no coverage". Tower costs are placeholders.
- `POST /v1/reach/signal-samples`: 201 stored, 200 duplicate, 403 no valid consent. Offline retries with the same `client_event_id` are safe.
- `GET /v1/reach/{gap-map,towers,candidates,habitations}?district_id=` return GeoJSON. `GET /v1/decisions/voi/tasks?district_id=` lists the next checks.
- Tiles: `tiles_gap` (a function that merges cells when zoomed out), `tiles_towers`, `tiles_candidates`, `tiles_habitations`, `tiles_blind_spots`, `tiles_flow_edges`.
- `GET /v1/flow/graph?district_id=`, `GET /v1/flow/edges/{id}`, `POST /v1/flow/simulate`.

## Everyone: please decide
1. Pilot taluk (`docs/pilot_site.md`). Without it there is no real map, and nothing yet loads real maps into the M3 tables.
2. Add shared contract models for the gap map, flow graph, equity frontier and failed runs. Ours are local for now.
3. Our definitions: CVaR looks at the worst 10% of scenarios. `selection_frequency` is the share of scenarios in which a candidate would be chosen if that
   scenario were certain. A preventive visit is assumed to prevent the failure completely.
4. Real values for everything marked `[VERIFY]`: costs, market shares, tower heights, storms.
