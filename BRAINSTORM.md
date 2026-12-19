# Brainstorming Session - 2026-12-18
## Session Focus
Dividing CivicTrack (CARE + REACH + FLOW) across four members with zero-conflict ownership.
## Key Insights
- The four seams are architectural: platform spine / truth engine / spatial+decision / experience.
- Pure libraries + thin adapters + fakes let all four work in parallel from day 1.
- Audit certificates must use uniformly random audits only; VOI-targeted audits would bias the bound.
- Anytime-valid bounds are wider than fixed-n bounds (2 false in 84 audits: about 7.3% exact vs about 9.9% betting CS); the PDF's 6.1% example is optimistic.
## Decisions Made
- REASSIGNED becomes an event, not a state (simpler state machine).
- `decisions` split into `ledger_entries` (M1) + `decision_cards` (M3); belief columns moved out of `assets` into `belief_states` (M2).
- PWA cannot read RSRP: send proxies (bars, RTT, effective type); native client is stretch.
- Auto-discovered routers/consumers/jobs so nobody edits shared entrypoints.
## Open Questions
- Which taluk is the pilot site (needs tanks + Water ATMs + coverage gaps)?
- Are IVR/SMS vendor sandboxes available through the college?
- Unit costs for towers/backhaul/power (all placeholders marked [VERIFY]).
- Is M3 realistically able to carry REACH + engine + FLOW? Re-check at week 12.
## Next Actions
- Sprint 0: contract read-through, M1 ships compose + DDL, freeze contracts v0.1 (day 3).
- Each member opens skeleton PR, replaces CODEOWNERS handles, ticks first checklist IDs.
---
