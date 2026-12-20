import Link from "next/link";
import {
  BeliefRibbon,
  StateChip,
  SlaClock,
  TicketTimeline,
  type TimelineEvent,
} from "@civictrack/ui";
import ticketFixture from "@/fixtures/ticket.claimed_fixed.json";
import beliefFixture from "@/fixtures/belief_state.asset.json";

export default async function TicketPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  const ticket = ticketFixture as {
    id: string;
    state: string;
    fault_code: string;
    severity: number;
    priority: number;
    opened_at: string;
    sla_deadline: string;
    escalation_level: number;
    delay_cause: string;
    p_good: number;
  };
  const belief = beliefFixture as {
    p_good: number;
    ci_low: number;
    ci_high: number;
    n_effective_votes: number;
  };

  const events: TimelineEvent[] = [
    {
      id: "1",
      at: ticket.opened_at,
      state: "REPORTED",
      title: "Citizen reported",
      kind: "report",
      detail: "QR scan · fault: pump failure",
    },
    {
      id: "2",
      at: "2026-12-10T06:40:00Z",
      state: "ASSIGNED",
      title: "Assigned to technician",
      kind: "assign",
      detail: "Priority 7.4 · SLA starts",
    },
    {
      id: "3",
      at: "2026-12-12T11:20:00Z",
      state: "CLAIMED_FIXED",
      title: "Technician claimed fixed",
      kind: "claim",
      detail: (
        <span>
          Amber hatch — <strong>not closed</strong>. Waiting for neighbour
          confirmations.
        </span>
      ),
    },
    {
      id: "4",
      at: "2026-12-12T14:05:00Z",
      title: "Neighbour voted broken",
      kind: "vote",
      detail: "Posterior dropped · escalated one level · SLA clock not reset",
    },
  ];

  return (
    <main className="mx-auto max-w-3xl px-4 py-8 sm:px-6">
      <Link
        href="/"
        className="text-sm text-[var(--ink-soft)] no-underline hover:text-[var(--ink)]"
      >
        ← District map
      </Link>

      <header className="mt-4 mb-8 border-b border-[var(--rule)] pb-6">
        <div className="flex flex-wrap items-center gap-2">
          <StateChip state={ticket.state} />
          <SlaClock deadline={ticket.sla_deadline} />
          <span className="text-xs text-[var(--ink-soft)]">
            Escalation L{ticket.escalation_level}
          </span>
        </div>
        <h1 className="mt-3 font-[family-name:var(--font-display)] text-[length:var(--step-2)] font-semibold tracking-tight">
          {ticket.fault_code.replace(/_/g, " ")}
        </h1>
        <p className="mt-1 font-mono text-xs text-[var(--ink-soft)]">{id}</p>
      </header>

      <section className="mb-8 rounded-[var(--radius-panel)] border border-[var(--rule)] bg-[var(--sheet-raised)] p-5">
        <h2 className="mb-3 text-sm font-semibold uppercase tracking-wider text-[var(--ink-soft)]">
          Belief
        </h2>
        <BeliefRibbon
          pGood={belief.p_good}
          ciLow={belief.ci_low}
          ciHigh={belief.ci_high}
          nEffective={belief.n_effective_votes}
        />
        <p className="mt-3 text-sm text-[var(--ink-soft)]">
          Confirmed by neighbours when available. CLAIMED is never shown as
          closed.
        </p>
      </section>

      <section className="mb-8 grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
        {[
          ["Priority", ticket.priority.toFixed(2)],
          ["Severity", String(ticket.severity)],
          ["Delay cause", ticket.delay_cause],
          [
            "Opened",
            new Date(ticket.opened_at).toLocaleDateString("en-IN", {
              day: "numeric",
              month: "short",
            }),
          ],
        ].map(([k, v]) => (
          <div
            key={k}
            className="rounded-[var(--radius-panel)] border border-[var(--rule)] bg-[var(--sheet-raised)] px-3 py-2.5"
          >
            <dt className="text-xs text-[var(--ink-soft)]">{k}</dt>
            <dd className="mt-0.5 font-semibold capitalize tabular-nums">{v}</dd>
          </div>
        ))}
      </section>

      <section>
        <h2 className="mb-4 text-sm font-semibold uppercase tracking-wider text-[var(--ink-soft)]">
          Timeline
        </h2>
        <TicketTimeline events={events} />
      </section>
    </main>
  );
}
