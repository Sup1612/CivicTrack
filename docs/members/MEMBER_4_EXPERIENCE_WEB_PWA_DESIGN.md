# MEMBER 4 · Experience: Web Control Room, Offline PWA & Design System
**Role in one line:** you build everything people see and touch: the citizen's three-tap offline report app, the technician queue, the Panchayat/District control room, the Decision Studio, the audit-certificate and blind-spot views, and the demo mode that wins the jury. You turn four backends into one product that does **not** look like a template.
Read first: `docs/02_CONTRACTS.md`, `docs/03_NAMING_AND_MERGE_RULES.md`. Project PDF sections: 3.1 (client side), 3.7 (Passport UI), 11 (demo), 14 (impact framing), 12 (consent UX).

---
## 1. What "done" looks like
Two apps and one design system, fully working against fixtures from day 1 and real APIs as they land: (a) `apps/citizen-pwa` works offline on a ₹6 000 Android phone in Kannada/Hindi/English, (b) `apps/web` is a map-first control room with Decision Studio, Audit Certificate, Blind-spot map, Cascade viewer, Asset Passport, Evidence Pack verifier and a scripted `?demo=1` mode that runs the 2-minute demo flawlessly.

## 2. You own (exclusive write access)
| Kind | Items |
|---|---|
| Folders | `apps/web/`, `apps/citizen-pwa/`, `packages/ui/`, `packages/contracts-ts/` |
| Tables / routes | none server-side. Only the Next.js BFF `apps/web/src/app/api/*` (cookie ↔ bearer exchange; no business logic) |
| Consumes | every `/v1/*` route, SSE `/v1/stream`, Martin tiles, `contracts/openapi/civictrack.v1.json`, `contracts/fixtures/*` |
| Produces | `EvidenceIn` (reports, votes), `SignalSampleIn`, technician claim, volunteer-task completions, decision requests |

## 3. Tech stack (and why)
| Concern | Choice | Reason |
|---|---|---|
| Control room | **Next.js 15 (App Router), React 19, TypeScript strict** | server components for dashboards, streaming |
| Styling | **Tailwind CSS v4** + our own tokens (`apps/web/src/design/tokens.css`) + **Radix UI primitives** (headless) | accessible behaviour, fully custom look (no stock component-kit look) |
| Maps | **MapLibre GL JS** + **deck.gl 9** (H3 hex / heatmap / arc layers) + **PMTiles** basemap + Martin vector tiles | fast, open, offline-capable basemaps |
| Charts | **visx + d3** (custom: audit-bound curve, efficiency-equity frontier, uncertainty ribbons) | bespoke visuals, not chart-library defaults |
| Motion | **motion** (Framer Motion) | purposeful animation, respects reduced motion |
| Data | **TanStack Query** (server state), **Zustand** (UI state), SSE for live events, **Zod** for runtime validation of API payloads | |
| Types | `openapi-typescript` from `contracts/openapi/civictrack.v1.json` → `packages/contracts-ts/src/api.d.ts` | one source of truth |
| i18n | **next-intl** (web), **i18next** (PWA): English, Kannada, Hindi | field reality |
| PWA | **Vite + React + vite-plugin-pwa (Workbox) + Dexie (IndexedDB)**; initial JS ≤ 150 KB gzip | low-end phones, weak networks |
| Mocks | **MSW** serving `contracts/fixtures/*` | work in parallel from day 1 |
| Quality | Vitest + Testing Library, **Playwright** e2e, **axe-core**, **Storybook 8**, Lighthouse CI | |

## 4. Inputs and outputs
### Inputs
| From | What | How you get it |
|---|---|---|
| M1 | tickets, assets, passport, dashboards, ledger/Evidence Pack, QR PDFs, tasks, SSE stream | REST + SSE |
| M2 | `BeliefState`, verification posterior history, `AuditCertificate`, scores, delay-cause mix | REST |
| M3 | `DecisionCard`, `ReachabilityItem[]`, gap-map tiles, towers/candidates, flow graph, VOI tasks | REST + vector tiles |
| M1/M2 | `contracts/fixtures/*.json`, OpenAPI JSON | repo |
### Outputs
| To | What |
|---|---|
| M1 | `POST /v1/ingest/report`, `/ingest/confirmation`, `/tickets/{id}/claim-fixed`, `/tasks/{id}/complete` (all with `client_event_id`) |
| M3 | `POST /v1/reach/signal-samples`, `POST /v1/decisions`, rerun with budget slider |
| M2 | votes (via M1), edge/culvert photo labels (via task completion), auditor results (via M1 task) |
| Team | Storybook of shared components (H10), `?demo=1` script, UX feedback issues |

## 5. Detailed specification
### 5.1 Design language: "Toposheet"
Inspired by Survey-of-India toposheets and land-record maps: calm cool-grey "sheet" ground, ink-indigo type, contour-brown accent used sparingly. **Not** a SaaS dashboard: no card-grid-of-metrics home page, no purple gradients, no default component-kit look.
- **Tokens** (already in `tokens.css`): `--sheet --ink --contour --water --verified --claimed --broken --unknown`, two radii (4 px chips / 10 px panels), day theme ("sheet") and night theme ("night field").
- **Type:** display **Bricolage Grotesque**, body **Public Sans** (tabular numerals for all data), Indic fallbacks **Noto Sans Kannada / Devanagari** (test line-height and clipping in Kannada!). Self-host fonts (`@fontsource`), subset Latin + Kannada + Devanagari, `font-display: swap`.
- **Belief is shown as texture + colour, never colour alone** (colour-blind and sunlight safe): *verified* = solid fill · *claimed* = diagonal amber hatch · *unknown/low evidence* = stipple · *broken* = vermilion solid. Confidence = ribbon width.
- **One memorable signature:** the **Uncertainty Ribbon** (`BeliefRibbon`): a thin horizontal strip with the posterior as a marker and the 95% interval as a band; it appears on every asset, ticket, cell and edge. Once users read it, the whole product reads the same way.
- **Layout:** map-first full-bleed canvas with floating "sheets" (panels) that slide in; keyboard-navigable; asymmetric two-column layouts for dashboards (map left, reading column right). Dense-but-calm: generous spacing around numbers, thin rules instead of boxes.
- **Motion:** state changes animate meaning (CLAIMED → hatch fills; REOPENED → ribbon jumps and pulses once; certificate bound *descends* as audits accumulate). ≤ 250 ms, none if `prefers-reduced-motion`.
- **Voice:** plain words (see glossary): "claimed fixed", "confirmed by 2 neighbours", "no one has checked yet". Never "resolved".
### 5.2 Citizen PWA (`apps/citizen-pwa`) — three taps
1. **Scan QR** (opens `/r/<token>` with asset prefilled) or open the home screen icon.
2. **What's wrong?** 6 big icon tiles (Pump, Power, Payment, Filter, No water, Other) + "It's working now" / "Still broken" when a ticket is open. Optional photo (camera, compressed to ≤ 200 KB, client-side).
3. **Send.** Works fully offline: write to Dexie `offline_queue` with `client_event_id` (UUID) → show "Saved. Will send when you have signal" → flush with exponential backoff; Background Sync where supported, `online` event + manual retry elsewhere. If no data for > 60 s offer **"Send by SMS"**: opens `sms:<shortcode>?body=ATM%20<code>%20FAULT` (works without data).
- **GPS gate:** request location, show accuracy; if outside radius still send (flag is server-side) but tell the user plainly.
- **Signal check (5 seconds):** collects `navigator.connection.effectiveType`, an RTT probe (3 pings to `/healthz`), user-selected bars (0–4), GPS → `SignalSampleIn` (`rsrp_dbm` stays `null`: browsers cannot read it). Needs explicit consent screen (purpose, what's stored, how to revoke) → `consent_id`.
- **Confirm repair** flow from an SMS/IVR/push link: big "Works ✔ / Still broken ✘" + photo; thank-you screen showing "your answer reopened this ticket" (feedback loop increases response).
- **Languages:** en/kn/hi picker on first screen, persisted; every string via i18n keys `domain.component.element`.
- **Performance budgets:** LCP ≤ 2.5 s on Moto G-class 3G simulation; initial JS ≤ 150 KB gz; works after airplane-mode reload (service worker precache); Lighthouse PWA ≥ 90, a11y ≥ 95.
- **Technician mode** (same app, role-gated): work queue (priority, SLA clock, delay-cause picker), accept, navigate (geo: link), submit proof (photo + geotag + parts), **big amber "CLAIMED, not closed — waiting for neighbours"** status afterwards.
- **Water Mitra / auditor mode:** task list (signal check, culvert photo, asset recheck, closure audit) with distance, value, offline capture.
### 5.3 Control room (`apps/web`) — screens
| Route | Purpose | Key components |
|---|---|---|
| `/` | **District map home.** Live assets coloured/textured by belief; layer switcher (Assets, Blind spots, Coverage, Towers, Tank cascade) | `MapCanvas`, `LayerDock`, `LiveTicker` (SSE) |
| `/district/[id]` | Summary: MTTR, downtime %, verified-closure rate, certificate badge per block | `KpiStrip`, `CertificateBadge`, `BlockCompare` |
| `/panchayat/[id]` | Active/overdue, delay-cause mix (parts vs budget vs access vs technician), recurring failures, tickets table | `DelayCauseBar`, `TicketTable`, `RecurringList` |
| `/tickets/[id]` | **Ticket timeline** with state machine: CLAIMED vs VERIFIED visibly different, votes as dots on a posterior ribbon, SLA clock, escalation ladder, reopen annotation "clock not reset" | `TicketTimeline`, `PosteriorStrip`, `SlaClock` |
| `/assets/[id]` | **Asset Passport:** history, MTBF/MTTR, failure risk, hash-chain proof list, QR sticker download | `AssetPassport`, `ChainProof` |
| `/audits` | **Audit certificate:** big statement "With 95% confidence, at most x% of closures in this block are false (n = …)"; **CertificateGauge** animates the upper bound descending as n grows, plotted against the exact fixed-n curve; table of audits (random only) | `CertificateGauge`, `AuditTable` |
| `/district/[id]/blind-spots` | Map of where nobody can report; list of N invisible Water ATMs with best fallback + nearest signal spot; "which tower closes the most" button (calls M3) | `BlindSpotMap`, `InvisibleAssetList` |
| `/decisions` | **Decision Studio:** budget slider + equity λ + objective toggle (people & facilities vs village count) → async `POST /v1/decisions` → card: selected actions on map, expected vs p10, **baseline bars**, **no-regret vs bet** list, **efficiency–equity frontier** chart, greedy-vs-exact gap, data versions, ledger hash | `DecisionStudio`, `DecisionCardView`, `BaselineBars`, `FrontierChart`, `RobustnessList` |
| `/cascade` | **Tank-cascade viewer:** graph on map with animated flow, blocked edges hatched, bundles highlighted, greedy vs exact toggle, displaced-household cap slider | `CascadeGraph`, `BundlePicker` |
| `/verify` | **Evidence Pack verifier:** drop a pack zip → re-computes the hash chain **in the browser** (WebCrypto SHA-256, spec in `services/api/app/core/ledger.py`) → green/red per entry | `PackVerifier` |
| `/tasks` | VOI-ranked verification tasks + map; completion status | `TaskList` |
| `/demo` or `?demo=1` | Scripted 2-minute demo runner (see §5.6) | `DemoConductor` |
### 5.4 Shared components (`packages/ui`, each with Storybook stories + a11y test)
`BeliefRibbon`, `BeliefFill` (solid/hatch/stipple), `StateChip`, `CertificateGauge`, `CertificateBadge`, `TicketTimeline`, `PosteriorStrip`, `SlaClock`, `DecisionCardView`, `BaselineBars`, `FrontierChart`, `RobustnessList`, `CascadeGraph`, `MapCanvas`, `LayerDock`, `PackVerifier`, `LanguagePicker`, `OfflineBanner`. Rules: props typed from generated API types; no data fetching inside `packages/ui` (pure presentational); each has loading, empty, error, offline, and long-Kannada-text variants.
### 5.5 Data flow rules
- All server data through generated types + Zod parse at the boundary; unknown fields fail loudly in dev.
- Live updates: SSE `/v1/stream` → invalidate TanStack queries; auto-reconnect with `Last-Event-ID`.
- Auth: BFF exchanges login for httpOnly cookie; never store tokens in localStorage.
- MSW is on by default in dev (`NEXT_PUBLIC_MOCKS=1`) using `contracts/fixtures`; flip to real API per-endpoint with a handler allow-list so partial integration works.
- Always show **confidence with every belief** and the `disclaimer` on every Decision Card.
### 5.6 Demo mode (`?demo=1`)
`DemoConductor` drives the real UI against seeded data with a script (`apps/web/src/demo/script.ts`): 0:00 scan/missed-call → ticket appears · 0:20 technician taps fixed → amber CLAIMED · 0:40 second phone votes broken → reopen + escalation + technician score · 1:00 audit badge · 1:15 blind-spot map + invisible ATMs · 1:30 budget slider → Decision Card with baselines and no-regret list · 1:50 objective toggle picks different towers. A visible presenter timer, a "reset to seed" button (calls M1 `make seed`-equivalent admin route) and offline-safe pre-recorded fallback video loop.
### 5.7 Accessibility, privacy, i18n
- WCAG 2.2 AA: contrast ≥ 4.5:1 in both themes, focus rings, full keyboard operation of maps via list alternatives, `aria-live` for ticket changes, 44 px touch targets, no information by colour alone.
- Consent UX: plain-language screens in 3 languages; revoke button in settings (calls M1); no analytics trackers; no third-party fonts/CDNs at runtime.
- All user-facing text from i18n catalogs; Kannada reviewed by a native speaker before pilot.

## 6. Folder structure you create/maintain
```
apps/web/src/app/{(control-room)/{page.tsx,district/[id]/...,panchayat/[id]/...,tickets/[id]/...,assets/[id]/...,audits,decisions,cascade,verify,tasks},api/*}
apps/web/src/{components,features/{map,tickets,audits,decisions,cascade,verify},lib/{api,sse,i18n,hash},mocks,demo,design}/
apps/web/messages/{en,kn,hi}.json         apps/web/e2e/*.spec.ts         .storybook/
apps/citizen-pwa/src/{routes,features/{report,confirm,signal,technician,tasks},lib/{queue,sms,gps,i18n,api},locales/{en,kn,hi}.json}
packages/ui/src/*.tsx + stories      packages/contracts-ts/src/{api.d.ts (generated),index.ts}
tests/integration/IT_11_sms_fallback.py (with M1)   tests/integration/IT_12_demo.spec.ts
```
## 7. Week plan
| Weeks | Deliver | Exit check |
|---|---|---|
| S0 | design language board (1 page), tokens, fonts, app shells, MSW on fixtures, Storybook up | `pnpm dev` shows real fixture data |
| 3–6 | PWA report + offline queue + SMS fallback, ticket pages, dashboard v0 with live SSE, `BeliefRibbon`, `StateChip` | M4-V01…V12 |
| 7–10 | ticket timeline with votes, technician mode, Asset Passport, **CertificateGauge/Badge** (H8), PackVerifier skeleton | M4-V13…V20 |
| 9–14 | blind-spot map (H5), Decision Studio + frontier + baselines (H7), VOI tasks, signal-check flow | M4-V21…V28 |
| 13–17 | cascade viewer, i18n complete, demo conductor, Evidence Pack verify end-to-end (H11), perf/a11y pass | M4-V29…V35, **H10** |
| 15–18 | pilot: UX fixes, Kannada review, on-device testing | Gate C |
| 18–20 | demo video, polish, jury deck, README screenshots | Gate D |

## 8. Testing strategy
- Component: Vitest + Testing Library; every shared component has Storybook stories (states: default, loading, empty, error, offline, long Kannada text, night theme) and an axe check.
- E2E (Playwright, against MSW then real stack): report offline → reconnect → single ticket; vote flow; budget slider re-solve; verify pack (valid and tampered); language switch; keyboard-only run through `/tickets/[id]`.
- Visual regression: Playwright screenshots for 6 hero screens × 2 themes × 2 viewports.
- Devices: real Android low-end phone + 3G throttling test log in `docs/pwa_field_test.md`.
- Contract: CI step `pnpm gen && git diff --exit-code packages/contracts-ts` after M1's OpenAPI changes.

## 9. ✅ Verification checklist (automated via `./scripts/verify_member.sh m4`; manual items ✋)
| ID | Check | How to verify | Pass |
|---|---|---|---|
| M4-V01 | Types generated | `make ts-types && git diff --exit-code` | no diff |
| M4-V02 | Fixture-first | `NEXT_PUBLIC_MOCKS=1 pnpm dev` | every screen renders with fixtures, no network |
| M4-V03 | Typecheck/lint | `pnpm -r typecheck && pnpm -r lint` | 0 errors, no `any` in `packages/ui` |
| M4-V04 | Offline report | Playwright: airplane mode → report → reconnect | exactly 1 ticket/evidence row (idempotent) |
| M4-V05 | SMS fallback | no-data simulation | `sms:` link prefilled with correct code/grammar |
| M4-V06 | GPS gate UX | deny/low-accuracy/outside radius | user told plainly; report still sent |
| M4-V07 | Photo compression | upload 4 MB photo | ≤ 200 KB sent |
| M4-V08 | PWA installable | Lighthouse PWA | ≥ 90; reload offline works |
| M4-V09 | Perf budgets | Lighthouse CI on PWA home (Moto G, slow 3G) | LCP ≤ 2.5 s; JS ≤ 150 KB gz |
| M4-V10 | i18n coverage | script compares `en/kn/hi` keys | no missing keys; no string literals in components |
| M4-V11 | ✋ Kannada rendering | check long strings in Kannada on device | no clipping/overlap |
| M4-V12 | Consent UX | signal check without consent | blocked; revoke works (calls M1) |
| M4-V13 | State semantics | stories for all 9 `TicketState`s | CLAIMED_FIXED visibly differs from VERIFIED_CLOSED (hatch vs solid) and UNVERIFIED_CLOSED never looks verified |
| M4-V14 | Ribbon honesty | `BeliefRibbon` with CI | band equals `ci_low..ci_high`; unknown = stipple |
| M4-V15 | Ticket timeline | fixture with reopen | shows "SLA clock not reset" + escalation level |
| M4-V16 | SSE live | change ticket state on backend | UI updates ≤ 2 s; reconnect replays |
| M4-V17 | Certificate gauge | feed n=10…200 sequence | bound descends monotonically; shows exact curve comparison; text exact: "With 95% confidence, at most x% … (n = …)" |
| M4-V18 | Certificate truthfulness | targeted audits in data | excluded and labelled; population selector works |
| M4-V19 | Passport | seeded asset | MTBF/MTTR, recurring flag, chain proofs listed |
| M4-V20 | Technician mode | claim flow | shows amber CLAIMED; cannot show "closed" |
| M4-V21 | Blind-spot map | real `/v1/reach/reachability` | invisible assets listed with fallback + nearest signal spot |
| M4-V22 | Tiles | pan/zoom gap map | tiles ≤ 300 ms, no flicker, legend with textures |
| M4-V23 | Decision Studio | move budget slider 10× | re-solve ≤ 5 s each, spinner/skeleton, no stale card shown |
| M4-V24 | Card completeness | card view | baselines, p10, no-regret/bet, equity frontier, gap, data versions, ledger hash, disclaimer all visible |
| M4-V25 | Objective toggle | switch village-count ↔ people&facilities | different towers highlighted; diff summary shown |
| M4-V26 | VOI tasks | open `/tasks` | ranked by value; completing one updates belief ribbon |
| M4-V27 | Evidence Pack verify | valid pack and pack with 1 flipped byte | green / red at exact seq (browser WebCrypto) |
| M4-V28 | Cascade viewer | synthetic cascade | blocked edges hatched; bundle highlight; greedy vs exact toggle; harm cap slider |
| M4-V29 | Accessibility | `axe` in Playwright on all routes × both themes | 0 serious/critical |
| M4-V30 | Keyboard & SR | tab through ticket page; screen reader reads state changes | complete, logical order, live region announcements |
| M4-V31 | Contrast | check tokens both themes | ≥ 4.5:1 text, ≥ 3:1 UI |
| M4-V32 | Reduced motion | OS setting on | no animation, same information |
| M4-V33 | Demo mode | `?demo=1` run 3× | all 7 beats succeed, ≤ 2:00, reset works |
| M4-V34 | ✋ Design review | team + faculty look at 6 hero screens | no template look; signature ribbon visible; sign-off recorded in PR |
| M4-V35 | Visual regression | screenshots baseline | stable, reviewed |
| M4-V36 | Security | tokens never in localStorage; CSP set; no third-party runtime requests | verified in devtools |

## 10. Merge-conflict notes
- You never edit anything in `services/`, `libs/`, `infra/`. Missing data/endpoint? Issue `needs:m1|m2|m3` with the JSON you expect, then keep working on a fixture.
- New fixture you need → contract PR (additive, quick). Fixtures never contain real people.
- `packages/ui/src/index.ts` exports are alphabetical to keep diffs tiny; one component per file.
- Do not hand-edit `api.d.ts`. Do not rename `tiles_*` source ids or CSS tokens without telling everyone (components in the PWA share them).
- If an API changes shape, M1's drift check fails your CI — fix by regenerating types, not by casting.

## 11. Your moment in the 2-minute demo
You *are* the demo: every beat on the timeline is a screen you built. The two things judges remember (audit badge, blind-spot map) must look unmistakably deliberate.

## 12. Risks
| Risk | Mitigation |
|---|---|
| Waiting for backends | fixtures + MSW from day 1; handler allow-list per endpoint |
| Visual polish vs time | build `BeliefRibbon`, `CertificateGauge`, Decision Studio first; everything else uses the same primitives |
| Low-end device performance | budgets enforced in CI; no heavy libs in PWA; deck.gl only in web |
| Indic typography bugs | test on device early (week 4), not week 16 |
| Offline edge cases | idempotency key + queue tests; manual airplane-mode scripts |

## 13. Reviewer's shortcut (30 minutes for a teammate)
`pnpm install && pnpm --filter web dev` → open `/` (fixtures) → open `/tickets/<id>` and `/audits` → switch to Kannada and night theme → on the PWA turn on airplane mode, file a report, turn it off and watch one ticket appear → drop a tampered pack into `/verify` → run `?demo=1`.
