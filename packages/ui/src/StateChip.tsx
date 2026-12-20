/**
 * StateChip — ticket / asset state with texture encoding.
 * CLAIMED_FIXED is visibly different from VERIFIED_CLOSED (hatch vs solid).
 * UNVERIFIED_CLOSED never looks verified.
 */
import type { CSSProperties } from "react";
import type { TicketState } from "@civictrack/contracts-ts";
import { BeliefFill, type BeliefKind } from "./BeliefFill";

export interface StateChipProps {
  state: TicketState | string;
  /** Optional short label override */
  label?: string;
  size?: "sm" | "md";
  className?: string;
  style?: CSSProperties;
}

const STATE_META: Record<
  string,
  { kind: BeliefKind; label: string; tone: "neutral" | "warn" | "good" | "bad" }
> = {
  REPORTED: { kind: "broken", label: "Reported", tone: "bad" },
  TRIAGED: { kind: "claimed", label: "Triaged", tone: "warn" },
  ASSIGNED: { kind: "claimed", label: "Assigned", tone: "warn" },
  IN_REPAIR: { kind: "claimed", label: "In repair", tone: "warn" },
  CLAIMED_FIXED: { kind: "claimed", label: "Claimed fixed", tone: "warn" },
  VERIFYING: { kind: "claimed", label: "Verifying", tone: "warn" },
  VERIFIED_CLOSED: { kind: "verified", label: "Verified closed", tone: "good" },
  REOPENED: { kind: "broken", label: "Reopened", tone: "bad" },
  UNVERIFIED_CLOSED: { kind: "unknown", label: "Closed (unverified)", tone: "neutral" },
};

export function StateChip({
  state,
  label,
  size = "md",
  className = "",
  style,
}: StateChipProps) {
  const meta = STATE_META[state] ?? {
    kind: "unknown" as BeliefKind,
    label: String(state),
    tone: "neutral" as const,
  };
  const display = label ?? meta.label;
  const pad = size === "sm" ? "0.15rem 0.45rem" : "0.25rem 0.6rem";
  const fontSize = size === "sm" ? "0.7rem" : "0.8125rem";

  return (
    <span
      className={`sc sc-${meta.tone} ${className}`}
      style={{ ...style, padding: pad, fontSize }}
      data-state={state}
      data-tone={meta.tone}
    >
      <BeliefFill
        kind={meta.kind}
        style={{
          width: size === "sm" ? 8 : 10,
          height: size === "sm" ? 8 : 10,
          flexShrink: 0,
          borderRadius: 2,
        }}
        aria-hidden
      />
      <span className="sc-label">{display}</span>
      <style>{`
        .sc {
          display: inline-flex;
          align-items: center;
          gap: 0.4rem;
          border-radius: var(--radius-chip, 4px);
          border: 1px solid var(--rule, #C6D0CA);
          background: var(--sheet-raised, #F4F7F4);
          color: var(--ink, #14243A);
          font-family: var(--font-body, "Public Sans", system-ui, sans-serif);
          font-weight: 500;
          letter-spacing: 0.01em;
          white-space: nowrap;
          line-height: 1.2;
        }
        .sc-label {
          font-variant-numeric: tabular-nums;
        }
        .sc-good {
          border-color: color-mix(in srgb, var(--verified, #1C7A66) 45%, var(--rule));
        }
        .sc-warn {
          border-color: color-mix(in srgb, var(--claimed, #C98700) 45%, var(--rule));
        }
        .sc-bad {
          border-color: color-mix(in srgb, var(--broken, #BF3F2B) 45%, var(--rule));
        }
        .sc-neutral {
          border-color: var(--rule, #C6D0CA);
        }
        [data-theme="night"] .sc {
          background: var(--sheet-raised, #16263A);
        }
      `}</style>
    </span>
  );
}
