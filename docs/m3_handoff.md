# M3 handoff: what the other members need to know
M3's libraries, routes, migration and tests are in place. On 2026-12-20 they were tested on a real PostGIS database together
with branch `M1` (commit `64aad5f`): migrations, login, ledger, evidence, outbox and job discovery, with the migration fix
below. Only M2's `sample_to_vote` was a stand-in. IT-07 to IT-10 have not been run.

**Switch:** M3 routes use the database only with `CT_M3_LIVE=true`. Without it `/v1/decisions/{id}` and
`/v1/reach/reachability` still return the sample data (`X-CT-Stub: 1`) and all other M3 routes answer 503.

## Member 1 (platform)
| Needed | Exact expectation |
|---|---|
| **Please fix: core migration** | `alembic upgrade heads` fails on branch `M1`: "cannot insert multiple commands into a prepared statement". asyncpg accepts one command per `op.execute`, so split the SQL blocks at each `;` (also in `downgrade`, where some lines hold two commands) |
| Our tables | our migration runs after `m1_202612150001_core`. It adds our columns, adds `service` to the key of `coverage_cells`, widens some `varchar`/`integer` columns and gives `signal_samples`, `flow_edges` and `scenario_runs` a default `id` |
| Alembic names | a revision id may have **at most 32 characters** |
| Ledger | connected: we call `ledger_session()`. 503 while it is missing |
| Evidence | connected: we call `record_evidence(ev, session=..., principal=...)` inside our transaction, with `consent_id` in `ev.value`. Your `evidence.added` event is saved in the same transaction |
| Login | connected: staff may read; dispatchers, panchayat and district officers and admins may start decisions; anyone signed in may send signal samples. Districts are **not** checked: a user can read every district |
| Jobs | connected: `reach.reach_pipeline_job(district_id)`, `reach.calibration_job` (nightly), `reach.reachability_job` (hourly) |
| Boot test | `test_app_boot.py` demands `X-CT-Stub` on two M3 routes. Remove those two lines when `CT_M3_LIVE` becomes the default |
| Consent withdrawn | after `POST /v1/consents/{id}/revoke`, call `DELETE /v1/reach/signal-samples?consent_id=`. It answers 204, or 409 if the consent is still valid. Nobody calls it automatically yet |
| Decision hash | the ledger payload is the card **without** `ledger_ref`; the stored card then gets `ledger:<seq>` |
| Scripts | `verify_member.sh` is not executable and searches for `@m3`, which breaks with real GitHub names; `IT_*.py` files are not collected by pytest's default pattern |
| Memory | a full district (200 000 cells) needs about 9 GB in the API process |
| Shared files | both branches change `uv.lock` and `contracts/openapi/civictrack.v1.json`. Whoever merges second runs `uv lock` and `uv run python scripts/export_openapi.py` and commits both files |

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
- With `CT_M3_LIVE=true` all M3 routes need `Authorization: Bearer <token>`: 401 without it, 403 for the wrong role.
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
