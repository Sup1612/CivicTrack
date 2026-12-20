# Member 4 — build notes (this drop)

## What you own
`apps/web`, `apps/citizen-pwa`, `packages/ui`, `packages/contracts-ts`

## Run
```bash
pnpm install
pnpm --filter web dev          # http://localhost:3000
pnpm --filter citizen-pwa dev  # http://localhost:5173
```

## Implemented in this scaffold expansion
### packages/ui
- BeliefFill, BeliefRibbon, StateChip
- CertificateBadge, CertificateGauge
- OfflineBanner, SlaClock, TicketTimeline

### apps/web
- App shell + Toposheet tokens (day/night)
- Map-first home with KPI strip + attention ticket
- Ticket detail with timeline, SLA clock, belief ribbon
- Audits with CertificateGauge
- Decision Studio with budget slider + baselines
- Blind-spot list + map placeholder
- Evidence Pack verifier (WebCrypto SHA-256)

### apps/citizen-pwa
- 6-tile fault report
- Offline Dexie queue + exponential backoff flush
- SMS fallback link
- en / kn / hi language picker (persisted)

## Still to build (later weeks)
- MapLibre + deck.gl live layers
- MSW full handler set
- DemoConductor `?demo=1`
- PackVerifier against real zip packs
- Cascade viewer, Asset Passport, VOI tasks
- Storybook stories + Playwright e2e + axe
- Photo compress, GPS gate UX, technician mode screens
