/**
 * CertificateGauge — big statement + visual of upper bound vs fixed-n curve.
 * Bound descends as audits accumulate.
 */
import type { CSSProperties } from "react";

export interface CertificateGaugeProps {
  upperBound: number;
  nAudits: number;
  confidence?: number;
  /** Theoretical curve points { n, bound } for comparison */
  curve?: Array<{ n: number; bound: number }>;
  className?: string;
  style?: CSSProperties;
}

/** Simple Clopper-Pearson-ish illustrative curve for fixed-n 95% upper bound on 0 false */
function defaultCurve(maxN = 200): Array<{ n: number; bound: number }> {
  const pts: Array<{ n: number; bound: number }> = [];
  for (let n = 5; n <= maxN; n += 5) {
    // rough: -ln(0.05)/n for zero observed failures
    pts.push({ n, bound: Math.min(1, -Math.log(0.05) / n) });
  }
  return pts;
}

export function CertificateGauge({
  upperBound,
  nAudits,
  confidence = 0.95,
  curve,
  className = "",
  style,
}: CertificateGaugeProps) {
  const pts = curve ?? defaultCurve(Math.max(200, nAudits + 20));
  const maxN = Math.max(...pts.map((p) => p.n), nAudits);
  const maxB = Math.max(...pts.map((p) => p.bound), upperBound, 0.2);
  const W = 320;
  const H = 120;
  const pad = { t: 8, r: 8, b: 24, l: 36 };
  const iw = W - pad.l - pad.r;
  const ih = H - pad.t - pad.b;

  const x = (n: number) => pad.l + (n / maxN) * iw;
  const y = (b: number) => pad.t + (1 - b / maxB) * ih;

  const path = pts
    .map((p, i) => `${i === 0 ? "M" : "L"} ${x(p.n).toFixed(1)} ${y(p.bound).toFixed(1)}`)
    .join(" ");

  const pct = (upperBound * 100).toFixed(1);

  return (
    <div className={`cg ${className}`} style={style}>
      <p className="cg-statement">
        With <strong>{(confidence * 100).toFixed(0)}%</strong> confidence, at
        most{" "}
        <strong className="cg-bound">{pct}%</strong> of closures in this block
        are false <span className="cg-n">(n = {nAudits})</span>.
      </p>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        width="100%"
        style={{ maxWidth: W, display: "block", marginTop: 12 }}
        role="img"
        aria-label={`Upper bound ${pct}% at ${nAudits} audits`}
      >
        {/* axes */}
        <line
          x1={pad.l}
          y1={pad.t}
          x2={pad.l}
          y2={pad.t + ih}
          stroke="var(--rule, #C6D0CA)"
          strokeWidth={1}
        />
        <line
          x1={pad.l}
          y1={pad.t + ih}
          x2={pad.l + iw}
          y2={pad.t + ih}
          stroke="var(--rule, #C6D0CA)"
          strokeWidth={1}
        />
        {/* curve */}
        <path d={path} fill="none" stroke="var(--ink-soft, #4A5B70)" strokeWidth={1.5} strokeDasharray="4 3" />
        {/* current point */}
        <circle
          cx={x(nAudits)}
          cy={y(upperBound)}
          r={5}
          fill="var(--contour, #9C6B3C)"
          stroke="var(--sheet, #E8EEEA)"
          strokeWidth={2}
        />
        <text x={x(nAudits)} y={y(upperBound) - 10} textAnchor="middle" fontSize={10} fill="var(--contour, #9C6B3C)" fontWeight={600}>
          {pct}%
        </text>
        <text x={pad.l + iw / 2} y={H - 4} textAnchor="middle" fontSize={10} fill="var(--ink-soft, #4A5B70)">
          audits (n)
        </text>
        <text
          x={10}
          y={pad.t + ih / 2}
          textAnchor="middle"
          fontSize={10}
          fill="var(--ink-soft, #4A5B70)"
          transform={`rotate(-90 10 ${pad.t + ih / 2})`}
        >
          upper bound
        </text>
      </svg>
      <style>{`
        .cg {
          font-family: var(--font-body, system-ui, sans-serif);
          font-variant-numeric: tabular-nums;
        }
        .cg-statement {
          font-size: 1.125rem;
          line-height: 1.45;
          color: var(--ink, #14243A);
          margin: 0;
        }
        .cg-bound {
          color: var(--contour, #9C6B3C);
        }
        .cg-n {
          color: var(--ink-soft, #4A5B70);
          font-size: 0.95em;
        }
      `}</style>
    </div>
  );
}
