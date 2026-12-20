/**
 * TicketTimeline — state machine events with texture-aware markers.
 * Reopen shows "SLA clock not reset".
 */
import type { CSSProperties, ReactNode } from "react";
import { StateChip } from "./StateChip";
import type { TicketState } from "@civictrack/contracts-ts";

export interface TimelineEvent {
  id: string;
  at: string;
  state?: TicketState | string;
  title: string;
  detail?: ReactNode;
  kind?: "report" | "assign" | "claim" | "vote" | "reopen" | "verify" | "note";
}

export interface TicketTimelineProps {
  events: TimelineEvent[];
  className?: string;
  style?: CSSProperties;
}

const KIND_COLOR: Record<string, string> = {
  report: "var(--broken, #BF3F2B)",
  assign: "var(--water, #2D7396)",
  claim: "var(--claimed, #C98700)",
  vote: "var(--ink-soft, #4A5B70)",
  reopen: "var(--broken, #BF3F2B)",
  verify: "var(--verified, #1C7A66)",
  note: "var(--rule, #C6D0CA)",
};

export function TicketTimeline({
  events,
  className = "",
  style,
}: TicketTimelineProps) {
  return (
    <ol className={`tt ${className}`} style={style}>
      {events.map((ev, i) => {
        const color = KIND_COLOR[ev.kind ?? "note"] ?? KIND_COLOR.note;
        const isClaim = ev.kind === "claim" || ev.state === "CLAIMED_FIXED";
        return (
          <li key={ev.id} className="tt-item">
            <div className="tt-rail">
              <span
                className={`tt-dot ${isClaim ? "tt-dot-hatch" : ""}`}
                style={{
                  background: isClaim ? undefined : color,
                  borderColor: color,
                }}
              />
              {i < events.length - 1 && <span className="tt-line" />}
            </div>
            <div className="tt-body">
              <div className="tt-head">
                <strong>{ev.title}</strong>
                {ev.state && (
                  <StateChip state={ev.state} size="sm" className="tt-chip" />
                )}
                <time className="tt-time" dateTime={ev.at}>
                  {new Date(ev.at).toLocaleString("en-IN", {
                    day: "numeric",
                    month: "short",
                    hour: "2-digit",
                    minute: "2-digit",
                  })}
                </time>
              </div>
              {ev.detail && <div className="tt-detail">{ev.detail}</div>}
            </div>
          </li>
        );
      })}
      <style>{`
        .tt {
          list-style: none;
          margin: 0;
          padding: 0;
          font-family: var(--font-body, system-ui, sans-serif);
        }
        .tt-item {
          display: flex;
          gap: 0.75rem;
          min-height: 3rem;
        }
        .tt-rail {
          display: flex;
          flex-direction: column;
          align-items: center;
          width: 16px;
          flex-shrink: 0;
        }
        .tt-dot {
          width: 12px;
          height: 12px;
          border-radius: 50%;
          border: 2px solid;
          flex-shrink: 0;
          margin-top: 4px;
        }
        .tt-dot-hatch {
          background-image: repeating-linear-gradient(
            135deg,
            var(--claimed, #C98700) 0 2px,
            transparent 2px 4px
          );
          background-color: color-mix(in srgb, var(--claimed) 25%, transparent);
        }
        .tt-line {
          flex: 1;
          width: 2px;
          background: var(--rule, #C6D0CA);
          margin: 2px 0;
        }
        .tt-body {
          flex: 1;
          padding-bottom: 1rem;
        }
        .tt-head {
          display: flex;
          flex-wrap: wrap;
          align-items: center;
          gap: 0.5rem;
          font-size: 0.9375rem;
        }
        .tt-time {
          margin-left: auto;
          font-size: 0.75rem;
          color: var(--ink-soft, #4A5B70);
          font-variant-numeric: tabular-nums;
        }
        .tt-detail {
          margin-top: 0.25rem;
          font-size: 0.8125rem;
          color: var(--ink-soft, #4A5B70);
          line-height: 1.4;
        }
        .tt-chip { margin-left: 0; }
      `}</style>
    </ol>
  );
}
