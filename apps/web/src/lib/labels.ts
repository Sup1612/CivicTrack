export const ASSET_CLASSES: Record<string, string> = {
  water_atm: "Water ATM",
  handpump: "Hand pump",
  streetlight: "Streetlight",
  toilet: "Public toilet",
};

export const FAULTS: Record<string, string> = {
  PUMP_FAILURE: "Pump not working",
  POWER_FAILURE: "No power",
  PAYMENT_MODULE: "Payment / coin issue",
  FILTER_RO: "Dirty water / filter",
  SOURCE_DRY: "No water at source",
  LEAK: "Leak",
  VANDALISM: "Damaged / vandalised",
  OTHER: "Other problem",
};

export const STATE_LABEL: Record<string, string> = {
  REPORTED: "New",
  TRIAGED: "Awaiting assignment",
  ASSIGNED: "Assigned",
  IN_REPAIR: "In repair",
  CLAIMED_FIXED: "Fix submitted",
  VERIFYING: "Awaiting citizen confirmation",
  VERIFIED_CLOSED: "Resolved (confirmed)",
  REOPENED: "Reopened",
  UNVERIFIED_CLOSED: "Closed (unconfirmed)",
};

export const OPEN_STATES = ["REPORTED", "TRIAGED", "ASSIGNED", "IN_REPAIR", "CLAIMED_FIXED", "VERIFYING", "REOPENED"];

export function shortId(id: string): string {
  return id.replace(/-/g, "").slice(0, 8).toUpperCase();
}

export function when(iso?: string | null): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}
