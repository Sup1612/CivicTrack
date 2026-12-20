"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import decisionFixture from "@/fixtures/decision_card.towers.json";

export default function DecisionsPage() {
  const card = decisionFixture as {
    decision_id: string;
    request: {
      budget_inr: number;
      equity_lambda: number;
      objective_variant: string;
      max_items: number;
    };
    actions: Array<{
      candidate_id: string;
      label: string;
      cost_inr: number;
      expected_gain: number;
      p10_gain: number;
      classification: string;
    }>;
    expected_benefit: number;
    p10_benefit: number;
    cost_inr: number;
    baselines: Array<{ name: string; expected_gain: number }>;
    greedy_vs_exact_gap: number;
    disclaimer: string;
  };

  const [budgetCr, setBudgetCr] = useState(card.request.budget_inr / 1e7);
  const [objective, setObjective] = useState<"people_and_facilities" | "village_count">(
    "people_and_facilities"
  );

  // Lightweight client-side filter for demo: lower budget drops the last action
  const visible = useMemo(() => {
    const limit = budgetCr * 1e7;
    let spent = 0;
    const out = [];
    for (const a of card.actions) {
      if (spent + a.cost_inr > limit) continue;
      out.push(a);
      spent += a.cost_inr;
    }
    return out.length ? out : card.actions.slice(0, 1);
  }, [budgetCr, card.actions]);

  const expected = visible.reduce((s, a) => s + a.expected_gain, 0);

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
          Decision Studio
        </h1>
        <p className="mt-1 text-sm text-[var(--ink-soft)]">
          Tower siting · equity λ = {card.request.equity_lambda}
        </p>
      </header>

      {/* Controls */}
      <section className="mb-8 grid gap-4 rounded-[var(--radius-panel)] border border-[var(--rule)] bg-[var(--sheet-raised)] p-5 sm:grid-cols-2">
        <div>
          <label className="text-xs font-semibold uppercase tracking-wider text-[var(--ink-soft)]">
            Budget · ₹{budgetCr.toFixed(1)} Cr
          </label>
          <input
            type="range"
            min={1}
            max={4}
            step={0.1}
            value={budgetCr}
            onChange={(e) => setBudgetCr(Number(e.target.value))}
            className="mt-2 w-full accent-[var(--contour)]"
          />
        </div>
        <div>
          <p className="text-xs font-semibold uppercase tracking-wider text-[var(--ink-soft)]">
            Objective
          </p>
          <div className="mt-2 flex gap-2">
            {(
              [
                ["people_and_facilities", "People & facilities"],
                ["village_count", "Village count"],
              ] as const
            ).map(([id, label]) => (
              <button
                key={id}
                type="button"
                onClick={() => setObjective(id)}
                className={`rounded-[var(--radius-chip)] border px-3 py-1.5 text-sm font-medium ${
                  objective === id
                    ? "border-[var(--contour)] bg-[color-mix(in_srgb,var(--contour)_12%,transparent)] text-[var(--ink)]"
                    : "border-[var(--rule)] bg-transparent text-[var(--ink-soft)]"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
      </section>

      <section className="mb-8 rounded-[var(--radius-panel)] border border-[var(--rule)] bg-[var(--sheet-raised)] p-5">
        <h2 className="mb-3 text-sm font-semibold uppercase tracking-wider text-[var(--ink-soft)]">
          Selected actions
        </h2>
        <ul className="space-y-3">
          {visible.map((a) => (
            <li
              key={a.candidate_id}
              className="flex flex-wrap items-baseline justify-between gap-2 border-b border-[var(--rule)] pb-3 last:border-0 last:pb-0"
            >
              <div>
                <span
                  className="mr-2 inline-block rounded-[var(--radius-chip)] px-2 py-0.5 text-xs font-semibold"
                  style={{
                    background:
                      a.classification === "no_regret"
                        ? "color-mix(in srgb, var(--verified) 18%, transparent)"
                        : "color-mix(in srgb, var(--claimed) 18%, transparent)",
                    color:
                      a.classification === "no_regret"
                        ? "var(--verified)"
                        : "var(--claimed)",
                  }}
                >
                  {a.classification.replace(/_/g, " ")}
                </span>
                <span className="font-medium">{a.label}</span>
              </div>
              <div className="text-sm tabular-nums text-[var(--ink-soft)]">
                ₹{(a.cost_inr / 1e5).toFixed(1)} L · +{a.expected_gain.toFixed(0)}{" "}
                <span className="opacity-70">(p10 {a.p10_gain.toFixed(0)})</span>
              </div>
            </li>
          ))}
        </ul>
      </section>

      <section className="mb-8 grid gap-3 sm:grid-cols-3">
        {[
          ["Expected benefit", expected.toFixed(0)],
          ["p10 benefit", card.p10_benefit.toFixed(0)],
          ["Greedy vs exact", `${(card.greedy_vs_exact_gap * 100).toFixed(1)}%`],
        ].map(([k, v]) => (
          <div
            key={k}
            className="rounded-[var(--radius-panel)] border border-[var(--rule)] bg-[var(--sheet-raised)] p-4"
          >
            <dt className="text-xs text-[var(--ink-soft)]">{k}</dt>
            <dd className="mt-1 text-2xl font-semibold tabular-nums tracking-tight">
              {v}
            </dd>
          </div>
        ))}
      </section>

      <section className="mb-8">
        <h2 className="mb-3 text-sm font-semibold uppercase tracking-wider text-[var(--ink-soft)]">
          Baselines
        </h2>
        <div className="space-y-2">
          {[...card.baselines, { name: "selected", expected_gain: expected }].map(
            (b) => {
              const max = Math.max(
                ...card.baselines.map((x) => x.expected_gain),
                expected
              );
              const pct = max > 0 ? (b.expected_gain / max) * 100 : 0;
              const isSel = b.name === "selected";
              return (
                <div key={b.name} className="flex items-center gap-3 text-sm">
                  <span
                    className={`w-28 shrink-0 capitalize ${
                      isSel ? "font-semibold text-[var(--contour)]" : "text-[var(--ink-soft)]"
                    }`}
                  >
                    {b.name.replace(/_/g, " ")}
                  </span>
                  <div className="h-3 flex-1 overflow-hidden rounded-sm bg-[var(--rule)]">
                    <div
                      className="h-full rounded-sm"
                      style={{
                        width: `${pct}%`,
                        background: isSel ? "var(--contour)" : "var(--water)",
                      }}
                    />
                  </div>
                  <span className="w-14 text-right tabular-nums">
                    {b.expected_gain.toFixed(0)}
                  </span>
                </div>
              );
            }
          )}
        </div>
      </section>

      <p className="rounded-[var(--radius-panel)] border border-[var(--rule)] bg-[var(--sheet-raised)] p-4 text-sm text-[var(--ink-soft)]">
        {card.disclaimer}
      </p>
    </main>
  );
}
