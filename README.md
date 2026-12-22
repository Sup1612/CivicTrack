# CivicTrack: Verified Infrastructure Intelligence for Rural India
*Dept of CSE, BMSIT&M · Societal Project 2026-27.* "Complaint closed" becomes "repair verified", then the district learns where the next rupee fixes the most.

## Quick start
```bash
cp .env.example .env
make setup          # uv sync + pnpm install
make up             # postgis, redis, minio, api, consumers, worker
make bootstrap      # the region in config/region.json + an `admin` login (asks for a password). No sample data.
pnpm --filter web dev            # Service Desk  http://localhost:3000  (staff and technicians)
pnpm --filter citizen-pwa dev    # Citizen app   http://localhost:5173  (scan a QR, file a complaint)
open http://localhost:8000/docs  # API reference
```
`make seed` still loads the synthetic district for tests and benchmarks; do not run it on a real deployment.

## The complaint workflow
1. **Assets & QR** (Service Desk): click the map where an asset stands, save it, download its QR sticker (PNG) and
   put it on the asset.
2. **Citizen app**: scan the sticker with the phone camera, or upload a picture of it, or type the short code; pick
   what is wrong and submit. Optionally note the mobile signal there (feeds *Coverage gaps*).
3. **Complaints** (Service Desk): the complaint appears within seconds; assign it to someone from **Team**.
4. **My jobs** (technician login): accept, then upload a photo taken at the asset. The job cannot be marked fixed
   without a photo and its location (from the photo's GPS tag or the device).
5. **Citizen app**: people scanning the QR are asked "Is it working now?". Enough independent "yes" answers close
   the complaint as resolved; "no" answers reopen it.

The map uses Esri World Imagery and OpenStreetMap (no API key). The region outline in `config/region.json` is
approximate; replace `boundary` with the official village boundary when available.

## Who owns what
| Member | Slice | Your file |
|---|---|---|
| M1 | Platform, Registry & Ticket Operations | `docs/members/MEMBER_1_PLATFORM_AND_TICKET_OPS.md` |
| M2 | Belief, Verification & Audit Intelligence | `docs/members/MEMBER_2_BELIEF_VERIFICATION_AUDIT.md` |
| M3 | Spatial Intelligence & Decision Engine | `docs/members/MEMBER_3_SPATIAL_AND_DECISION_ENGINE.md` |
| M4 | Experience: Web, PWA & Design System | `docs/members/MEMBER_4_EXPERIENCE_WEB_PWA_DESIGN.md` |
Read in this order: `docs/00_OVERVIEW.md` → `01_TEAM_SPLIT.md` → `02_CONTRACTS.md` → `03_NAMING_AND_MERGE_RULES.md` → your member file → `04_INTEGRATION_VERIFICATION.md`.

## Repo layout
```
contracts/            shared enums, models, events, interfaces, fakes, fixtures, OpenAPI   (ALL approve changes)
libs/ct_belief ct_synth        M2 pure libraries      libs/ct_engine ct_reach ct_flow   M3 pure libraries
services/api/app/     core/ workers/ (M1) · domains/{registry,ticketing,channels} M1 · {verification,audit,scoring} M2 · {reach,flow,decisions} M3
apps/web apps/citizen-pwa packages/ui packages/contracts-ts     M4
infra/ scripts/ docker-compose.yml Makefile .github/            M1
tests/contract (all) · tests/integration (IT-xx, owners in doc 04)
```
## Verify your part
`./scripts/verify_member.sh m1|m2|m3|m4` (automated) + tick the manual checklist in your member file. Cross-member scenarios: `docs/04_INTEGRATION_VERIFICATION.md`.

M2's synthetic benchmark reports a 2.58% false-closure rate (95% CI 1.89–3.52%) over five seeds, with median 2 votes. Its anytime-valid audit certificate met ≥95% coverage in the checked baseline and collusion populations; see [`docs/benchmark.md`](docs/benchmark.md) and [`docs/verification_math.md`](docs/verification_math.md) for methods, caveats, and reproduction.

## First 15 minutes for every member
1. Replace `@M1_GITHUB`…`@M4_GITHUB` in `.github/CODEOWNERS`; enable branch protection on `main`.
2. `make setup && uv run pytest -m "not integration"` (spec tests show as xfail until you implement them; remove the marker as each passes).
3. Create branch `m<N>/chore/skeleton` and read your member file end to end.
