/**
 * BeliefRibbon — the signature visual of CivicTrack.
 * Thin horizontal strip: posterior as a marker, 95% CI as a band.
 * Appears on every asset, ticket, cell and edge.
 */
import type { CSSProperties } from "react";
import { BeliefFill, type BeliefKind } from "./BeliefFill";

export interface BeliefRibbonProps {
  /** Posterior P(good) in [0,1] */
  pGood: number | null | undefined;
  /** Lower bound of 95% CI */
  ciLow?: number | null;
  /** Upper bound of 95% CI */
  ciHigh?: number | null;
  /** Effective sample size / vote count (shown as small caption when provided) */
  nEffective?: number | null;
  /** Optional override for texture kind; otherwise derived from pGood + CI width */
  kind?: BeliefKind;
  /** Compact mode for dense lists */
  size?: "sm" | "md";
  className?: string;
  style?: CSSProperties;
  /** Show numeric posterior */
  showValue?: boolean;
  /** Label for screen readers */
  label?: string;
}

function deriveKind(p: number | null | undefined, width: number): BeliefKind {
  if (p == null || Number.isNaN(p)) return "unknown";
  if (width > 0.45) return "unknown";
  if (p >= 0.75) return "verified";
  if (p <= 0.35) return "broken";
  return "claimed";
}

export function BeliefRibbon({
  pGood,
  ciLow,
  ciHigh,
  nEffective,
  kind: kindProp,
  size = "md",
  className = "",
  style,
  showValue = true,
  label = "Belief",
}: BeliefRibbonProps) {
  const p = pGood == null || Number.isNaN(pGood) ? null : Math.max(0, Math.min(1, pGood));
  const lo = ciLow == null ? null : Math.max(0, Math.min(1, ciLow));
  const hi = ciHigh == null ? null : Math.max(0, Math.min(1, ciHigh));
  const width = lo != null && hi != null ? hi - lo : 1;
  const kind = kindProp ?? deriveKind(p, width);

  const h = size === "sm" ? 10 : 14;
  const markerW = size === "sm" ? 3 : 4;

  const bandLeft = lo != null ? `${lo * 100}%` : "0%";
  const bandWidth = lo != null && hi != null ? `${(hi - lo) * 100}%` : "100%";
  const markerLeft = p != null ? `calc(${p * 100}% - ${markerW / 2}px)` : "50%";

  const valueText =
    p == null ? "—" : `${Math.round(p * 100)}%`;
  const ciText =
    lo != null && hi != null
      ? `${Math.round(lo * 100)}–${Math.round(hi * 100)}%`
      : "wide";

  return (
    <div
      className={`br ${className}`}
      style={style}
      role="img"
      aria-label={`${label}: ${valueText} (95% interval ${ciText}${
        nEffective != null ? `, n≈${nEffective.toFixed(1)}` : ""
      })`}
      data-belief={kind}
    >
      <div className="br-track" style={{ height: h }}>
        {/* CI band */}
        <div
          className="br-band"
          style={{
            left: bandLeft,
            width: bandWidth,
            opacity: kind === "unknown" ? 0.45 : 0.7,
          }}
        />
        {/* Posterior marker */}
        {p != null && (
          <div
            className="br-marker"
            style={{
              left: markerLeft,
              width: markerW,
              height: h + 4,
              top: -2,
            }}
          />
        )}
        {/* Texture overlay for unknown/claimed */}
        {(kind === "unknown" || kind === "claimed") && (
          <BeliefFill
            kind={kind}
            confidence={0.55}
            style={{
              position: "absolute",
              inset: 0,
              borderRadius: 2,
              opacity: 0.35,
              pointerEvents: "none",
            }}
          />
        )}
      </div>
      {showValue && (
        <div className="br-meta">
          <span className="br-value">{valueText}</span>
          {lo != null && hi != null && (
            <span className="br-ci">{ciText}</span>
          )}
          {nEffective != null && (
            <span className="br-n">n≈{nEffective.toFixed(1)}</span>
          )}
        </div>
      )}
      <style>{`
        .br {
          display: flex;
          flex-direction: column;
          gap: 0.25rem;
          min-width: 4.5rem;
          font-family: var(--font-body, "Public Sans", system-ui, sans-serif);
          font-variant-numeric: tabular-nums;
        }
        .br-track {
          position: relative;
          width: 100%;
          background: color-mix(in srgb, var(--rule, #C6D0CA) 55%, transparent);
          border-radius: 2px;
          overflow: hidden;
        }
        .br-band {
          position: absolute;
          top: 0;
          bottom: 0;
          background: var(--ink-soft, #4A5B70);
          border-radius: 2px;
        }
        .br-marker {
          position: absolute;
          background: var(--ink, #14243A);
          border-radius: 1px;
          box-shadow: 0 0 0 1px var(--sheet, #E8EEEA);
          z-index: 2;
        }
        .br-meta {
          display: flex;
          gap: 0.5rem;
          align-items: baseline;
          font-size: 0.75rem;
          line-height: 1.2;
          color: var(--ink-soft, #4A5B70);
        }
        .br-value {
          font-weight: 600;
          color: var(--ink, #14243A);
          font-size: 0.8125rem;
        }
        .br-ci, .br-n {
          opacity: 0.85;
        }
        [data-theme="night"] .br-marker {
          box-shadow: 0 0 0 1px var(--sheet, #0F1B2B);
        }
      `}</style>
    </div>
  );
}
