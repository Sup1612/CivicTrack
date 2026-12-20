import Link from "next/link";
import {
  BeliefRibbon,
  StateChip,
  BeliefFill,
  CertificateBadge,
} from "@civictrack/ui";
import ticketFixture from "@/fixtures/ticket.claimed_fixed.json";
import beliefFixture from "@/fixtures/belief_state.asset.json";
import certFixture from "@/fixtures/audit_certificate.block.json";
import reachFixture from "@/fixtures/reachability_list.json";

export default function Home() {
  const ticket = ticketFixture as {
    id: string;
    state: string;
    p_good: number;
    fault_code: string;
    priority: number;
    delay_cause: string;
  };
  const belief = beliefFixture as {
    p_good: number;
    ci_low: number;
    ci_high: number;
    n_effective_votes: number;
  };
  const cert = certFixture as {
    n_audits: number;
    upper_bound: number;
    confidence: number;
    scope: string;
  };
  const reach = reachFixture as Array<{
    asset_id: string;
    reporting_reachability: number;
    below_threshold: boolean;
  }>;
  const invisible = reach.filter((r) => r.below_threshold).length;

  return (
    <main className="relative">
      {/* Map-first canvas placeholder */}
      <div
        className="relative h-[min(52vh,420px)] w-full overflow-hidden border-b border-[var(--rule)]"
        style={{
          background: `
            radial-gradient(ellipse 80% 60% at 30% 40%, color-mix(in srgb, var(--water) 12%, transparent), transparent),
            radial-gradient(ellipse 50% 40% at 70% 60%, color-mix(in srgb, var(--contour) 8%, transparent), transparent),
            linear-gradient(180deg, var(--sheet-raised), var(--sheet))
          `,
        }}
      >
        {/* Stylised map grid */}
        <svg
          className="absolute inset-0 h-full w-full opacity-[0.35]"
          aria-hidden
        >
          <defs>
            <pattern id="grid" width="40" height="40" patternUnits="userSpaceOnUse">
              <path
                d="M 40 0 L 0 0 0 40"
                fill="none"
                stroke="var(--rule)"
                strokeWidth="0.5"
              />
            </pattern>
          </defs>
          <rect width="100%" height="100%" fill="url(#grid)" />
        </svg>

        {/* Floating asset pins */}
        <div className="absolute left-[22%] top-[38%]">
          <AssetPin kind="claimed" label="ATM · claimed" />
        </div>
        <div className="absolute left-[48%] top-[52%]">
          <AssetPin kind="verified" label="ATM · verified" />
        </div>
        <div className="absolute left-[65%] top-[28%]">
          <AssetPin kind="broken" label="ATM · reported" />
        </div>
        <div className="absolute left-[38%] top-[68%]">
          <AssetPin kind="unknown" label="low evidence" />
        </div>

        <div className="absolute bottom-4 left-4 right-4 flex flex-wrap items-end justify-between gap-3">
          <div>
            <p className="text-xs font-medium uppercase tracking-wider text-[var(--ink-soft)]">
              Chikkaballapur district
            </p>
            <h1 className="font-[family-name:var(--font-display)] text-2xl font-semibold tracking-tight text-[var(--ink)] sm:text-3xl">
              Live belief map
            </h1>
          </div>
          <CertificateBadge
            upperBound={cert.upper_bound}
            nAudits={cert.n_audits}
            confidence={cert.confidence}
          />
        </div>
      </div>

      <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
        {/* KPI strip */}
        <section className="mb-8 grid grid-cols-2 gap-3 sm:grid-cols-4">
          <Kpi label="Open tickets" value="14" hint="3 overdue" />
          <Kpi label="Verified closure" value="87%" hint="this month" />
          <Kpi label="MTTR" value="18h" hint="median" />
          <Kpi
            label="Invisible ATMs"
            value={String(invisible)}
            hint="below reach threshold"
            accent
          />
        </section>

        <div className="grid gap-6 lg:grid-cols-5">
          {/* Reading column */}
          <div className="space-y-6 lg:col-span-3">
            <article className="rounded-[var(--radius-panel)] border border-[var(--rule)] bg-[var(--sheet-raised)] p-5 shadow-[0_1px_0_color-mix(in_srgb,var(--ink)_4%,transparent)]">
              <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-sm font-semibold uppercase tracking-wider text-[var(--ink-soft)]">
                  Attention · claimed fixed
                </h2>
                <Link
                  href={`/tickets/${ticket.id}`}
                  className="text-sm font-medium text-[var(--contour)] no-underline hover:underline"
                >
                  Open ticket →
                </Link>
              </div>
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <StateChip state={ticket.state} />
                    <span className="text-xs text-[var(--ink-soft)]">
                      {ticket.fault_code.replace(/_/g, " ")}
                    </span>
                  </div>
                  <p className="mt-2 max-w-md text-sm text-[var(--ink-soft)]">
                    Technician claimed fixed. Waiting for neighbour
                    confirmations — not closed yet.
                  </p>
                </div>
                <div className="w-full max-w-[200px]">
                  <BeliefRibbon
                    pGood={ticket.p_good}
                    ciLow={belief.ci_low}
                    ciHigh={belief.ci_high}
                    nEffective={belief.n_effective_votes}
                    size="sm"
                  />
                </div>
              </div>
              <dl className="mt-4 grid grid-cols-3 gap-3 border-t border-[var(--rule)] pt-4 text-sm">
                <div>
                  <dt className="text-[var(--ink-soft)]">Priority</dt>
                  <dd className="font-semibold tabular-nums">
                    {ticket.priority.toFixed(2)}
                  </dd>
                </div>
                <div>
                  <dt className="text-[var(--ink-soft)]">Delay</dt>
                  <dd className="font-semibold capitalize">{ticket.delay_cause}</dd>
                </div>
                <div>
                  <dt className="text-[var(--ink-soft)]">Texture</dt>
                  <dd className="flex items-center gap-2">
                    <BeliefFill kind="claimed" style={{ width: 14, height: 14 }} />
                    claimed
                  </dd>
                </div>
              </dl>
            </article>

            <article className="rounded-[var(--radius-panel)] border border-[var(--rule)] bg-[var(--sheet-raised)] p-5">
              <h2 className="mb-3 text-sm font-semibold uppercase tracking-wider text-[var(--ink-soft)]">
                Legend · belief textures
              </h2>
              <div className="flex flex-wrap gap-4 text-sm">
                {(
                  [
                    ["verified", "Verified"],
                    ["claimed", "Claimed"],
                    ["unknown", "Low evidence"],
                    ["broken", "Broken / reported"],
                  ] as const
                ).map(([k, label]) => (
                  <div key={k} className="flex items-center gap-2">
                    <BeliefFill kind={k} style={{ width: 18, height: 18 }} />
                    {label}
                  </div>
                ))}
              </div>
              <p className="mt-3 text-xs text-[var(--ink-soft)]">
                Belief is never colour alone — hatch and stipple keep it readable
                in sunlight and for colour-blind users.
              </p>
            </article>
          </div>

          {/* Side rail */}
          <aside className="space-y-4 lg:col-span-2">
            <div className="rounded-[var(--radius-panel)] border border-[var(--rule)] bg-[var(--sheet-raised)] p-5">
              <h2 className="mb-2 text-sm font-semibold uppercase tracking-wider text-[var(--ink-soft)]">
                Audit certificate
              </h2>
              <p className="text-[0.95rem] leading-snug">
                At most{" "}
                <strong className="tabular-nums text-[var(--contour)]">
                  {(cert.upper_bound * 100).toFixed(1)}%
                </strong>{" "}
                false closures{" "}
                <span className="text-[var(--ink-soft)]">
                  (n = {cert.n_audits})
                </span>
              </p>
              <Link
                href="/audits"
                className="mt-3 inline-block text-sm font-medium text-[var(--contour)] no-underline hover:underline"
              >
                Full certificate →
              </Link>
            </div>

            <div className="rounded-[var(--radius-panel)] border border-[var(--rule)] bg-[var(--sheet-raised)] p-5">
              <h2 className="mb-2 text-sm font-semibold uppercase tracking-wider text-[var(--ink-soft)]">
                Quick links
              </h2>
              <ul className="space-y-2 text-sm">
                <li>
                  <Link
                    href="/decisions"
                    className="text-[var(--ink)] no-underline hover:text-[var(--contour)]"
                  >
                    Decision Studio — tower siting
                  </Link>
                </li>
                <li>
                  <Link
                    href="/blind-spots"
                    className="text-[var(--ink)] no-underline hover:text-[var(--contour)]"
                  >
                    Blind-spot map — invisible ATMs
                  </Link>
                </li>
                <li>
                  <Link
                    href="/verify"
                    className="text-[var(--ink)] no-underline hover:text-[var(--contour)]"
                  >
                    Evidence Pack verifier
                  </Link>
                </li>
              </ul>
            </div>
          </aside>
        </div>
      </div>
    </main>
  );
}

function Kpi({
  label,
  value,
  hint,
  accent,
}: {
  label: string;
  value: string;
  hint: string;
  accent?: boolean;
}) {
  return (
    <div className="rounded-[var(--radius-panel)] border border-[var(--rule)] bg-[var(--sheet-raised)] px-4 py-3">
      <p className="text-xs text-[var(--ink-soft)]">{label}</p>
      <p
        className={`mt-0.5 text-2xl font-semibold tabular-nums tracking-tight ${
          accent ? "text-[var(--contour)]" : "text-[var(--ink)]"
        }`}
      >
        {value}
      </p>
      <p className="text-xs text-[var(--ink-soft)]">{hint}</p>
    </div>
  );
}

function AssetPin({
  kind,
  label,
}: {
  kind: "verified" | "claimed" | "unknown" | "broken";
  label: string;
}) {
  return (
    <div className="group relative flex flex-col items-center">
      <BeliefFill
        kind={kind}
        style={{
          width: 22,
          height: 22,
          borderRadius: 999,
          boxShadow: "0 0 0 3px var(--sheet), 0 2px 8px rgba(20,36,58,0.2)",
        }}
        aria-label={label}
      />
      <span className="pointer-events-none absolute -bottom-6 whitespace-nowrap rounded bg-[var(--ink)] px-1.5 py-0.5 text-[10px] text-[var(--sheet)] opacity-0 transition-opacity group-hover:opacity-100">
        {label}
      </span>
    </div>
  );
}
