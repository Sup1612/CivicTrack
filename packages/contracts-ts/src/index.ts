// OWNER: M4. Generated types live in api.d.ts (run `pnpm --filter @civictrack/contracts-ts gen`). Never hand-edit api.d.ts.
// Canonical string unions mirrored from contracts/python/civictrack_contracts/enums.py (keep identical):
export type TicketState = "REPORTED" | "TRIAGED" | "ASSIGNED" | "IN_REPAIR" | "CLAIMED_FIXED" | "VERIFYING" | "VERIFIED_CLOSED" | "REOPENED" | "UNVERIFIED_CLOSED";
export type Vote = "works" | "broken";
export type Classification = "no_regret" | "bet" | "marginal";
export const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "http://localhost:8000";
