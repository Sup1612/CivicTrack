# PARTS.md: what is done, what is left (one part at a time)

Legend: ✅ done and verified by an automated test or run · ⚠ done but with a stated limit · ⏳ not done yet · 🔒 belongs to another member / blocked on them.
Snapshot: **82 automated tests pass** (`libs/ct_belief`, `libs/ct_synth`, `services/api/tests`, `tests/contract`), `ruff check .` clean, `mypy --strict libs/ct_belief` clean, benchmark **22/22** acceptance checks pass.
Reproduce: `pip install -r` the libs listed in each `pyproject.toml`, then from the repo root:
`PYTHONPATH=contracts/python:services/api:libs/ct_belief/src:libs/ct_synth/src python3 -m pytest libs/ct_belief libs/ct_synth services/api/tests tests/contract -q -o addopts=""`

## PART 1 · Contracts + scaffold ✅ (shared)
Done: enums, models, events, interfaces, fakes, fixtures, contract tests, OpenAPI export, compose, CI, CODEOWNERS, member docs. Two additive contract fields added for M2 (`VoteIn.flags`, `VerificationInput.n_unanswered_solicitations`).
Left: ⏳ `docs/02_CONTRACTS.md` still needs the M2 additions written in (see PART 6).

## PART 2 · M2 library `ct_belief` ✅
Done and tested (mypy strict clean, 90–100% coverage per module): sequential verification (golden numbers pass), evidence→vote map, belief update + credible interval, Dawid-Skene EM (priors, audit clamps, label-switch guard), anytime-valid audit certificate (single + vectorised batch), audit samplers (stratified, and per-closure Bernoulli), BeliefSampler (mean-preserving Beta, optional correlation groups), technician scoring (difficulty-adjusted, shrunk), failure model (Weibull AFT vs Cox), asset stats.
Left: ⏳ nothing blocking. Optional: property tests for scoring; importance-weighted certificate for unequal sampling fractions (stretch).

## PART 3 · Synthetic world `ct_synth` ✅
Done: deterministic generator (same seed ⇒ byte-identical bundle), real verification protocol inside the simulation, adversarial scenarios (collusion, low_participation, remote_spam), flow cascades with `truth_blocked`, bundle layout per contract, no-`truth_*`-leak test.
Left: ⚠ no `signal_truth.tif` (documented as M3 tooling); ⏳ the bundle→DB loader is M1's `scripts/seed_synthetic.py` (🔒 M1; M2 tests use a stand-in loader).

## PART 4 · Evaluation harness + benchmark ✅ (⚠ see findings)
Done: verification vs baselines, certificate coverage (incl. collusion), dispatch policies, preventive visits, figures, byte-identical reproducibility (verified by running twice and `cmp`), full 10 000-run anytime-validity simulation.
Measured (5 seeds, `results/`):
- Protocol false closures among verified: **2.6%**; naive "claim closes": ~21%; single reporter: ~6.9%. Both beaten with non-overlapping 95% intervals.
- Against unweighted majority (net margin 2) the protocol **ties on a clean world** (2.6% vs 2.6%), has ~3.7× fewer false reopens, and is **2× better under remote spam** (3.7% vs 7.5%). Under collusion **both are fooled equally (~7.3%)**, which is why the certificate exists.
- Certificate: coverage ≥ 95% in every scenario; 10 000 runs × every stopping time ≤ 300: bound ever fell below truth in 0% / 2.3% / 3.5% of runs (μ = 1% / 5% / 20%). For 2 false in 84 audits: exact fixed-n 7.3% vs anytime-valid 9.9%.
- Failure model concordance 0.577 vs oracle ceiling 0.584 (the process itself caps it near 0.6).
Left: ⏳ VOI-loop evaluation (needs M3's decision engine 🔒); ⏳ `make bench` target and MLflow run (code path exists behind `--mlflow`, never executed here).

## PART 5 · API adapters (verification, audit, scoring) ⚠
Done: SQLAlchemy models + Alembic migration (parity test passes), read-only port onto M1/M3 tables, consumers (`evidence.added`, `ticket.claimed_fixed`, `ticket.state_changed`, `volunteer_task.completed`, `audit.recorded`), Celery jobs with beat schedules, 12 routes with role checks, idempotency (publish only on change), audit seed on ledger before sampling, each closure considered exactly once. **Replay test: 150 synthetic tickets pushed through the real handlers give exactly the same decisions as the offline protocol (0 mismatches).**
Limits: ⚠ tested on **SQLite with stand-in M1/M3 tables**, not PostgreSQL; ⚠ never run against a real Redis stream or Celery worker; ⚠ `deps.py` falls back to dev-header auth and an in-process FakeLedger until M1's `security.py` / `ledger_repo.py` exist; ⚠ `core/db.py` is a minimal M1-owned file I added so domains can persist.
Left: ⏳ run the same tests against PostGIS in docker (`make up`); ⏳ swap fakes for M1's ledger/auth once delivered (🔒 M1).

## PART 6 · Docs and verification report ✅ (verification run pending)
Done: corrected M2 thresholds in the checklist; documented sampler design, mean-preserving Beta parameterisation, additive M2 tables and cross-member columns, and `signal_ok`; added `docs/verification_math.md`, `docs/benchmark.md`, and the README benchmark note; added a plain-Python fallback to `scripts/verify_member.sh` when `uv` is absent.
Left: ⏳ run the automated M2 verifier after installing workspace dependencies. The local environment used to prepare this handoff lacked `pytest-asyncio` and editable workspace imports, so a local test run stopped at collection and is not counted as a pass.

## PART 7 · M2 checklist status (M2-V01…V32)
✅ V01–V15, V17, V18, V21, V23, V25–V27, V29, V32 · ⚠ V16 (numbers documented; re-run needed in user's clone) · ⚠ V19 (replay with stand-in M1 tables; real M1 pending) · ⚠ V20 (routes exercised on SQLite, not PostGIS) · ⚠ V22 and V24 (corrected criteria documented) · ✅ V28 (against measured criteria in `results/summary.json`) · ⚠ V30 (determinism previously checked; `make bench` target missing) · ⚠ V31 (docs added; peer review pending).

## PART 8 · Other members and cross-member work 🔒
- **M1** (platform, tickets, ledger, channels, infra): M2 was exercised against stand-in M1 tables and fallback auth/ledger. Pull M1's branch and verify the M2 migration, auth, ledger and consumers against the delivered core before claiming end-to-end completion.
- **M3** (reach, flow, engine, decision cards): the archive contains pure-library implementations (`ct_reach`, `ct_flow`, `ct_engine`) but their API/integration and VOI-loop evaluation remain separate work. Verify against M3's branch before changing M2 behavior.
- **M4** (web, PWA, design system): app skeleton and design tokens are present; full experience work is separate.
- M2's PostGIS run, `make bench`, MLflow run, and real Redis/Celery worker validation remain open. These require the corresponding stack and/or M1/M3 integration.

Suggested order: create and push the standalone M2 branch → pull M1 and run migration/API checks on PostGIS → pull M4 and run frontend contract checks → coordinate M3 for VOI-loop evaluation and end-to-end decision flow.
