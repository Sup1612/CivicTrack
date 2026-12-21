/**
 * BeliefFill — texture + colour encoding of belief state.
 * Never colour alone (colour-blind + sunlight safe).
 * verified = solid · claimed = diagonal amber hatch · unknown = stipple · broken = vermilion solid
 */
import type { CSSProperties, ReactNode } from "react";

export type BeliefKind = "verified" | "claimed" | "unknown" | "broken";

export interface BeliefFillProps {
  kind: BeliefKind;
  /** 0–1 confidence; affects opacity of the fill */
  confidence?: number;
  className?: string;
  style?: CSSProperties;
  children?: ReactNode;
  /** Accessible label — required when used as a standalone indicator */
  "aria-label"?: string;
}

const KIND_CLASS: Record<BeliefKind, string> = {
  verified: "bf-verified",
  claimed: "bf-claimed",
  unknown: "bf-unknown",
  broken: "bf-broken",
};

export function BeliefFill({
  kind,
  confidence = 1,
  className = "",
  style,
  children,
  "aria-label": ariaLabel,
}: BeliefFillProps) {
  const opacity = Math.max(0.35, Math.min(1, confidence));
  return (
    <span
      className={`bf ${KIND_CLASS[kind]} ${className}`}
      style={{ ...style, opacity }}
      role={ariaLabel ? "img" : undefined}
      aria-label={ariaLabel}
      data-belief={kind}
    >
      {children}
      <style>{`
        .bf {
          display: inline-block;
          border-radius: var(--radius-chip, 4px);
          min-width: 0.75rem;
          min-height: 0.75rem;
        }
        .bf-verified {
          background: var(--verified, #1C7A66);
        }
        .bf-claimed {
          background-color: color-mix(in srgb, var(--claimed, #C98700) 25%, transparent);
          background-image: repeating-linear-gradient(
            135deg,
            var(--claimed, #C98700) 0 3px,
            transparent 3px 7px
          );
        }
        .bf-unknown {
          background-color: color-mix(in srgb, var(--unknown, #8A97A6) 20%, transparent);
          background-image: radial-gradient(var(--unknown, #8A97A6) 1px, transparent 1.2px);
          background-size: 6px 6px;
        }
        .bf-broken {
          background: var(--broken, #BF3F2B);
        }
      `}</style>
    </span>
  );
}
