# 01 · Team Split: Four Members, Four Ownable Slices

Domains were not specified, so the split follows the **architecture seams** in the project document (5 layers) so each member owns a vertical they can finish and demo on their own with fakes.

| | **M1** | **M2** | **M3** | **M4** |
|---|---|---|---|---|
| **Slice name** | Platform, Registry & Ticket Operations | Belief, Verification & Audit Intelligence | Spatial Intelligence & Decision Engine | Experience: Web, PWA & Design System |
| **PDF sections** | 2, 3.1–3.3, 3.5, 3.6 (ops), 3.7 (Passport), 8.2, 12 (privacy infra) | 1, 3.4, 3.6 (scores), 3.7 (failure model), 9 (evaluation), synthetic generator | 4 (REACH), 5 (FLOW), 6 (shared engine), 7 | 3.1 (client), 11 (demo), dashboards, 14 impact UI |
| **Core artifacts** | Registry, ticket state machine, SLA, dispatch, channels (QR/SMS/IVR), auth, ledger, Evidence Pack, infra, CI | Verification protocol, Dawid-Skene, audit certificate, technician scoring, failure model, synthetic world, evaluation harness | Propagation + gap map, reachability, tower optimiser, FLOW graph + simulator, shared optimiser, Decision Card, VOI | Next.js control room, offline PWA, design system, map layers, Decision/Certificate/Cascade views, i18n, demo mode |
| **Stack** | FastAPI, SQLAlchemy 2, PostGIS, Redis Streams, Celery, MinIO, Docker | NumPy/SciPy, pandas, lifelines, Hypothesis, MLflow | GeoPandas, Rasterio, PySheds, OR-Tools, LightGBM, NetworkX, Martin tiles | Next.js 15, React 19, TS, Tailwind v4, MapLibre + deck.gl, visx, Dexie/Workbox |
| **Primary risk** | Scope of ops features | Statistical correctness | Breadth (REACH + FLOW + engine) | Data-viz polish vs. time |
| **Standalone demo with fakes** | Ticket lifecycle on synthetic data | Verification + certificate on synthetic district | Decision Card for towers on synthetic district | Entire UI against fixtures/MSW |

Load balance: M3 carries the most algorithmic breadth, so **FLOW (T2) is M3's lowest-priority track** and the first thing cut (see cut order in the project doc). M1 carries the most integration glue and is the team's "release captain".

## Dependency map (who needs whom)
```
                 ┌──────────────── M4 Experience ────────────────┐
                 │ consumes: every route, SSE stream, tiles       │
                 └───▲───────────▲───────────────▲───────────────┘
                     │           │               │
   M1 Platform ──────┤   M2 Belief/Audit ────────┤   M3 Spatial/Decision ──┘
   registry,tickets  │   verification,certificate │   reach,flow,engine
   channels,ledger   │   scores,synthetic world   │   decision cards, VOI
        ▲  │  evidence.added / claimed_fixed ──►  │  ◄── belief.updated, BeliefSampler.draw
        │  └──────────────────────────────────────┘
        │◄── verification.decided, solicitation.ranked (M2)
        │◄── reachability.updated, asset_context, voi.tasks_proposed (M3)
        └──► Ledger.append used by M2 (certificates) and M3 (decision cards)
```
Edges (producer → consumer): M1→M2 evidence, claimed-fix events · M2→M1 verification decisions, solicitations, certificates · M2→M3 belief draws + synthetic data · M3→M1 reachability/asset_context + VOI tasks · M1/M2/M3→M4 all APIs · M2→all synthetic bundle.
Full list with schemas: `02_CONTRACTS.md` §3–§8.

## Who must agree on what (pairwise interfaces)
| Pair | Interface | Contract location |
|---|---|---|
| M1 ↔ M2 | evidence rows, `ticket.claimed_fixed`, `verification.decided`, `solicitation.ranked`, `audit.sampled/recorded`, Passport stats | §5, §6 |
| M1 ↔ M3 | `asset_context`, `reachability.updated`, `voi.tasks_proposed`, `Ledger.append`, QR sticker data | §3, §5 |
| M2 ↔ M3 | `BeliefSampler.draw`, `belief_states`, synthetic bundle v2 | §6, §7 |
| M4 ↔ each | OpenAPI types, SSE, fixtures, tiles | §4 |

## Sprint 0 (first 3 working days: everyone together, then split)
1. Day 1: 90-min read-through of docs 02 and 03; each member restates their handoffs aloud. Fix wording issues via PR.
2. Day 1–2: M1 ships H1 (compose + DDL + dev tokens). M2/M3/M4 ship their repo skeleton PRs (no logic) and their fakes wiring.
3. Day 3: **Contract v0.1 freeze (H0)**. Tag `contracts-v0.1`. Then parallel work.
4. Weekly: 30-min Friday integration demo on `main` (each member shows their slice on real or fake dependencies). Contract issues triaged in the same call.

## Timeline per member (aligned with the project roadmap; W1 = 30 Nov 2026, today ≈ W3)
| Weeks | M1 | M2 | M3 | M4 |
|---|---|---|---|---|
| S0 | Compose, DDL, auth stub, CI | Synthetic generator design, verification maths notes | Data audit + licences, tower/DEM downloads, Hata proof | Design language, tokens, MSW mocks, app shells |
| 3–6 | State machine, SLA, ingest, channels, dispatch, seed loader | Synthetic v1 (H2), verification v0, Dawid-Skene | Demand layer, propagation v0, optimiser core | PWA report flow, ticket views, dashboard v0 |
| 7–10 | Ledger, Evidence Pack, Passport, hardening | Sequential test, audit sampler, certificate (H8), tech scores | Calibration, gap map, reachability (H5), tower siting | Certificate gauge, verification UI, blind-spot map |
| 11–14 | Volunteer tasks, VOI intake, scale tests | Failure model, evaluation harness, BeliefSampler (H6) | FLOW-lite, Decision Card unified, VOI (H7) | Decision Studio, cascade viewer, Evidence Pack verify, demo mode |
| 15–18 | Field pilot ops, monitoring, backups | Pilot analysis, audit certificate on real data | Pilot calibration, robustness, final baselines | Pilot UX fixes, i18n QA, a11y, perf |
| 18–20 | Docker release, README ops | Paper results, benchmark release | Paper figures, baselines table | Demo video, final polish, jury deck |
