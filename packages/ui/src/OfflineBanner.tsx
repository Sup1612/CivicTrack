/** Offline / pending-queue banner for PWA and web. */
import type { CSSProperties, ReactNode } from "react";

export interface OfflineBannerProps {
  online: boolean;
  pending?: number;
  message?: ReactNode;
  className?: string;
  style?: CSSProperties;
}

export function OfflineBanner({
  online,
  pending = 0,
  message,
  className = "",
  style,
}: OfflineBannerProps) {
  if (online && pending === 0) return null;
  return (
    <div
      role="status"
      aria-live="polite"
      className={`ob ${online ? "ob-pending" : "ob-offline"} ${className}`}
      style={style}
    >
      {!online ? (
        <>
          <span className="ob-dot" aria-hidden />
          Offline · reports save on this device
          {pending > 0 ? ` · ${pending} waiting` : ""}
        </>
      ) : (
        <>
          <span className="ob-dot ob-dot-pulse" aria-hidden />
          Sending {pending} queued report{pending === 1 ? "" : "s"}…
        </>
      )}
      {message}
      <style>{`
        .ob {
          display: flex;
          align-items: center;
          gap: 0.5rem;
          padding: 0.5rem 0.75rem;
          border-radius: var(--radius-panel, 10px);
          font-size: 0.875rem;
          font-weight: 500;
          font-family: var(--font-body, system-ui, sans-serif);
        }
        .ob-offline {
          background: color-mix(in srgb, var(--claimed, #C98700) 16%, transparent);
          border: 1px solid color-mix(in srgb, var(--claimed) 50%, var(--rule));
          color: var(--ink, #14243A);
        }
        .ob-pending {
          background: color-mix(in srgb, var(--water, #2D7396) 12%, transparent);
          border: 1px solid color-mix(in srgb, var(--water) 40%, var(--rule));
        }
        .ob-dot {
          width: 8px;
          height: 8px;
          border-radius: 50%;
          background: var(--claimed, #C98700);
          flex-shrink: 0;
        }
        .ob-dot-pulse {
          background: var(--water, #2D7396);
          animation: ob-pulse 1.2s ease-in-out infinite;
        }
        @keyframes ob-pulse {
          0%, 100% { opacity: 1; }
          50% { opacity: 0.35; }
        }
        @media (prefers-reduced-motion: reduce) {
          .ob-dot-pulse { animation: none; }
        }
      `}</style>
    </div>
  );
}
