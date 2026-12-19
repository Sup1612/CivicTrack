# MEMBER 1 · Platform, Registry & Ticket Operations
**Role in one line:** you build the spine: database, API gateway, ticket lifecycle, citizen channels, ledger and infra. Everyone else plugs into what you ship. You are also the team's **release captain** (CI, compose, merges to `main`).
Read first: `docs/02_CONTRACTS.md`, `docs/03_NAMING_AND_MERGE_RULES.md`. Project PDF sections: 2, 3.1–3.3, 3.5, 3.6 (ops side), 3.7 (Passport), 8.2, 12.

---
## 1. What "done" looks like
A district officer can: see every Water ATM, receive reports by QR/SMS/IVR, watch tickets move through the state machine with correct SLA clocks, see technicians dispatched automatically, and export a hash-chained Evidence Pack, **on 10 000 assets**, with privacy controls and a one-command setup.

## 2. You own (exclusive write access)
| Kind | Items |
|---|---|
| Folders | `services/api/app/main.py`, `core/`, `workers/`, `domains/registry/`, `domains/ticketing/`, `domains/channels/`, `services/api/migrations/versions/m1/`, `infra/`, `scripts/`, `docker-compose.yml`, `Makefile`, `.github/workflows/` |
| Tables | `districts, blocks, panchayats, users, devices, consents, assets, technicians, raters, tickets, ticket_events, assignments, evidence, media_objects, channel_messages, volunteer_tasks, ledger_entries, data_versions, evidence_packs, idempotency_keys` |
| Routes | `/v1/auth/*, /v1/me, /v1/assets*, /v1/qr/*, /v1/tickets*, /v1/ingest/*, /v1/channels/*, /v1/dispatch/*, /v1/panchayats/*/dashboard, /v1/districts/*/summary, /v1/ledger/*, /v1/evidence-packs/*, /v1/tasks, /v1/media/*, /v1/stream` |
| Events you **produce** | `report.received, evidence.added, ticket.opened, ticket.state_changed, ticket.claimed_fixed, ticket.reassigned, audit.recorded, volunteer_task.completed` |
| Events you **consume** | `verification.decided, solicitation.ranked, audit.sampled, certificate.published, reachability.updated, decision.created, voi.tasks_proposed` |
| Interfaces you implement | `Ledger` (Protocol) |
| Interfaces you call | `ct_belief.reliability.asset_stats` (M2, Passport), `civictrack_contracts.fakes.FakeVerificationEngine` until M2 lands |

## 3. Tech stack (and why)
| Concern | Choice | Reason |
|---|---|---|
| Language/API | Python 3.12, **FastAPI**, Pydantic v2 | contracts are Pydantic; async; OpenAPI for free |
| DB | **PostgreSQL 16 + PostGIS 3.4**, SQLAlchemy 2 (async) + asyncpg, GeoAlchemy2, **Alembic** (branch per member) | spatial joins are the workload |
| Events | **Redis 7 Streams** + consumer groups | simple, durable, at-least-once; no Kafka ops burden |
| Jobs/schedules | **Celery** + Redis (beat for 15-min dispatch, nightly retention) | |
| Object storage | **MinIO** (S3 API, `boto3`) | photos; swap to S3 in prod |
| Auth | JWT (access 15 min / refresh 7 d), `argon2-cffi`, roles from `Role` enum; OIDC-ready | |
| Observability | `structlog` JSON logs, **OpenTelemetry** traces, Prometheus `/metrics`, Grafana dashboard JSON in `infra/grafana/` | |
| Images | OpenCV (YuNet face detector) for auto-blur, Pillow for EXIF strip | privacy |
| QR/PDF | `segno` + `reportlab` | sticker PDFs |
| Scale | partition `evidence`, `ticket_events` monthly; PgBouncer; GiST + BRIN indexes; read-replica ready | state-level target |
| Quality | `ruff`, `mypy --strict`, pytest + Hypothesis (stateful), Testcontainers | |

## 4. Inputs and outputs
### Inputs (what you receive)
| From | What | Where | Notes |
|---|---|---|---|
| M4 PWA / web | `EvidenceIn` JSON (report, confirmation), media uploads, technician claim | `POST /v1/ingest/*`, `/v1/tickets/{id}/claim-fixed` | idempotent on `client_event_id` |
| SMS/IVR vendors | webhooks | `/v1/channels/*/webhook` | vendor-neutral adapter |
| M2 | `verification.decided`, `solicitation.ranked`, `audit.sampled`, `certificate.published` | Redis stream | consume idempotently |
| M3 | `asset_context` rows, `reachability.updated`, `voi.tasks_proposed`, `decision.created` | table + stream | |
| M2 | synthetic bundle | `data/synthetic/seed-42/` | loaded by your `seed_synthetic.py` |
### Outputs (what you give)
| To | What | Where |
|---|---|---|
| M2 | `evidence.added`, `ticket.claimed_fixed`, `ticket.state_changed`, evidence rows, `audit.recorded` | stream + `evidence` table |
| M3 | `evidence.added` (signal/culvert evidence), `ticket.opened`, `Ledger.append`, `volunteer_task.completed` | stream + Protocol |
| M4 | all your routes, SSE `/v1/stream`, QR PDFs, OpenAPI JSON `contracts/openapi/civictrack.v1.json` | HTTP |
| All | running stack, DDL, dev tokens, seed loader, CI | `make up`, `make seed` |

## 5. Detailed specification
### 5.1 Infrastructure (Sprint 0, due day 3)
- `docker-compose.yml` profiles: default (db, redis, minio, api, consumers, tiles), `web`, `ml`. `make setup && make up && make seed` works from a clean clone.
- Alembic: `m1_202612150001_core` creates **all** tables listed in `02_CONTRACTS.md §3` (M2/M3 tables may be empty DDL with agreed columns) so foreign keys are possible on day 3. After the freeze M2/M3 add columns in their own branches.
- `make dev-token ROLE=technician` prints a JWT for local work.
- `workers/celery_app.py` **auto-discovers `app/domains/*/jobs.py`** (Celery tasks, always named `*_job`) and `domains/*/consumer.py` (stream handlers) so M2/M3 register work without touching your files; beat schedules are declared by each domain as a `BEAT_SCHEDULE` dict in its `jobs.py`.
- CI (`.github/workflows/ci.yml`): ruff, mypy, pytest, OpenAPI drift, web typecheck/lint/test. Add Testcontainers job for DB tests.
### 5.2 Identity, roles, consent
- Staff: `users` with `Role`. Citizens: **raters**, pseudonymous: `rater_id` (UUID) created on first contact (OTP/phone or device).
- Phone handling: raw phone **AES-GCM encrypted at rest** (needed for IVR callback to the original reporter); `phone_hash = HMAC(epoch_salt, phone)` for rate limiting/analytics, salt rotates every 90 days; raw phone deleted `retention_days` (default 90) after the last linked ticket closes (nightly job). Never log phones.
- `consents(id, rater_id|device_id, purpose[report|signal_sample|photo], given_at, text_version, revoked_at)`. Ingest endpoints reject signal/photo evidence without a valid consent id. Revocation deletes media + nulls `geom` on signal rows (call M3's `DELETE /v1/reach/signal-samples?consent_id=` — add via Issue `needs:m3`).
### 5.3 Asset registry and QR
- CRUD + CSV bulk import with validation report. `asset_class` per `AssetClass`; `source_ref` optional link to a FLOW node.
- QR token: `ct1.<asset_uuid_base62>.<hmac_sha256_8bytes_base62>` (HMAC with `CT_QR_HMAC_SECRET`). QR opens `https://<host>/r/<token>` (served by M4's PWA).
- **Sticker PDF** (`GET /v1/qr/{asset_id}.pdf`): QR, 6-char short code (Crockford base32, no 0/O/1/I), IVR number, SMS shortcode + example `ATM K7M2QX FAULT`, Kannada + English text, **nearest known signal spot + distance from `asset_context`** when `reporting_reachability` is below threshold. Batch: `POST /v1/qr/batch` → one PDF per panchayat (A4, 12 stickers).
### 5.4 Ingestion pipeline
1. Validate `EvidenceIn` (contract model, `extra=forbid`). Idempotency: unique `client_event_id`; duplicate returns the original row with HTTP 200 and header `Idempotent-Replay: true`.
2. Integrity checks → `integrity_weight` ∈ [0,1] and `flags`:
   - GPS: if `geom` within `CT_GPS_RADIUS_M` (150 m) of asset **and** `gps_accuracy_m ≤ 100` → 1.0; if no GPS or outside → flag `remote_origin`, weight 0.3 (still stored; never rejected).
   - Rate limits (Redis token bucket): reports 5/h/device, votes 20/day/rater, signal samples 60/day/device. Exceeding → weight 0.1 + flag `rate_limited`.
   - Linked votes: `cluster_key = sha256(device_id)[:12]`; additionally if same phone prefix(6) + same panchayat within 10 min → append `|pfx:<prefix>`; flag `linked_device`. (M2 collapses by `cluster_key`.)
   - Technician-linked / reporter-linked votes: flag `tech_linked` / `reporter_linked` (M2 down-weights).
3. Persist `evidence` (+ `hash = sha256(canonical row)`), publish `evidence.added` (+ `report.received` for reports). Expose a **public service function** `record_evidence(EvidenceIn, *, integrity_override=None) -> EvidenceOut` in `domains/channels/ingest.py` (listed in `__all__`): M3 calls it for signal samples and satellite-change evidence so that **only your code ever writes `evidence`**.
4. Report on an asset with an open ticket → attach as evidence, no new ticket (dedupe). Otherwise create ticket `REPORTED`, `fault_code` from payload, `severity` from fault table, publish `ticket.opened`.
5. Media: presigned PUT to MinIO → worker job: EXIF strip, face blur, thumbnail, store `media_objects(sha256, blurred=true)`. Originals deleted after derivative creation.
### 5.5 Ticket state machine (authoritative)
| From | Event | To | Guard |
|---|---|---|---|
| (none) | first report on asset w/o open ticket | REPORTED | |
| REPORTED | triage done | TRIAGED | fault, severity, priority assigned |
| TRIAGED | dispatcher/auto-matcher assigns | ASSIGNED | technician has capacity |
| ASSIGNED | technician accepts | IN_REPAIR | |
| ASSIGNED | reassign | ASSIGNED | emits `ticket.reassigned` (not a state) |
| IN_REPAIR | technician submits proof | CLAIMED_FIXED | proof has ≥1 photo + geotag; flag if outside radius |
| CLAIMED_FIXED | auto (same transaction) | VERIFYING | window = `verification_window_h` (72) → publishes `ticket.claimed_fixed` |
| VERIFYING | `verification.decided: close_verified` | VERIFIED_CLOSED | |
| VERIFYING | `verification.decided: reopen_escalate` | REOPENED | `escalation_level += 1`, **SLA clock NOT reset** |
| VERIFYING | window expired | UNVERIFIED_CLOSED | enters audit pool (publish state change) |
| REOPENED | auto | ASSIGNED | escalated assignee |
Invariants (Hypothesis stateful tests, §8): no other transitions; `UNVERIFIED_CLOSED` never becomes verified; `sla_deadline` never moves later on reopen; every transition writes exactly one `ticket_events` row (unique `(ticket_id, event_key)`) and one `ticket.state_changed` event; concurrent transitions resolved with `SELECT … FOR UPDATE` + version column.
- **SLA:** defaults (hours): triage 2, assignment 8, acceptance 4, repair by severity {5:24, 4:48, 3:72, 2:120, 1:168}. Pause **repair** SLA only for coded external delay (`PARTS, BUDGET, ACCESS, POWER`); store paused hours; a delay code requires a reason and is visible to panchayat. Overdue = past deadline + paused hours. Beat job `sla_scan_job` every 5 min sets `overdue` flag and escalates.
- **Escalation ladder:** L0 technician → L1 block supervisor → L2 district officer → L3 flagged on district dashboard.
### 5.6 Priority and dispatch
```
priority = severity_w[fault] * (1 + pop_served/p0) * age_factor(downtime_h)
           * (1 + dist_to_nearest_working_alt_m/d0) / max(sla_slack_h, eps)
pop_served           = asset_context.pop_served             (M3; seed values until H5)
dist_to_alt_m        = PostGIS KNN to nearest asset of same class with belief_states.p_good >= 0.8 (M2; fallback: no belief → treat as working)
age_factor(h)        = 1 + ln(1 + h/24)
p0 = 500, d0 = 1500 m, eps = 1 h, severity_w from `config/dispatch.yaml` (tunable, versioned in data_versions)
```
- **Assignment:** every 15 min `dispatch_job` solves min-cost matching with `scipy.optimize.linear_sum_assignment` over (open unassigned tickets × available technicians). `cost = travel_time_min + skill_mismatch(0/30) + workload_penalty(10·open_jobs) + spare_part_wait_h·60`. Travel time from haversine / 25 km/h rural speed (OSRM is a stretch). Already-accepted tickets are never re-matched (stickiness). Output rows in `assignments(ticket_id, technician_id, cost, solved_at, solver_version)`.
- Stretch: OR-Tools VRP for multi-ticket technician-day routes (`/v1/dispatch/routes`).
- Baselines for M2's evaluation: provide `dispatch_policy` plugin hooks `fifo`, `nearest_technician`, `severity_only` (module `domains/ticketing/policies.py`) so M2's harness can replay them.
### 5.7 Channels
| Channel | Spec |
|---|---|
| SMS | `SmsGateway` ABC (`send`, `parse_inbound`), `SandboxGateway` for dev/demo; vendor adapters stubbed (Exotel/Gupshup/Twilio) [VERIFY]. Grammar: `ATM <code> FAULT [<FAULT_CODE>]`, `ATM <code> OK`, `ATM <code> BAD`. Reply ack with ticket short id. Bad grammar → help text in detected language |
| IVR | missed call → system callback (cost control) → DTMF menu: 1 = report fault, 2 = it works, 3 = still broken, 9 = repeat. Prompt keys in `channels/prompts/{en,kn,hi}.yaml`; audio via open TTS/Bhashini [VERIFY]. Callback to **original reporter** when asked by `solicitation.ranked` |
| PWA | M4's app calls `/v1/ingest/*` |
| Panchayat console | assisted entry endpoints with `entered_by` stored; bulk edit with audit trail |
`channel_messages` stores every inbound/outbound message (encrypted body, status) for delivery analysis.
### 5.8 Solicitation delivery
On `solicitation.ranked`: for each target create the right channel action: `original_reporter` → IVR callback/SMS; `nearby_verifier` → PWA push/SMS; `water_mitra` → `volunteer_tasks(kind=asset_recheck)`. Throttle: max 3 requests per rater per ticket, none between 21:00–07:00 local.
### 5.9 Ledger and Evidence Pack
- `Ledger.append(kind, ref_id, payload)`: advisory lock → `seq = max+1` → `payload_bytes = canonical JSON` → hashes per `core/ledger.py` (spec in file; **do not change**) → insert. `verify_chain(start, end)` recomputes. Append-only enforced by DB trigger rejecting UPDATE/DELETE.
- `data_versions(dataset, version, licence, source_url, sha256, fetched_at)`; any module registers inputs with `register_data_version()`.
- **Evidence Pack** = ZIP: `manifest.json`, `decision_card.json` (if any), `ledger_slice.jsonl` (each line with base64 `payload_bytes`), `data_versions.json`, `verify.py` (stdlib-only), `README.txt`. `GET /v1/evidence-packs/{decision_id}.zip` and `scripts/verify_pack.py <zip>` → prints VALID/INVALID and first bad seq.
### 5.10 Passport, dashboards
- `GET /v1/assets/{id}/passport`: identity, install date, all tickets/events, parts (from proofs), technicians, verification outcomes, downtime, MTBF/MTTR via `ct_belief.reliability.asset_stats`, recurring-failure flag (≥3 same `fault_code` in 90 d), hash-chain proof list.
- `GET /v1/panchayats/{id}/dashboard`: active, overdue, MTTR, downtime_pct, recurring-failure assets, verified_closure_rate, delay_cause_mix (from M2). Implemented with **materialised views refreshed every 60 s** (`mv_panchayat_kpi`, `mv_district_kpi`).
### 5.11 Volunteer tasks and SSE
- Consume `voi.tasks_proposed` → insert `volunteer_tasks`, assign to nearest `water_mitra` (PostGIS KNN). Completion (`POST /v1/tasks/{id}/complete` with evidence) → publish `volunteer_task.completed`.
- Consume `audit.sampled` → `volunteer_tasks(kind=closure_audit)` assigned to `auditor` role, never to the technician/panchayat of that ticket (conflict-of-interest guard). Auditor result → `evidence`-less: call M2 route `POST /v1/audits/{id}/result` through the `audit.recorded` event + HTTP (M2 persists).
- `GET /v1/stream`: Server-Sent Events, whitelist `ticket.state_changed, certificate.published, decision.created, reachability.updated`, role-filtered, `Last-Event-ID` resume.
### 5.12 Security and privacy checklist (implement)
CORS allow-list; per-route role guards; input size limits; SQLi-safe (ORM/bound params); photo type sniffing; staff access log; DPDP-style minimisation (documented in `docs/privacy.md` you write); secrets via env only; `pip-audit` + `npm audit` in CI; ZAP baseline scan once before pilot.

## 6. Folder structure you create/maintain
```
services/api/app/core/{config,db,security,events,ledger,ledger_repo,stubs,ratelimit,storage,sse,telemetry}.py
services/api/app/domains/registry/{router,schemas,models,repository,service,importer,qr}.py
services/api/app/domains/ticketing/{router,schemas,models,state_machine,sla,priority,dispatch,policies,consumer,jobs}.py
services/api/app/domains/channels/{router,sms,ivr,ingest,integrity,media,solicitation,prompts/}.py
services/api/app/workers/{celery_app,run_consumers}.py
services/api/migrations/versions/m1/m1_<ts>_<slug>.py
infra/{docker,grafana,pgbouncer,backup}/    scripts/{seed_synthetic,export_openapi,verify_pack,dev_token}.py
tests/integration/IT_01_report_to_ticket.py  IT_02_claim_not_closure.py  IT_05_silence.py  IT_11_sms_fallback.py  IT_13_contract_drift.py
```
## 7. Week plan
| Weeks | Deliver | Exit check |
|---|---|---|
| S0 | compose, core migration, auth/dev tokens, CI, stub routers verified | H1 handed over; `make up` green on a clean clone |
| 3–4 | registry CRUD/import, ingest, integrity, media worker, state machine (no verification), SLA | M1-V01…V14 |
| 5–6 | SMS/IVR sandbox, dispatch job, seed loader, SSE, claim flow | `ticket.claimed_fixed` live (H3) |
| 7–8 | consume `verification.decided`/`solicitation.ranked`, solicitation delivery, UNVERIFIED path | IT-02..05 |
| 9–10 | ledger + trigger, Evidence Pack, Passport, dashboards MVs | IT-06 ledger part, IT-09 pack |
| 11–14 | volunteer tasks, VOI intake, QR batch PDFs with reachability, retention jobs, scale tests | IT-08, IT-10, IT-15 |
| 15–18 | pilot ops: installs, monitoring, backups, support runbook | Gate C |
| 18–20 | release: docker prod profile, docs, final CI | Gate D |

## 8. Testing strategy
- Unit: priority formula (golden numbers), integrity weights, SMS grammar, token HMAC, ledger spec (`services/api/tests/test_app_boot.py` has the tamper test, extend it).
- **Hypothesis `RuleBasedStateMachine`** over the ticket state machine for the invariants in §5.5.
- DB tests with Testcontainers (PostGIS). Contract tests: every route response validates against the contract model.
- Load: Locust script `tests/load/locustfile.py`: 200 rps ingest, p95 < 400 ms.
- Chaos: kill Redis mid-flow → no lost transitions (outbox pattern: write `outbox` row in the same transaction, relay publishes; add table `outbox` to your migration).

## 9. ✅ Verification checklist (tick each; automated ones run via `./scripts/verify_member.sh m1`)
| ID | Check | How to verify | Pass |
|---|---|---|---|
| M1-V01 | Clean-clone setup | `git clone … && make setup && make up && make seed` | all containers healthy < 15 min |
| M1-V02 | Migrations | `alembic upgrade heads` on empty DB, then `downgrade base` | no errors; all §3 tables exist |
| M1-V03 | Contract compliance | `uv run pytest tests/contract -q` + every route returns its contract model | green |
| M1-V04 | OpenAPI drift | `make openapi && git diff --exit-code contracts/openapi` | no diff |
| M1-V05 | Auth & roles | call 5 protected routes with wrong role | 403 each; correct role 200 |
| M1-V06 | Idempotent ingest | POST same `client_event_id` 3× | 1 row, 2 replays flagged |
| M1-V07 | Integrity weights | report from 2 km away, from 20 m, with accuracy 500 m | weights 0.3 / 1.0 / 0.3 and `remote_origin` flag set accordingly |
| M1-V08 | Rate limit | 6 reports/h from one device | 6th gets weight 0.1 + `rate_limited` |
| M1-V09 | Dedup | 2 reports, same asset, open ticket | 1 ticket, 2 evidence rows |
| M1-V10 | State machine property test | `pytest -m m1 -k state_machine` (1000 examples) | no invariant violation |
| M1-V11 | Reopen keeps clock | reopen a ticket, compare `sla_deadline` before/after | unchanged; `escalation_level` +1 |
| M1-V12 | Delay-cause pause | code `PARTS` for 18 h | repair SLA deadline effective +18 h; panchayat mix shows parts |
| M1-V13 | Unverified is distinct | let window expire | `UNVERIFIED_CLOSED`; KPI `verified_closure_rate` excludes it |
| M1-V14 | Claim requires proof | claim without photo/geotag | 422 |
| M1-V15 | Dispatch | seed 50 tickets/10 technicians; `POST /v1/dispatch/run` | every ticket assigned or explained; total cost ≤ greedy-nearest baseline |
| M1-V16 | SMS grammar | 10 valid + 10 malformed messages | 10 tickets/votes; 10 help replies; no 500s |
| M1-V17 | IVR flow | simulate missed-call → callback → DTMF 3 | `citizen_confirmation` vote=broken stored `channel=ivr` |
| M1-V18 | Media privacy | upload photo with GPS EXIF + faces | derivative has no EXIF, faces blurred, original deleted |
| M1-V19 | Ledger append-only | try `UPDATE ledger_entries` in psql | blocked by trigger; `verify_chain` true |
| M1-V20 | Ledger spec | tamper 1 byte of a stored payload | `verify_chain` false at that seq; `scripts/verify_pack.py` reports INVALID |
| M1-V21 | Evidence Pack | export a decision pack; run its `verify.py` offline | VALID |
| M1-V22 | Passport | open passport of a seeded asset with 3 failures | recurring flag true; MTBF/MTTR present; ledger proofs listed |
| M1-V23 | Dashboards | seed 10k assets; hit dashboard endpoints | p95 < 400 ms (MV refreshed) |
| M1-V24 | Solicitation delivery | emit `solicitation.ranked` with 3 targets | 3 channel actions/tasks; throttle + quiet hours respected |
| M1-V25 | Event idempotency | replay same event 3× to each consumer | no duplicate rows/transitions |
| M1-V26 | Outbox/chaos | stop Redis during 20 transitions, restart | all 20 events delivered, order per ticket preserved |
| M1-V27 | Retention | run `retention_job` with 91-day-old closed ticket | raw phone deleted, `phone_hash` kept |
| M1-V28 | Consent | submit signal sample without consent | 403 |
| M1-V29 | SSE | open `/v1/stream`, change a ticket state | event within 2 s; reconnect with `Last-Event-ID` replays missed |
| M1-V30 | Scale smoke (IT-15) | seed 10k assets/300k evidence | ingest 200 rps p95 < 400 ms; no deadlocks |
| M1-V31 | CI | open PR | all jobs green incl. drift + audits |
| M1-V32 | Docs | `docs/privacy.md`, runbook `docs/runbook.md` written | reviewed by M4 as "can follow without help" |

## 10. Merge-conflict notes
- You are the only editor of `core/`, `workers/`, `main.py`, compose, Makefile, workflows. Others request changes via Issue `needs:m1`.
- Do **not** write to M2/M3 tables or touch their domain folders, even "just a quick fix".
- When M2/M3 need a new event or payload key → contract PR, not a silent change in `events.py` usage.
- Keep route paths exactly as `02_CONTRACTS.md §4`; if you need another route, add it to the doc in the same PR.

## 11. Your moment in the 2-minute demo
0:00 scan QR/missed call → ticket appears (≤ 5 s) · 0:20 technician "fixed" → amber CLAIMED · 0:40 second phone votes → reopen + escalation · Evidence Pack verify at the end.

## 12. Risks
| Risk | Mitigation |
|---|---|
| You become the bottleneck | Sprint 0 delivers stubs for everyone; stubs return fixtures; consumers use fakes |
| SMS/IVR vendor approvals delay | sandbox gateway is the demo path; vendor adapters are optional until pilot |
| Event loss/duplication | outbox + idempotent handlers + replay test |
| Privacy missteps | encrypted phones, retention job, consent gate, privacy doc reviewed by faculty |

## 13. Reviewer's shortcut (30 minutes for a teammate)
`make setup && make up && make seed` → open `http://localhost:8000/docs` → run IT-01, IT-02, IT-05 → tamper one ledger row and confirm `verify_pack.py` fails → try SMS `ATM K7M2QX FAULT` via the sandbox webhook.
