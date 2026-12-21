# MEMBER 2 · Belief, Verification & Audit Intelligence
**Role in one line:** you build the *truth engine*: turning noisy human evidence into a calibrated belief about the real state of every asset, deciding when a repair may close, proving how often the official record is wrong (audit certificate), and producing the synthetic world + evaluation harness that proves the whole system works. This is the project's research contribution.
Read first: `docs/02_CONTRACTS.md`, `docs/03_NAMING_AND_MERGE_RULES.md`. Project PDF sections: 1, 3.4, 3.6 (scores), 3.7 (failure model), 9, 13.1(3), 15 (go/no-go a).

---
## 1. What "done" looks like
On a synthetic district with known truth, your protocol closes tickets with a measured false-closure rate near the configured α while needing few votes; the audit certificate's upper bound is **valid under adversarial collusion** (coverage ≥ 95%); technician scores are fair and shrunk; the failure model ranks risky assets; M3 can draw scenario worlds from your beliefs; the open benchmark reproduces every number from a seed.

## 2. You own (exclusive write access)
| Kind | Items |
|---|---|
| Folders | `libs/ct_belief/`, `libs/ct_synth/`, `data/synthetic/`, `services/api/app/domains/{verification,audit,scoring}/`, `services/api/migrations/versions/m2/` |
| Tables | `belief_states, rater_reliability, solicitations, audits, audit_certificates, technician_scores, asset_hazards` |
| Routes | `/v1/belief/*, /v1/verification/*, /v1/audits/*, /v1/scores/*, /v1/risk/*` |
| Events you **produce** | `verification.decided, solicitation.ranked, belief.updated, audit.sampled, certificate.published` |
| Events you **consume** | `evidence.added, ticket.claimed_fixed, ticket.state_changed, audit.recorded, volunteer_task.completed` |
| Interfaces you implement | `VerificationEngine`, `BeliefSampler`, `AuditService`, `SyntheticWorldBuilder` |
| Interfaces you call | `Ledger.append` (M1) for certificates and sampling seeds |
| Celery jobs | `domains/*/jobs.py` (M1's `celery_app` auto-discovers them): `reliability_refit_job` (nightly), `audit_sample_job` (daily), `certificate_job` (hourly), `hazard_refit_job` (weekly), `tech_score_job` (nightly) |

## 3. Tech stack (and why)
| Concern | Choice | Reason |
|---|---|---|
| Core maths | **NumPy, SciPy** (`special`, `optimize`, `stats`), pandas | small, testable, no GPU |
| Survival | **lifelines** (Weibull AFT, Cox PH) | standard, interpretable |
| Property tests | **Hypothesis** | statistical invariants as code |
| Simulation | NumPy `Generator(PCG64(seed))`, discrete-event loop, `shapely`/`geopandas` for geometry, Copernicus GLO-30 tile (real DEM) with a synthetic fractal DEM fallback | determinism + realism |
| Experiment tracking | **MLflow** (compose profile `ml`), figures via matplotlib | paper results reproducible |
| Typing | mypy `--strict` on `libs/ct_belief`, Pydantic contract models in/out | |
| API adapters | FastAPI routers/consumers inside the API service (thin) | libs stay pure |

## 4. Inputs and outputs
### Inputs
| From | What | Where |
|---|---|---|
| M1 | `evidence` rows with `integrity_weight`, `flags`, `cluster_key`; `ticket.claimed_fixed` (window end); ticket history for technician scores; `audit.recorded` results | table + stream |
| M3 | cell/edge priors (`coverage_cells.p_model`, `flow_edges.recon_conf`) — read-only | tables |
| M1 | `raters` (class), `technicians` (skills), `assets` (install_date, class, source_type) | tables |
### Outputs
| To | What | Where |
|---|---|---|
| M1 | `verification.decided` (close_verified / reopen_escalate / request_more), `solicitation.ranked`, `audit.sampled`, `certificate.published`; stats for Passport (`asset_stats`) | stream, library |
| M3 | `belief_states` + `belief.updated`; `BeliefSampler.draw`; `/v1/risk/preventive-candidates`; synthetic bundle v1/v2 | table, Protocol, route, files |
| M4 | `BeliefState`, posterior history, `AuditCertificate`, scores, delay-cause mix | routes |
| All | `data/synthetic/seed-42/` bundle + `make seed` data; the evaluation harness and its result JSON | files |

## 5. Detailed specification
### 5.1 Belief model (shared by assets, flow edges, cells)
`belief_states.p_good` means: asset working · flow edge clear · cell has signal. Per-kind adapters turn evidence into **votes** (`works` = good):
| Kind | Evidence → vote mapping (configurable in `ct_belief/config/evidence_map.yaml`) |
|---|---|
| asset | `citizen_report` → `broken`; `citizen_confirmation.vote`; technician proof → prior shift only (never a vote) |
| edge | volunteer photo classed blocked/clear (human label by task completer, M4 UI) → broken/works; `satellite_change` evidence → vote with its own tpr/fpr class `satellite` |
| cell | signal sample: `rsrp_dbm ≥ -110` or (`bars_reported ≥ 2`) or (`effective_type` in {3g,4g} and `rtt_ms ≤ 400`) → works; else broken |
Expose `ct_belief.evidence_map.sample_to_vote(SignalSampleIn) -> Vote` (pure function; M3 imports it for calibration labels).
Prior: asset in service → `p_prior` from last verified state decayed with hazard (`asset_hazards`); edge → `recon_conf` ; cell → model prior from M3. Credible interval via Beta approximation `Beta(p·n_eff+1, (1−p)·n_eff+1)` (document as approximation; `ci_low/ci_high` = 2.5/97.5 percentiles). Write `belief_states`, append `ledger_ref` only for decisions that close tickets. Publish `belief.updated` when `|Δp_good| ≥ 0.05` or CI crosses 0.5.
### 5.2 Verification protocol (the contribution)
For ticket in `VERIFYING`:
```
L0   = logit(p_claim)                           p_claim = (7 + ok)/(10 + n_claims)  # Beta(7,3) shrinkage on the technician's *verified* history
LLR_i(works)  = ln(tpr_i / fpr_i)
LLR_i(broken) = ln((1-tpr_i) / (1-fpr_i))
effective votes: group by cluster_key -> one vote per cluster (mean LLR inside cluster)
L = L0 + sum_c  integrity_weight_c * LLR_c  * f_c          # f_c = 0.25 for tech_linked, 0.5 for reporter_linked flags, else 1
L += silence_llr * min(n_unanswered_solicitations, 5)      # silence_llr = -0.1 (weak, never positive)
p_good = sigmoid(L)
close_verified   if p_good >= 1 - alpha   and n_effective_votes >= min_votes (=2)
reopen_escalate  if p_good <= beta
request_more     otherwise
alpha = 0.05 (max false-close prob)  beta = 0.10 (max false-reopen prob)   # configurable in `ct_belief/config/verification.yaml`
```
Golden numbers (tpr .9, fpr .2, p_claim .7): two `works` → L=3.8555, p=0.9792 → close · two `broken` → L=−3.3116, p=0.0352 → reopen · one `broken` → p=0.226 → request more. These are in `libs/ct_belief/tests/test_spec_verification.py`; they must pass unchanged.
Design notes you must document in code: (1) Bayesian posterior threshold gives P(B | closed) ≤ α **only if the model is right**; the audit certificate is what keeps this honest. (2) Silence is never a positive vote. (3) A single vote can never close (`min_votes`).
**Solicitation ranking** (`rank_solicitation`): candidates = original reporter(s), nearby verifiers within 500 m, water_mitras. `priority = posterior_width × P(respond) × independence_gain`, `P(respond)` from per-class Beta response rates learnt from solicitation history, `independence_gain = 1` if the target's cluster is unseen on this ticket else 0.2. Return top 3, widest-posterior tickets first (M1 throttles delivery).
### 5.3 Rater reliability (Dawid-Skene)
- Binary Dawid-Skene EM: latent truth per ticket, per-rater `(tpr, fpr)`. Priors by rater class (`citizen`, `water_mitra`, `auditor`, `satellite`): MAP with Beta pseudo-counts, strength 10, so sparse raters stay near class prior. Constraint `tpr > fpr` (breaks label switching). **Audit outcomes are clamped labels** when available (semi-supervised).
- Cold start until ~200 votes exist: class priors only (`citizen` tpr .80 fpr .25, `water_mitra` .90/.15, `auditor` .97/.03). Refit nightly; store `rater_reliability(rater_id, tpr, fpr, n_votes, updated_at, method)`. Hierarchical partial pooling across panchayats for sparse villages.
- Adversarial handling: raters with ≥10 votes and `tpr−fpr < 0.1` are marked `uninformative` (weight ≈ 0); never delete.
### 5.4 Audit sampling and certificate
**Sampling (`AuditService.sample`)** – the pool = every closed ticket (VERIFIED and UNVERIFIED). Uniform random without replacement **within panchayat strata**, same sampling fraction π in every stratum of a scope (self-weighting; default π = 10%, minimum 3 per stratum). Seed is chosen by `secrets`, **appended to the ledger before sampling** (`kind=audit_seed`) so sampling is verifiable. Emit `audit.sampled`; M1 turns it into an auditor volunteer task. Auditor result arrives via `audit.recorded` → you set `audits.still_broken`.
`audit_kind` rules: only `random` audits feed certificates. Any targeted/VOI audit is stored `targeted` and **excluded** (test IT-14). Never let VOI choose certificate audits.
**Certificate (`AuditService.certificate`)** – false-closure indicator `X_i ∈ {0,1}` (`still_broken` at audit). Anytime-valid **upper** confidence bound on μ = P(false closure) via a betting confidence sequence (Waudby-Smith & Ramdas 2024 “predictable plug-in”; Stark's ALPHA is the alternative [VERIFY citations, choose cleanest]):
```
for m in grid(0,1]:  K_t(m) = prod_{i<=t} (1 - lambda_i (X_i - m)),   0 <= lambda_i <= c/(1-m), c = 0.5
lambda_i = min( sqrt( 2 ln(1/alpha) / (sigma2_{i-1} * i * ln(i+1)) ), c/(1-m) )     # predictable: uses data up to i-1 only
U_t = inf { m : K_t(m) >= 1/alpha }   ;   report  min_{s<=t} U_s   (running min => anytime-valid, monotone tightening)
n = 0  =>  U = 1.0
```
Output `AuditCertificate(scope, population, n_audits, n_false_closures, upper_bound, confidence=0.95, method="betting_cs", computed_at, ledger_ref)`; append to ledger; publish `certificate.published`. Scopes: `panchayat:`, `block:`, `district:`. Populations: `all_closures | verified_closures | unverified_closures`. Rolling-window certificates (e.g. last 90 d) are **separate sequences** (state this in API docs).
**Honest expectations (put in your README):** exact fixed-n bound for 2 false in 84 audits ≈ **7.3%**; the anytime-valid bound is wider (≈ **9.9%** in our reference implementation). The PDF's illustrative "6.1%" is optimistic. The goal is a *valid* bound, not a small one. Show both curves in the paper (anytime-valid vs Clopper-Pearson).
### 5.5 Technician scoring and delay causes
```
expected_i   = logistic model P(first-time verified fix | fault_code, parts_wait_h, distance_m, severity)   # difficulty adjustment
O/E          = observed first-time-verified-fix rate / mean(expected)
shrunk       = (n * rate + 10 * block_mean_rate) / (n + 10)
tech_score   = shrunk_adjusted_by(O/E) * sla_compliance_adj * (1 - reopen_rate_adj)
```
Counted outcomes: **VERIFIED only**. `UNVERIFIED_CLOSED` is excluded both ways. Delays coded `PARTS|BUDGET|ACCESS|POWER` are never blamed on the technician. `panchayats/{id}/delay-cause-mix` = share of delay-hours by cause. Access: technician sees self; panchayat officer sees aggregates (no per-person league table unless `consent_publish=true`).
### 5.6 Failure model and preventive candidates
- Weibull AFT (lifelines) and Cox PH on covariates: age, previous failures (count, last gap), fault-code mix, source_type, season, `pop_served`. Choose by concordance on held-out assets; store `asset_hazards(asset_id, model, risk_30d, expected_downtime_days_if_fail, updated_at)`.
- `ct_belief.reliability.asset_stats(asset_id events)` → MTBF, MTTR, recurring-failure flag (≥ 3 same fault in 90 d), for M1's Passport.
- `GET /v1/risk/preventive-candidates?district_id=` → list of `Candidate`-shaped rows (`kind=preventive_visit`, cost from config, payload with `risk_30d`, `expected_downtime_days_if_fail`) which **M3's** engine optimises (you do not run the optimiser).
### 5.7 `BeliefSampler.draw(beliefs, n, seed) → bool[n, K]`
Draw `p_k ~ Beta(p·n_eff+1,(1−p)·n_eff+1)` per object then Bernoulli. Deterministic for fixed seed. Optionally accept a `correlation_groups` argument (objects in same cascade share a latent factor) — stretch; default independent. Vectorised: 100 scenarios × 50 000 objects < 2 s.
### 5.8 Synthetic district generator (`libs/ct_synth`) and the open benchmark
- Deterministic (`seed`) discrete-event simulation of 180 days. Entities: 4 blocks / 30 panchayats / ≈ 400 habitations (lognormal population, Beta deprivation) / 150 Water ATMs placed near habitations / 8 technicians / 3 000 raters.
- Truth processes: asset failures Weibull(k≈1.3, scale by covariates); technician repair success p=0.85, **false-claim rate 15%**; raters' true `tpr~Beta(8,2)`, `fpr~Beta(2,8)`; 5% always-works (colluders), 3% spammers; response probability higher when asset broken (anger bias) and when asked by IVR callback; towers with Hata+shadowing truth over a real or fractal DEM; (v2) tank cascade with known `truth_blocked` edges.
- Bundle layout = `docs/02_CONTRACTS.md §7`. Fields `truth_*` are **evaluation-only**: add `tests/test_no_truth_leak.py` that greps `services/` and non-eval `libs/` for `truth_` and fails.
- **Evaluation harness** (`ct_synth/eval/`, CLI `python -m ct_synth.eval run --seed 42 --out results/`): replays the world through verification, dispatch policies (M1's hooks), preventive policies, and writes JSON + figures + MLflow runs for:
| Module | Metrics | Baselines (must be implemented) |
|---|---|---|
| Verification | false-closure rate vs votes needed; time to verified close; false-reopen rate; audit-bound tightness vs n | technician claim closes; single-reporter confirm; unweighted majority vote |
| Dispatch | median/p90 time to repair; SLA breaches; population-weighted downtime | FIFO; nearest technician; severity only |
| Preventive | avoided downtime-days per visit | random; oldest-asset-first |
| Loop (with M3) | verifications needed to reach target ranking accuracy with VOI vs random | random verification |
- **Adversarial scenarios** (must exist): `collusion` (30% of votes from one cluster allied with the technician), `low_participation` (response rate ÷ 4), `remote_spam`. Show that the *posterior* can be fooled but the *certificate remains valid*.
- Release as the open benchmark: `docs/benchmark.md`, seed table, expected numbers ± tolerance.

## 6. Folder structure you create/maintain
```
libs/ct_belief/src/ct_belief/{verification,dawid_skene,audit,sampling,reliability,scoring,evidence_map,config/*.yaml}.py
libs/ct_belief/tests/{test_spec_verification,test_verification_props,test_dawid_skene_recovery,test_audit_coverage,test_sampling_uniform,test_sampler_determinism}.py
libs/ct_synth/src/ct_synth/{world,geography,assets,technicians,raters,failures,signal,flow,io,eval/{run,metrics,baselines,figures}}.py
services/api/app/domains/verification/{router,schemas,models,repository,service,consumer,jobs}.py
services/api/app/domains/audit/{router,schemas,models,repository,service,consumer,jobs}.py
services/api/app/domains/scoring/{router,schemas,models,repository,service,jobs}.py
services/api/migrations/versions/m2/m2_<ts>_<slug>.py     data/synthetic/.gitkeep (bundles are generated, not committed)
tests/integration/IT_03_verified_close.py IT_04_reopen.py IT_06_certificate.py IT_14_statistical_integrity.py
```
## 7. Week plan
| Weeks | Deliver | Exit check |
|---|---|---|
| S0 | math notes (1 page), generator design, repo skeleton, contract review | H0 |
| 3–4 | synthetic v1 (assets, raters, tickets, evidence) → **H2 early** (M1 needs it for seed) | `make seed` works |
| 5–6 | `verification.evaluate` + golden tests; evidence→vote mapping; v2 flow graph → **H9** | M2-V01…V08 |
| 7–8 | consumers (`evidence.added`, `claimed_fixed`), solicitation, belief writes, `verification.decided` live → **H4** | IT-02..05 |
| 9–10 | Dawid-Skene, audit sampler, certificate (**H8**), `BeliefSampler` (**H6**) | M2-V09…V20, IT-06 |
| 11–14 | tech scores, delay-cause mix, failure model, eval harness + baselines, adversarial scenarios | M2-V21…V30 |
| 15–18 | pilot: reliability from real votes, first real certificate, error analysis | Gate C |
| 18–20 | paper results, benchmark release | Gate D |

## 8. Testing strategy
- **Spec tests** already in repo (remove `xfail`). Property tests (Hypothesis): permutation invariance of votes; adding a `works` vote never lowers `p_good`; adding a `broken` vote never raises it; duplicating a vote within one cluster does not change `L`; `tpr=fpr` votes carry zero information; probabilities stay in (0,1) for extreme inputs (no overflow; use `log1p`/`logaddexp`).
- Dawid-Skene recovery on synthetic: RMSE of tpr/fpr < 0.05 with ≥ 5 000 votes; with audit clamps, < 0.03.
- **Coverage simulation** for the certificate: 10 000 runs, true μ ∈ {0.01, 0.05, 0.2}, stopping at every n ≤ 300: fraction of runs where the bound ever falls below μ must be ≤ 5% (expect ≈ 0%). Also test monotone tightening and `n=0 ⇒ 1.0`.
- Sampling uniformity: χ² test over 1 000 seeds; the seed is in the ledger before the sample.
- Determinism: same seed ⇒ byte-identical bundle (spec test exists).

## 9. ✅ Verification checklist (automated via `./scripts/verify_member.sh m2`; manual items marked ✋)
| ID | Check | How to verify | Pass |
|---|---|---|---|
| M2-V01 | Golden verification numbers | `pytest libs/ct_belief -k spec_verification` | 4/4 pass, no xfail left |
| M2-V02 | Property tests | `pytest libs/ct_belief -k props` (≥ 500 examples each) | green |
| M2-V03 | Numerical stability | votes with tpr=0.999, fpr=0.001, 200 votes | no NaN/inf; p in (0,1) |
| M2-V04 | Independence | 5 votes same `cluster_key` | `n_effective_votes == 1` |
| M2-V05 | Silence | 0 votes, 5 unanswered solicitations | `request_more`; p_good ≤ prior |
| M2-V06 | Min votes | 1 reliable `works` vote with p_claim .95 | still `request_more` |
| M2-V07 | Flags down-weight | same votes flagged `tech_linked` | p_good strictly lower than unflagged |
| M2-V08 | Evidence→vote map | 20 cases in `evidence_map` table test | all as specified |
| M2-V09 | Dawid-Skene recovery | `pytest -k dawid_skene_recovery` | RMSE < 0.05 at about 200 votes/rater; within 1.2× of the oracle (audit-clamped cases are reported separately) |
| M2-V10 | Label switching / uninformative raters | adversarial raters 30% | `tpr-fpr < 0.25` marks an uninformative rater; catches all always-works raters with about 2% honest false flags in the measured setup |
| M2-V11 | Certificate coverage | `pytest -k audit_coverage` | violation rate ≤ 5% for all μ |
| M2-V12 | Certificate edge cases | n=0, all false, none false | 1.0 / ≤1.0 / small & decreasing in n |
| M2-V13 | Random audits only | insert 20 `targeted` + 20 `random`; certificate | uses only 20 (IT-14) |
| M2-V14 | Sampling verifiable | check ledger shows `audit_seed` before `audit.sampled` | true; re-running with same seed reproduces sample |
| M2-V15 | Sampling uniform | χ² uniformity test | p > 0.01 |
| M2-V16 | ✋ Certificate honesty note | README shows CP vs betting bound for 2/84 | numbers ≈ 7.3% / ≈ 9.9% (±0.5) |
| M2-V17 | BeliefSampler | determinism + marginal check (mean of draws ≈ p_good ± 0.02 at n=2000) | pass; 100×50 000 < 2 s |
| M2-V18 | Consumers idempotent | replay `evidence.added` ×3 | one `verification.decided` effect, belief unchanged after replays |
| M2-V19 | End-to-end with M1 | run IT-02, IT-03, IT-04, IT-05 | green; reopen keeps SLA (M1 side) |
| M2-V20 | Endpoint contract | all routes return contract models; fixtures replaced by real data | `X-CT-Stub` header absent |
| M2-V21 | Technician fairness | technician with 30 `PARTS`-delayed tickets vs same without | scores equal within 0.02 |
| M2-V22 | Shrinkage | technician with 2 tickets | deviation from block mean is bounded by `n/(n+S)` of the unshrunk gap (`S=10`); typical observed sample is within 10%, worst case about 22% |
| M2-V23 | Score privacy | officer without consent requests per-person ranking | aggregates only (403 on ranking) |
| M2-V24 | Failure model | held-out concordance on synthetic | ≥ 0.55 and within 0.05 of the generator oracle; recurring-failure flag matches rule |
| M2-V25 | Preventive candidates | route returns ≥ 20 candidates with `risk_30d` | valid `Candidate` models |
| M2-V26 | Synthetic determinism | spec test + CLI twice | identical sha256 of bundle |
| M2-V27 | No truth leak | `pytest -k no_truth_leak` | green |
| M2-V28 | Baselines and go/no-go | `python -m ct_synth.eval run --seed 42` | protocol false-closure ≤ 0.06 and median votes ≤ 3; beats claim-closes and single-reporter with non-overlapping 95% CIs; no worse than majority by >0.005 in any scenario; beats majority under remote spam with non-overlapping CIs; certificate coverage ≥95% |
| M2-V29 | Adversarial: collusion | harness scenario `collusion` | posterior false-close may exceed α, **certificate coverage ≥ 95%** and its bound rises |
| M2-V30 | Reproducibility | `make bench` on clean clone | figures + JSON regenerate identically |
| M2-V31 | ✋ Docs | `docs/verification_math.md` (derivations), `docs/benchmark.md` | peer reviewed by M3 |
| M2-V32 | Typing/coverage | `mypy --strict libs/ct_belief`; coverage ≥ 80% | pass |
Go/no-go is measured across five seeds (42–46) in `results/summary.json`: protocol false-close ≤0.06; median votes ≤3; claim-closes and single-reporter baselines have non-overlapping worse 95% CIs; protocol is no worse than majority by more than 0.005 in any scenario and is significantly better under remote spam; certificate coverage is ≥0.95 in each reported population/scenario and tightens monotonically. The original fixed 3×/10×/1.5× ratios are not supported by the measured design and are retired.

## 10. Merge-conflict notes
- You never write `tickets`, `evidence`, `assets`, `raters`, `technicians` (M1) or M3's tables. You *read* them. State changes happen only via events M1 consumes.
- `belief_states` is yours only; M3 reads it (and may call `BeliefSampler`), M1 reads it for dispatch.
- Config files (`ct_belief/config/*.yaml`) are yours; changing α/β defaults is announced in chat because M1's tests quote golden numbers.
- You edit `libs/ct_synth` output layout **only through a contract PR** (`02_CONTRACTS.md §7`); M1's loader and M3's tests depend on it.

## 11. Your moment in the 2-minute demo
0:40 judge confirms "still broken" → reopen + escalation with the posterior shown · **1:00 the audit badge: "With 95% confidence, at most x% of closures in this block are false (n audits)"**. That is the memorable moment; the numbers must be real.

## 12. Risks
| Risk | Mitigation |
|---|---|
| Model misspecification fools the posterior | certificate is model-free; show collusion experiment |
| Sparse votes (low participation) | hierarchical priors; solicitation by widest posterior; report response rates honestly |
| Bound looks "bad" (wide) | explain anytime-validity; show CP curve; more audits tighten it |
| Time sink in the generator | v1 minimal (assets, raters, tickets); realism features after H2 |

## 13. Reviewer's shortcut (30 minutes for a teammate)
`uv run pytest libs/ct_belief libs/ct_synth -q` → `python -m ct_synth.eval run --seed 42 --out /tmp/r` and open the figure of false-closure vs votes → open `/v1/audits/certificate?scope=district:demo` and compare `upper_bound` with the README's CP number → run scenario `collusion` and confirm the certificate still covers.


---
## 14. Measured results and corrections (read this before the checklist)
The checklist above was written before the code existed. Running it corrected several targets (details and numbers: `PARTS.md`, `results/summary.json`):
| Item | Original target | What the data showed | Now |
|---|---|---|---|
| M2-V09 Dawid-Skene | RMSE < 0.05 at 5 000 votes | an oracle knowing every true label gets fpr RMSE ~0.06 at ~80 votes/rater (only ~25 votes land on broken tickets) | RMSE < 0.05 at ~200 votes/rater and within 1.2× of the oracle |
| M2-V10 | uninformative if tpr-fpr < 0.1 | prior shrinkage keeps an always-"works" rater's gap near 0.2 | threshold 0.25: 100% of always-works raters caught, ~2% of honest flagged |
| M2-V22 | 2-ticket technician within 10% of block mean | max shift is n/(n+S) of the gap (S = 10) | typical sample within 10%, worst case within 22% |
| M2-V24 | concordance ≥ 0.65 | the generator's own hazard caps it near 0.6 (oracle 0.584) | within 0.05 of oracle and ≥ 0.55 |
| Go/no-go (a) | beat majority by 1.5× | tie on a clean world; 2× better under remote spam; equal under collusion | beat claim-closes and single-reporter with non-overlapping 95% CIs; never worse than majority; certificate valid everywhere |
| Audit sampler | stratified, min 3 per panchayat | the floor breaks equal-probability sampling | per-closure Bernoulli, seed on the ledger first, each closure considered once |
| BeliefSampler | Beta(p*n_eff+1, ...) | biased toward 0.5 when evidence is thin | mean-preserving Beta(p*k, (1-p)*k), k = n_eff + 2 |
