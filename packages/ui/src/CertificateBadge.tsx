/** Compact badge: "At most X% false (n=…)" for district/block headers */
import type { CSSProperties } from "react";

export interface CertificateBadgeProps {
  upperBound: number;
  nAudits: number;
  confidence?: number;
  className?: string;
  style?: CSSProperties;
}

export function CertificateBadge({
  upperBound,
  nAudits,
  confidence = 0.95,
  className = "",
  style,
}: CertificateBadgeProps) {
  const pct = (upperBound * 100).toFixed(1);
  const good = upperBound <= 0.08;
  return (
    <span
      className={`cb ${good ? "cb-good" : "cb-warn"} ${className}`}
      style={style}
      title={`With ${(confidence * 100).toFixed(0)}% confidence, at most ${pct}% of closures are false (n = ${nAudits})`}
    >
      <span className="cb-mark" aria-hidden>
        {good ? "✓" : "~"}
      </span>
      <span>
        ≤{pct}% false · n={nAudits}
      </span>
      <style>{`
        .cb {
          display: inline-flex;
          align-items: center;
          gap: 0.35rem;
          padding: 0.2rem 0.55rem;
          border-radius: var(--radius-chip, 4px);
          font-size: 0.75rem;
          font-weight: 600;
          font-variant-numeric: tabular-nums;
          font-family: var(--font-body, system-ui, sans-serif);
          border: 1px solid;
        }
        .cb-good {
          color: var(--verified, #1C7A66);
          border-color: color-mix(in srgb, var(--verified) 40%, var(--rule));
          background: color-mix(in srgb, var(--verified) 10%, transparent);
        }
        .cb-warn {
          color: var(--claimed, #C98700);
          border-color: color-mix(in srgb, var(--claimed) 40%, var(--rule));
          background: color-mix(in srgb, var(--claimed) 10%, transparent);
        }
        .cb-mark { font-size: 0.7rem; }
      `}</style>
    </span>
  );
}
