# 02 · Integration Contracts (the single source of truth for "who gives what to whom")

> Machine-readable twin of this file: `contracts/python/civictrack_contracts/` (enums, models, events, interfaces, fakes) + `contracts/fixtures/*.json`.
> If this document and the code disagree, **the code wins** and this file gets fixed in the same PR.

## 1. Principles
1. **One owner per thing.** Every table, route, event, library, folder and enum value has exactly one owner (M1–M4). Others *read* via API/event/Protocol; they never write.
2. **Pure libraries, thin adapters.** `libs/ct_*` are pure Python (no DB, no HTTP, no globals). They are wired to the world by adapters inside `services/api/app/domains/<domain>/` owned by the same member.
3. **Fake first.** Every cross-member call has a fake (`civictrack_contracts.fakes`) or a fixture-backed stub route (`X-CT-Stub: 1`). Nobody waits for a teammate.
4. **Contracts are frozen early.** Contract v0.1 freeze = end of Sprint 0 (first 3 working days). After freeze, changes go through §9.
5. **Ground truth never leaks.** Any field prefixed `truth_` (synthetic data) may be read only by evaluation code under `libs/ct_synth/` and `tests/`. CI greps for violations (see M2 checklist).

## 2. Identifiers and units (non-negotiable)
| Topic | Rule |
|---|---|
| IDs | UUID (v7 preferred) as string. Exception: `cell_id` = `"<z>/<x>/<y>"`-style string defined by M3 (100 m grid in EPSG:32643 → `r<row>c<col>`), `block_id`/`panchayat_id`/`district_id` = stable slugs from LGD-style codes, lowercase-kebab |
| Coordinates | Storage + wire: EPSG:4326, **lon, lat** order. Metric work: EPSG:32643 (UTM 43N) for Karnataka pilots (re-check zone per district) |
| Time | UTC ISO-8601 with `Z`. Fields: `*_at` for instants, `t` for observation time, `*_h` hours |
| Distance / area | meters `*_m`, square meters `*_m2`. **Never km** in code (the PDF's `km` formulas use `d0` in meters here) |
| Money | integer rupees `*_inr` |
| Probability | float in [0,1], prefix `p_` (`p_good`, `p_claim`). Log-odds named `log_odds` |
| Confidence | 95% interval as `ci_low`/`ci_high` |
| Strings | enums are lowercase_snake except `TicketState`, `FaultCode` (UPPER_SNAKE) – exactly as in `enums.py` |

## 3. Database table ownership (writes only by owner)
All tables in one PostgreSQL/PostGIS database, schema `public`. Others may `SELECT`.

| Owner | Tables |
|---|---|
| **M1** | `districts, blocks, panchayats, users, devices, consents, assets, technicians, raters, tickets, ticket_events, assignments, evidence, media_objects, channel_messages, volunteer_tasks, ledger_entries, data_versions, evidence_packs, idempotency_keys` |
| **M2** | `belief_states, rater_reliability, solicitations, audits, audit_certificates, technician_scores, asset_hazards` |
| **M3** | `habitations, asset_context, demand_cells, towers, candidate_sites, coverage_cells, signal_samples, flow_nodes, flow_edges, decision_cards, scenario_runs` |
| **M4** | *(none – no server-side tables. Client state only)* |

Key columns that cross boundaries:
- `evidence(id, kind, ticket_id|asset_id|edge_id|cell_id, rater_id, channel, geom, gps_accuracy_m, t, vote, value jsonb, integrity_weight, flags text[], cluster_key, client_event_id UNIQUE, hash, received_at)` – **M1 writes**, M2/M3 read.
- `belief_states(object_kind, object_id, p_good, ci_low, ci_high, n_effective_votes, updated_at, ledger_ref)` PK `(object_kind, object_id)` – **M2 writes**.
- `asset_context(asset_id PK, pop_served, deprivation_idx, reporting_reachability, best_fallback_channel, nearest_signal_spot geom, nearest_signal_spot_distance_m, updated_at)` – **M3 writes**, M1 reads for priority + QR stickers.
- `decision_cards(decision_id PK, module, problem, request jsonb, card jsonb, ledger_entry_seq, created_at)` – M3 writes; `ledger_entry_seq` comes from M1's `ledger.append()`.
- `ledger_entries(seq PK, kind, ref_id, payload_bytes bytea, payload_hash, prev_hash, hash, created_at)` – M1 only; append via `Ledger` Protocol.
- `audits(audit_id PK, ticket_id, stratum, audit_kind, population, sampled_at, audited_at, auditor_id, still_broken)` – M2 writes sampling rows; M1 updates **nothing** here: M1 posts the auditor's result to `POST /v1/audits/{id}/result` (M2 route) – see §4.
- `verification_decisions(ticket_id PK, action, p_good, n_effective_votes, decided_at)` – M2's latest decision per ticket; supports idempotent event publication.
- `audit_sample_runs(run_id PK, seed, fraction, as_of, n_pool, n_selected, ledger_ref)` – M2's reproducible audit-sampling record. `audit_certificates` and `audit_sample_runs` are additive M2 tables alongside the ownership list above.
- M2 reads M1 `tickets` fields `paused_h`, `parts_wait_h`, `distance_m`, and `delay_hours` for technician scoring and delay-cause reporting. These are additive M1 columns; M2 never writes them.
- Signal-check evidence is represented in M1's shared `evidence` table and must carry `value.signal_ok` (boolean) for the verification vote mapping; signal samples without that value are not interpreted as positive evidence.
- `volunteer_tasks(id, kind, target_kind, target_id, geom, value_score, cost_est_inr, created_by_decision_id, status, assigned_to, completed_at)` – M1 writes (creates from M3 `voi.tasks_proposed` + from M2 `audit.sampled` as `closure_audit`).

**Migrations**: per-member Alembic branch. `services/api/migrations/versions/m<N>/m<N>_<YYYYMMDDHHMM>_<slug>.py`, `branch_labels=("m<N>",)`. M2 and M3 base revisions `depends_on = "m1_202612150001_core"` (M1 ships it in Sprint 0 with tables above as empty DDL so everyone can reference foreign keys). Apply with `alembic upgrade heads`. Never edit a merged migration – add a new one.

## 4. REST route ownership (`/v1/...`)
| Prefix / route | Owner | Notes |
|---|---|---|
| `GET /healthz`, `/v1/auth/*`, `/v1/me` | M1 | JWT, roles from `Role` enum |
| `/v1/assets`, `/v1/assets/{id}`, `/v1/assets/{id}/passport`, `/v1/qr/{asset_id}.pdf` | M1 | Passport composes M2 stats via library call |
| `/v1/tickets`, `/v1/tickets/{id}`, `/v1/tickets/{id}/events`, `/v1/tickets/{id}/claim-fixed`, `/v1/tickets/{id}/delay-cause` | M1 | `TicketOut` |
| `POST /v1/ingest/report`, `POST /v1/ingest/confirmation` | M1 | Body `EvidenceIn`; idempotent on `client_event_id` |
| `/v1/channels/sms/webhook`, `/v1/channels/ivr/webhook` | M1 | Vendor-neutral adapters |
| `/v1/dispatch/queue`, `/v1/dispatch/run` | M1 | Technician work queue + manual re-solve |
| `/v1/panchayats/{id}/dashboard`, `/v1/districts/{id}/summary` | M1 | MTTR, downtime %, SLA, delay-cause mix *(mix value from M2 `/v1/scores`)* |
| `/v1/ledger/*`, `/v1/evidence-packs/*` | M1 | list, verify, export zip |
| `/v1/tasks` (volunteer tasks), `/v1/media/*` | M1 | |
| `GET /v1/stream` (SSE live events for M4) | M1 | Forwards a whitelist of events |
| `/v1/belief/{object_kind}/{object_id}`, `/v1/belief/batch` | M2 | `BeliefState` |
| `/v1/verification/{ticket_id}` | M2 | posterior history, effective votes, pending solicitations |
| `/v1/audits/certificate?scope=&population=`, `/v1/audits`, `POST /v1/audits/{id}/result` | M2 | `AuditCertificate`; only `random` audits counted |
| `/v1/scores/technicians/{id}`, `/v1/scores/panchayats/{id}/delay-cause-mix` | M2 | |
| `/v1/risk/assets` (failure-risk ranking), `/v1/risk/preventive-candidates` | M2 | feeds M3 preventive plug-in |
| `/v1/reach/reachability?district_id=`, `/v1/reach/gap-map`, `/v1/reach/towers`, `/v1/reach/candidates`, `POST /v1/reach/signal-samples`, `/v1/reach/habitations` | M3 | `ReachabilityItem`, `SignalSampleIn` |
| `/v1/flow/graph`, `/v1/flow/simulate`, `/v1/flow/edges/{id}` | M3 | |
| `POST /v1/decisions` (async: `202 {decision_id,status}`), `GET /v1/decisions/{id}` (`202` until ready, then `200 DecisionCard`), `POST /v1/decisions/{id}/rerun`, `GET /v1/decisions/voi/tasks` | M3 | `DecisionRequest` → `DecisionCard` |
| Vector tiles `http://tiles:3000/<view>` (Martin) | M3 (views `tiles_*`) + M1 (`tiles_assets`) | |
| Next.js BFF `/api/*` inside `apps/web` | M4 | cookie ↔ bearer exchange only; no business logic |

## 5. Events (Redis Stream `ct.events`)
Source of truth: `contracts/python/civictrack_contracts/events.py::EVENT_CONTRACT`. Mirror:

| Event | Producer → Consumers | Required payload keys |
|---|---|---|
| `report.received` | M1 → M2, M3 | evidence_id, asset_id, channel |
| `evidence.added` | M1 → M2, M3 | evidence_id, kind, target_kind, target_id |
| `ticket.opened` | M1 → M3 | ticket_id, asset_id |
| `ticket.state_changed` | M1 → M2, M3 | ticket_id, from_state, to_state |
| `ticket.claimed_fixed` | M1 → M2 | ticket_id, asset_id, technician_id, window_ends_at |
| `ticket.reassigned` | M1 → — | ticket_id, from_technician_id, to_technician_id |
| `verification.decided` | M2 → M1 | ticket_id, action, p_good, n_effective_votes |
| `solicitation.ranked` | M2 → M1 | ticket_id, targets |
| `belief.updated` | M2 → M3 | object_kind, object_id, p_good |
| `audit.sampled` | M2 → M1 | audit_id, ticket_id, stratum |
| `audit.recorded` | M1 → M2 | audit_id, ticket_id, still_broken |
| `certificate.published` | M2 → M1 | scope, upper_bound, n_audits, ledger_ref |
| `reachability.updated` | M3 → M1 | asset_ids |
| `decision.created` | M3 → M1 | decision_id, module, ledger_ref |
| `voi.tasks_proposed` | M3 → M1 | decision_id, tasks |
| `volunteer_task.completed` | M1 → M2, M3 | task_id, kind, target_kind, target_id |

Delivery: at-least-once → **every handler must be idempotent** (dedupe on `event_id`). Ordering is per target; do not assume global order.

### The verification loop (most important flow)
```
Technician taps "fixed" ──► M1 state=CLAIMED_FIXED ─► state=VERIFYING, publishes ticket.claimed_fixed
   M2 consumer: computes SolicitationTargets ─► publishes solicitation.ranked
   M1 consumer: sends IVR callback / SMS / PWA task / water-mitra volunteer_task to each target
Citizen votes ──► M1 POST /ingest/confirmation ─► evidence row ─► publishes evidence.added
   M2 consumer: loads votes+reliability ─► ct_belief.verification.evaluate() ─► writes belief_states, publishes verification.decided
   M1 consumer: applies transition  close_verified→VERIFIED_CLOSED | reopen_escalate→REOPENED(+1 level, clock NOT reset) | request_more→stay
Window expires (M1 timer) with no decision ─► M1 sets UNVERIFIED_CLOSED ─► M2 adds to audit pool
```

**Rule on cross-owner writes:** you may *call* another owner's documented public service function (e.g. M1's `record_evidence()` in `domains/channels/ingest.py`), but never write their tables directly.

## 6. Python call interfaces
Defined in `civictrack_contracts/interfaces.py`: `VerificationEngine`, `BeliefSampler`, `AuditService` (M2) · `Optimiser`, `VoiRanker` (M3) · `Ledger` (M1) · `SyntheticWorldBuilder` (M2). Fakes in `fakes.py`.
Call directions: **M3 → M2** `BeliefSampler.draw` (scenario worlds) · **M2 → M1** `Ledger.append` (certificates) · **M3 → M1** `Ledger.append` (decision cards) · **M1 → M2** `ct_belief.reliability.asset_stats` (Passport).

## 7. Synthetic world bundle (M2 produces, everyone consumes) — `data/synthetic/seed-<seed>/`
```
manifest.json         {seed, generator_version, config, files:{name: sha256}}
geography.json        districts, blocks, panchayats (ids + names + polygons)
habitations.geojson   id, pop, deprivation_idx, panchayat_id, block_id
assets.geojson        id, asset_class, name, install_date, panchayat_id, block_id, source_ref
technicians.json      id, skills[], home{lon,lat}, capacity
raters.json           id, class, phone_hash, truth_tpr, truth_fpr        (truth_* = evaluation only)
tickets.jsonl         one simulated lifecycle per line (state history with timestamps, fault_code, delay_cause)
evidence.jsonl        EvidenceOut-shaped rows (reports, confirmations, proofs)
towers.geojson        id, operator, tech, source, conf, truth_exists
signal_truth.tif      optional ground-truth coverage raster (EPSG:4326)
flow_nodes.geojson    id, kind(tank|junction|culvert), storage_m3          (v2, week 6+)
flow_edges.geojson    id, src, dst, capacity_q, truth_blocked              (v2, week 6+)
truth.json            true asset state timelines, true closures, true blocked edges, true coverage params
```
Loader `scripts/seed_synthetic.py` (M1) inserts it. `make seed` must be idempotent.

## 8. Handoff artifacts (what each member must deliver to others, and when)
| ID | From → To | Artifact | Location / form | Due |
|---|---|---|---|---|
| H0 | all → all | Contract v0.1 freeze | this folder + `contracts/` merged to `main` | Sprint 0 (day 3) |
| H1 | M1 → all | Running stack + DDL for all tables (empty OK) + `make dev-token ROLE=x` | `docker compose up`, migration `m1_…_core` | Sprint 0 (day 3) |
| H2 | M2 → all | Synthetic bundle v1 (assets, tickets, evidence, raters) | `data/synthetic/seed-42/` + `make seed` | Week 4 |
| H3 | M1 → M2 | Evidence + `evidence.added`/`ticket.claimed_fixed` events live | Redis stream + `evidence` table | Week 5 |
| H4 | M2 → M1 | `verification.decided`, `solicitation.ranked` events live | consumer in `domains/verification` | Week 8 |
| H5 | M3 → M1/M4 | `asset_context` + `/v1/reach/reachability` (seed values OK first) | table + route | Week 11 |
| H6 | M2 → M3 | `BeliefSampler.draw` real | `ct_belief.sampling` | Week 9 |
| H7 | M3 → M4 | Decision Card JSON + gap-map tiles | `/v1/decisions`, Martin `tiles_gap` | Week 12 |
| H8 | M2 → M4 | AuditCertificate endpoint real | `/v1/audits/certificate` | Week 10 |
| H9 | M2 → M3 | Synthetic bundle v2 (flow nodes/edges, truth_blocked) | seed-42 v2 | Week 6 |
| H10 | M4 → all | Storybook of all shared components + `?demo=1` scripted mode | `apps/web` | Week 14 |
| H11 | M1 → all | Evidence Pack export + verify page | `/v1/evidence-packs` | Week 14 |
Until each handoff lands, the consumer uses the fake/stub. Week numbers = project roadmap weeks (W1 began 30 Nov 2026).

## 9. Contract change process
1. Open a GitHub Issue labelled `contract` describing the change and listing affected members.
2. PR touching `contracts/**`, `docs/02_CONTRACTS.md` or `docs/03_*` must: update models + fixtures + tests + this doc, regenerate OpenAPI (`make openapi`) and TS types (`make ts-types`), bear label `contract`.
3. Approval = **every affected member** (CODEOWNERS enforces all four for `contracts/`).
4. Additive changes (new optional field/enum value/route) merge immediately. Breaking changes (rename, remove, type change) need 24 h notice in the team chat + a migration note.
5. Never "just fix it locally". A local divergent copy of a model is a rejected PR.

## 10. Deliberate deviations from the project PDF (decisions already made – do not re-litigate)
| # | PDF says | We do | Why |
|---|---|---|---|
| 1 | `REASSIGNED` listed as an exit state | It is the **event** `ticket.reassigned`; ticket stays `ASSIGNED` | Keeps the state machine a DAG with SLA clock logic simple |
| 2 | One `decisions` table that is hash-chained | `ledger_entries` (M1, generic chain) + `decision_cards` (M3) | Three modules need the chain; one owner for it |
| 3 | `assets.status_belief`, `belief_ci` columns | Moved to `belief_states` (M2) | Belief engine owns belief; avoids cross-member writes to `assets` |
| 4 | `raters` has `tpr, fpr`; `technicians.shrunk_score` | `raters` (M1 identity) + `rater_reliability` (M2); `technicians` (M1) + `technician_scores` (M2) | One owner per table |
| 5 | Audits sampled randomly; VOI also ranks "closure audit" tasks | Certificate audits are **uniformly random within stratum** (`audit_kind=random`). Any VOI/targeted audit is `targeted` and excluded from the bound | Targeted sampling biases the false-closure bound |
| 6 | `habitations` "shared with REACH" | Owned by M3; M1 reads `asset_context.pop_served` | Demand layer is built by REACH |
| 7 | Belief called "status" / P(working) / P(blocked) / P(signal) | One field `p_good` for all three | One engine, one shape |
| 8 | PWA signal check measures RSRP | Browsers can't read RSRP: PWA sends proxies (`bars_reported`, `rtt_ms`, `effective_type`); `rsrp_dbm` filled only by an optional native client (stretch) | Platform limitation; M3 calibrates on proxies too |
| 9 | Distances in km in formulas | meters everywhere (`d0` etc. in meters) | Unit bugs |
| 10 | `nodes`, `edges` table names | `flow_nodes`, `flow_edges` | Avoid name collision with generic graph terms |
| 11 | Roadmap starts 30 Nov 2026 | We are in W3 (mid-Dec). Sprint 0 compresses W1–W2 items (prior art, ethics, data audit) into parallel tracks | Calendar reality |
