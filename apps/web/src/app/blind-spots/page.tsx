import Link from "next/link";
import reachFixture from "@/fixtures/reachability_list.json";

export default function BlindSpotsPage() {
  const items = reachFixture as Array<{
    asset_id: string;
    reporting_reachability: number;
    below_threshold: boolean;
    best_fallback_channel: string;
    nearest_signal_spot: { lon: number; lat: number } | null;
    nearest_signal_spot_distance_m: number | null;
  }>;
  const invisible = items.filter((i) => i.below_threshold);

  return (
    <main className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
      <Link
        href="/"
        className="text-sm text-[var(--ink-soft)] no-underline hover:text-[var(--ink)]"
      >
        ← District map
      </Link>

      <header className="mt-4 mb-8 border-b border-[var(--rule)] pb-6">
        <h1 className="font-[family-name:var(--font-display)] text-[length:var(--step-2)] font-semibold tracking-tight">
          Blind spots
        </h1>
        <p className="mt-1 max-w-prose text-sm text-[var(--ink-soft)]">
          Places where citizens cannot reliably report.{" "}
          <strong className="text-[var(--ink)]">{invisible.length}</strong> Water
          ATMs below the reachability threshold.
        </p>
      </header>

      {/* Map placeholder */}
      <div
        className="mb-8 flex h-48 items-center justify-center rounded-[var(--radius-panel)] border border-[var(--rule)]"
        style={{
          background:
            "radial-gradient(ellipse at 40% 50%, color-mix(in srgb, var(--broken) 10%, transparent), var(--sheet-raised))",
        }}
      >
        <p className="text-sm text-[var(--ink-soft)]">
          MapLibre gap-map layer · tiles from Martin
        </p>
      </div>

      <h2 className="mb-3 text-sm font-semibold uppercase tracking-wider text-[var(--ink-soft)]">
        Invisible assets
      </h2>
      <ul className="space-y-3">
        {items.map((item) => (
          <li
            key={item.asset_id}
            className={`rounded-[var(--radius-panel)] border bg-[var(--sheet-raised)] p-4 ${
              item.below_threshold
                ? "border-[color-mix(in_srgb,var(--broken)_35%,var(--rule))]"
                : "border-[var(--rule)]"
            }`}
          >
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                <p className="font-mono text-xs text-[var(--ink-soft)]">
                  {item.asset_id.slice(0, 13)}…
                </p>
                <p className="mt-1 text-sm">
                  Reachability{" "}
                  <strong className="tabular-nums">
                    {(item.reporting_reachability * 100).toFixed(0)}%
                  </strong>
                  {item.below_threshold && (
                    <span className="ml-2 rounded-[var(--radius-chip)] bg-[color-mix(in_srgb,var(--broken)_15%,transparent)] px-1.5 py-0.5 text-xs font-semibold text-[var(--broken)]">
                      invisible
                    </span>
                  )}
                </p>
              </div>
              <div className="text-right text-sm text-[var(--ink-soft)]">
                <p>
                  Fallback:{" "}
                  <span className="font-medium text-[var(--ink)]">
                    {item.best_fallback_channel}
                  </span>
                </p>
                {item.nearest_signal_spot_distance_m != null && (
                  <p className="tabular-nums">
                    Nearest signal{" "}
                    {Math.round(item.nearest_signal_spot_distance_m)} m
                  </p>
                )}
              </div>
            </div>
          </li>
        ))}
      </ul>

      <div className="mt-8 rounded-[var(--radius-panel)] border border-[var(--rule)] bg-[var(--sheet-raised)] p-4">
        <p className="text-sm text-[var(--ink-soft)]">
          “Which tower closes the most?” runs M3 reach optimisation — wire from
          Decision Studio when backends land.
        </p>
      </div>
    </main>
  );
}
