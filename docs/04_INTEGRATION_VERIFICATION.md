# 04 · Integration Verification (after each member says "my part is done")

Per-member checklists prove a slice works *alone*. These scenarios prove the slices work *together*. Each IT scenario is an executable test in `tests/integration/IT_xx_<slug>.py` (marker `integration`, run with `docker compose up -d` then `make verify-all`). The **owner** writes and maintains the test; all listed members must be green for the scenario to pass.

| ID | Scenario | Members | Steps | Pass criteria |
|---|---|---|---|---|
| IT-01 | Report → ticket | M1, M4 | POST report via PWA/QR token with GPS inside radius | ticket `REPORTED→TRIAGED` ≤ 5 s; appears on map via SSE; duplicate report attaches as evidence (no 2nd ticket) |
| IT-02 | Claim ≠ closure | M1, M2, M4 | technician posts proof | state `VERIFYING`; `ticket.claimed_fixed` published; `solicitation.ranked` received ≤ 10 s; UI shows amber CLAIMED |
| IT-03 | Verified close | M1, M2 | two independent `works` votes (different clusters) | `VERIFIED_CLOSED`; `p_good ≥ 0.95`; closure appended to ledger |
| IT-04 | Reopen & escalate | M1, M2, M4 | two `broken` votes | `REOPENED`, `escalation_level+1`; **SLA deadline unchanged**; technician score drops |
| IT-05 | Silence is not consent | M1, M2 | window expires, 0 votes | `UNVERIFIED_CLOSED`, never counted verified; enters audit pool |
| IT-06 | Certificate | M1, M2, M4 | record 40 random audits | `/v1/audits/certificate` returns `upper_bound`; badge renders; ledger verify page shows chain valid; targeted audits do **not** change the bound |
| IT-07 | Offline signal sample | M4, M1, M3 | airplane-mode PWA captures sample, reconnect | exactly one `signal_samples` row (idempotent), consent recorded, calibration job sees it |
| IT-08 | Reachability → QR | M3, M1, M4 | run reach pipeline on seed | `asset_context.reporting_reachability` filled; QR PDF for a blind-spot asset prints nearest signal spot + SMS code |
| IT-09 | Decision → Evidence Pack | M3, M1, M4 | `POST /v1/decisions` (towers) | card has baselines + robustness; ledger entry exists; Evidence Pack zip verifies in the browser and with `scripts/verify_pack.py` |
| IT-10 | VOI loop | M3, M1, M2, M4 | card proposes tasks → volunteer completes → belief updates → rerun | selection frequencies of the flipped candidates move toward 0/1; fewer uncertain items than before |
| IT-11 | SMS fallback | M4, M1 | send SMS `ATM <code> FAULT` via webhook simulator | evidence row `channel=sms`, ticket created, ack SMS queued |
| IT-12 | Two-minute demo | all | run `?demo=1` script on seed-42 | every beat of PDF §11.1 succeeds without manual DB edits, 3 consecutive runs |
| IT-13 | Contract drift | M1 | `make openapi && git diff --exit-code` | no diff; TS types regenerate clean; all fixtures parse |
| IT-14 | Statistical integrity | M2, M3 | grep + test | no production code reads `truth_*`; certificate excludes `audit_kind=targeted` |
| IT-15 | Scale smoke | all | seed 10 000 assets, 300 000 evidence rows, 1 000 000 cells | p95 API ≤ 400 ms on dashboards; tiles ≤ 300 ms; verification event→decision p95 ≤ 2 s; decision run ≤ 60 s |

## Release gates
- **Gate A (T0 done, ~W10):** IT-01..06, 11, 13, 14 green on synthetic + go/no-go (a) from the project doc.
- **Gate B (T1 done, ~W14):** IT-07..10 green; go/no-go (b).
- **Gate C (pilot-ready, ~W15):** IT-12, 15 green; ethics approval in hand; consent flow audited by M1+M4.
- **Gate D (final, ~W20):** all IT green; README quick-start works from a clean clone in < 15 min.

## "Done" protocol for a member
1. Run `./scripts/verify_member.sh mN` → all automated checks pass.
2. Tick every manual item in your member file's checklist (each has an ID).
3. Post the output + ticked list in the PR "Done: Mn" with a 2-min screen recording of your slice working against **real** neighbours where handoffs have landed.
4. Another member runs your "reviewer's shortcut" (last section of each member file) and signs off.
