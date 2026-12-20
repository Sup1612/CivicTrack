// OWNER: M4. Generated types live in api.d.ts (run `pnpm --filter @civictrack/contracts-ts gen`). Never hand-edit api.d.ts.
// Canonical string unions mirrored from contracts/python/civictrack_contracts/enums.py (keep identical):
export type TicketState =
  | "REPORTED"
  | "TRIAGED"
  | "ASSIGNED"
  | "IN_REPAIR"
  | "CLAIMED_FIXED"
  | "VERIFYING"
  | "VERIFIED_CLOSED"
  | "REOPENED"
  | "UNVERIFIED_CLOSED";

export type Vote = "works" | "broken";
export type Classification = "no_regret" | "bet" | "marginal";
export type FaultCode =
  | "PUMP_FAILURE"
  | "POWER_FAILURE"
  | "PAYMENT_MODULE"
  | "FILTER_RO"
  | "SOURCE_DRY"
  | "LEAK"
  | "VANDALISM"
  | "OTHER";
export type DelayCause =
  | "none"
  | "parts"
  | "budget"
  | "access"
  | "power"
  | "technician";

export const API_BASE =
  (typeof process !== "undefined" && process.env?.NEXT_PUBLIC_API_BASE) ||
  "http://localhost:8000";

export type BeliefState = {
  object_kind: string;
  object_id: string;
  p_good: number;
  ci_low: number;
  ci_high: number;
  n_effective_votes: number;
  updated_at: string;
  ledger_ref: string | null;
};

export type TicketSummary = {
  id: string;
  asset_id: string;
  state: TicketState;
  fault_code: FaultCode | string;
  severity: number;
  priority: number;
  opened_at: string;
  sla_deadline: string;
  escalation_level: number;
  delay_cause: DelayCause | string;
  assigned_technician_id?: string | null;
  p_good?: number | null;
};

export type AuditCertificate = {
  scope: string;
  population: string;
  n_audits: number;
  n_false_closures: number;
  upper_bound: number;
  confidence: number;
  method: string;
  computed_at: string;
  ledger_ref?: string;
};
