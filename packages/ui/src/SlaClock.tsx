/** SLA countdown / overdue clock for tickets. */
import type { CSSProperties } from "react";

export interface SlaClockProps {
  deadline: string | Date;
  now?: string | Date;
  className?: string;
  style?: CSSProperties;
}

function formatRemaining(ms: number): string {
  const abs = Math.abs(ms);
  const h = Math.floor(abs / 3_600_000);
  const m = Math.floor((abs % 3_600_000) / 60_000);
  if (h >= 48) {
    const d = Math.floor(h / 24);
    return `${d}d ${h % 24}h`;
  }
  return `${h}h ${m.toString().padStart(2, "0")}m`;
}

export function SlaClock({
  deadline,
  now,
  className = "",
  style,
}: SlaClockProps) {
  const end = typeof deadline === "string" ? new Date(deadline) : deadline;
  const current = now
    ? typeof now === "string"
      ? new Date(now)
      : now
    : new Date();
  const ms = end.getTime() - current.getTime();
  const overdue = ms < 0;
  const label = overdue
    ? `Overdue ${formatRemaining(ms)}`
    : `${formatRemaining(ms)} left`;

  return (
    <span
      className={`sla ${overdue ? "sla-over" : "sla-ok"} ${className}`}
      style={style}
      title={end.toISOString()}
    >
      <span className="sla-icon" aria-hidden>
        {overdue ? "!" : "⏱"}
      </span>
      {label}
      <style>{`
        .sla {
          display: inline-flex;
          align-items: center;
          gap: 0.3rem;
          font-size: 0.8125rem;
          font-weight: 600;
          font-variant-numeric: tabular-nums;
          font-family: var(--font-body, system-ui, sans-serif);
          padding: 0.15rem 0.5rem;
          border-radius: var(--radius-chip, 4px);
        }
        .sla-ok {
          color: var(--ink-soft, #4A5B70);
          background: color-mix(in srgb, var(--rule) 40%, transparent);
        }
        .sla-over {
          color: var(--broken, #BF3F2B);
          background: color-mix(in srgb, var(--broken) 12%, transparent);
        }
        .sla-icon { font-size: 0.75rem; }
      `}</style>
    </span>
  );
}
