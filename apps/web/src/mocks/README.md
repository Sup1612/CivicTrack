# MSW handlers (M4)

Wire MSW here so `NEXT_PUBLIC_MOCKS=1 pnpm dev` serves every screen from
`contracts/fixtures/*` with zero network.

Suggested layout:
- `browser.ts` — `setupWorker(...handlers)`
- `handlers.ts` — one handler per OpenAPI path, returning fixture JSON
- `server.ts` — for Node/Playwright

Toggle real API per-endpoint with an allow-list once backends land.
