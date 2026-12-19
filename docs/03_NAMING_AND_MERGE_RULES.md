# 03 · Naming, Ownership and Merge-Conflict Rules

Goal: four people can work for 20 weeks and `git merge` never hurts. Read this once, then follow it mechanically.

## 1. Canonical glossary (use these words *exactly*; code review rejects synonyms)
| Concept | Canonical term | Code identifier | NEVER use |
|---|---|---|---|
| A physical thing citizens use (Water ATM, handpump…) | **asset** | `asset`, `asset_id`, `AssetClass` | facility, device, unit, point, station (UI copy may say "Water ATM") |
| Work item for a fault | **ticket** | `ticket`, `TicketState` | complaint, issue, case, request |
| A citizen's first message | **report** (= evidence of kind `citizen_report`) | `citizen_report` | complaint, ticket (a report is *not* a ticket) |
| Any typed observation | **evidence** | `evidence`, `EvidenceKind` | observation, input, signal, data point |
| A works/broken confirmation | **vote** (= evidence `citizen_confirmation` with `vote`) | `Vote`, `vote` | feedback, rating, review |
| Person giving evidence | **rater** (pseudonymous) | `rater_id` | user (users = staff accounts only), citizen_id |
| Original reporter / asked to confirm / local volunteer | **reporter** / **verifier** / **water_mitra** | role `water_mitra` | helper, agent |
| Posterior state of an object | **belief** | `BeliefState`, `p_good` | status, health, score, state (state = ticket state only) |
| Technician says repaired | **claim** → `CLAIMED_FIXED` | | resolved, done, completed |
| Terminal ticket outcomes | `VERIFIED_CLOSED`, `UNVERIFIED_CLOSED` | | resolved, closed (unqualified) |
| Physical re-check by an auditor | **audit** | `audits`, `AuditKind` | inspection, spot check |
| Statistical bound on false closures | **audit certificate** | `AuditCertificate`, `upper_bound` | confidence score, accuracy |
| Rater accuracy (tpr/fpr) | **reliability** | `rater_reliability` | trust, weight |
| Abuse/GPS/rate-limit weighting by M1 | **integrity weight** | `integrity_weight` | weight (bare), trust |
| Chance a citizen can place a report | **reporting reachability** `R(a)` | `reporting_reachability` | coverage, connectivity |
| Chance of mobile signal in a cell | **signal probability** | `signal_prob`, belief kind `cell` | coverage (bare) |
| 100 m grid unit | **cell** | `cell_id` | pixel, tile, hex, grid |
| Tank/junction/culvert vertex; channel segment | **flow node**; **flow edge** | `flow_nodes`, `flow_edges` | link, segment, pipe |
| Thing the optimiser can choose | **candidate** | `Candidate`, `candidate_id` | option, item, action (action = a *selected* candidate in a card) |
| A sampled possible world | **scenario** | `scenario`, `n_scenarios` | world (prose only), simulation (simulation = FLOW water balance) |
| Optimiser output | **Decision Card** | `DecisionCard`, `decision_cards` | report, recommendation |
| Append-only hash chain | **ledger** | `ledger_entries` | log, blockchain, audit log |
| Exportable verification bundle | **Evidence Pack** | `evidence_packs` | export, report |
| Admin units | **district → block → panchayat** | `district_id`, `block_id`, `panchayat_id` | taluk (prose only), village, ward |
| Volunteer micro-job | **volunteer task** | `volunteer_tasks`, `TaskKind` | job, mission |

## 2. Where each name lives (collision table: look-alikes and who owns what)
| Looks similar | Thing A (owner) | Thing B (owner) |
|---|---|---|
| decisions | `decision_cards` table (M3) | `ledger_entries` (M1) |
| audit | `audits` rows = individual physical checks (M2) | `audit_certificates` = bounds (M2); `ledger kind=ticket_closure` (M1) |
| score | `technician_scores` (M2) | `value_score` on VerificationTask (M3) · `priority` on ticket (M1) |
| weight | `integrity_weight` (M1) | demand weight `w_g` in REACH (M3) – never named bare `weight` |
| reliability | `rater_reliability` tpr/fpr (M2) | `reliability` of an asset = MTBF stuff in `asset_hazards` (M2) – always say `asset_hazard` for that |
| context | `asset_context` table (M3) | React context in web (M4) – name React ones `*Provider` |
| passport | Asset Passport API route (M1) | `AssetPassport.tsx` (M4) |
| certificate | `AuditCertificate` (M2) | `CertificateGauge.tsx` (M4) |
| task | `volunteer_tasks` (M1) | Celery tasks (M1) – always `*_job` for Celery |
| queue | technician work queue `/dispatch/queue` (M1) | PWA offline queue `queue.ts` (M4) – say `offline_queue` |
| signal | `signal_samples` (M3) | EventName (events) – events end in `.verb_past`, never "signal" |
| cluster | `cluster_key` for vote independence (M1 sets, M2 reads) | spatial clusters in siting (M3) – say `gap_cluster` |
| coverage | `coverage_cells` signal (M3) | never means reporting reachability |

## 3. File and folder naming
| Kind | Rule | Example |
|---|---|---|
| Python modules | `snake_case.py`, nouns for modules, verbs for functions | `dawid_skene.py::fit` |
| Python classes | `PascalCase`; DTOs from contracts only (do not redefine) | `VerificationInput` |
| Domain folder | `services/api/app/domains/<domain>/{router,schemas,models,repository,service,consumer}.py` | |
| Alembic | `m<N>_<YYYYMMDDHHMM>_<slug>.py` | `m2_202612201030_belief_states.py` |
| Tests | `test_<unit>.py`; mark with `@pytest.mark.m<N>` | |
| Fixtures | `<model>.<scenario>.json` in `contracts/fixtures/` | `ticket.claimed_fixed.json` |
| React components | `PascalCase.tsx`, one exported component per file | `BeliefRibbon.tsx` |
| Hooks / utils | `useX.ts` / `kebab-case.ts` | `useDecisionCard.ts` |
| Routes (Next.js) | app router folders, kebab-case | `app/district/[id]/blind-spots/page.tsx` |
| i18n keys | `domain.component.element` | `ticket.state.CLAIMED_FIXED` |
| Docs | `NN_TITLE.md`, members in `docs/members/MEMBER_<N>_<SLUG>.md` | |
| Env vars | `CT_*` (server), `NEXT_PUBLIC_*` (web) | |
| CSS tokens | `--verified`, `--claimed`… semantic only (see tokens.css) | |

## 4. Folder ownership (enforced by `.github/CODEOWNERS`)
| Path | Owner |
|---|---|
| `services/api/app/{main.py,core/,workers/}`, `domains/{registry,ticketing,channels}/`, `migrations/versions/m1/`, `infra/`, `scripts/`, `docker-compose.yml`, `Makefile`, `.github/workflows/` | **M1** |
| `libs/ct_belief/`, `libs/ct_synth/`, `data/synthetic/`, `domains/{verification,audit,scoring}/`, `migrations/versions/m2/` | **M2** |
| `libs/ct_engine/`, `libs/ct_reach/`, `libs/ct_flow/`, `domains/{reach,flow,decisions}/`, `migrations/versions/m3/` | **M3** |
| `apps/*`, `packages/*` | **M4** |
| `contracts/**`, `docs/**`, `tests/contract/**` | **ALL (every owner must approve)** |
| `tests/integration/IT_xx_*.py` | the member named in the IT scenario header (see `04_INTEGRATION_VERIFICATION.md`) |

Rules that remove 95% of conflicts:
1. **Never edit a file outside your column.** Need a change? Open an Issue labelled `needs:m<N>` with the exact change. Emergency exception: a ≤5-line PR into their area approved by them.
2. **Nobody edits `main.py`, `run_consumers.py`, `docker-compose.yml` to add their stuff.** Routers and consumers are auto-discovered by folder name; extra compose services go via Issue to M1.
3. **Dependencies:** each package has its own `pyproject.toml` / `package.json`; add deps only in your own. Root `uv.lock` / `pnpm-lock.yaml` conflicts: take `main`'s version, rerun `uv lock` / `pnpm install`, commit.
4. **Shared test data lives in `contracts/fixtures/`**; adding a fixture = contract PR (additive, fast).
5. **No generated files by hand**: `contracts/openapi/civictrack.v1.json` (M1 regenerates with `make openapi`), `packages/contracts-ts/src/api.d.ts` (M4 regenerates).

## 5. Git workflow
- Branches: `m<N>/<type>/<slug>` → `m2/feat/dawid-skene-em`, `m4/fix/offline-queue-retry`. Types: feat, fix, docs, test, chore, contract.
- Commits: Conventional Commits with scope `feat(m2-belief): …`, `fix(m1-ticketing): …`, `contract: add …`.
- PR ≤ ~400 changed lines (excluding generated/lock files). One PR = one checklist item group (cite IDs like `M2-V03`).
- `main` is protected: CI green + 1 approval from CODEOWNER + up-to-date. Squash-merge only.
- Rebase on `main` at least daily (`git pull --rebase origin main`). Long-lived branches > 3 days are not allowed; hide unfinished work behind a flag or stub.
- Integration branch: none. Integration happens on `main` through fakes → real swaps.

## 6. Conflict playbook
| Symptom | Fix |
|---|---|
| Conflict in `contracts/**` | Stop. Both authors + all owners meet for 10 min; one PR wins, the other rebases. Never resolve by "keep both". |
| Conflict in lock file | Take `main`, regenerate, commit. |
| Two members need the same new column/table | The **owner** of that table adds it (Issue `needs:mN`); consumer uses a view or JSON field until then. |
| Alembic "multiple heads" | Expected (one head per member). Use `alembic upgrade heads`. Never `merge` heads unless M1 asks. |
| Same component name in M4's work | Prefix by feature folder, never by person. Keep `packages/ui` additions in separate files; `index.ts` re-exports are appended alphabetically (M4 only). |
| Someone changed an enum value | Revert; enums change only via Contract PR. |
| Test fails because teammate's module changed | Pin to the Protocol + fake; if the real contract broke, file Issue `contract-break` to the owner, not a workaround. |

## 7. Code quality bars (CI enforced)
Python: ruff, mypy strict on `libs/*`, ≥80% line coverage on `libs/*`, property tests (Hypothesis) where noted. TypeScript: strict, ESLint, no `any` in `packages/ui`. Accessibility: axe has 0 serious/critical violations on every route. Performance budgets are in MEMBER_4.
