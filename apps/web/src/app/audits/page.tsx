import Link from "next/link";
import { CertificateGauge, CertificateBadge } from "@civictrack/ui";
import certFixture from "@/fixtures/audit_certificate.block.json";

export default function AuditsPage() {
  const cert = certFixture as {
    scope: string;
    population: string;
    n_audits: number;
    n_false_closures: number;
    upper_bound: number;
    confidence: number;
    method: string;
    computed_at: string;
  };

  return (
    <main className="mx-auto max-w-3xl px-4 py-8 sm:px-6">
      <Link
        href="/"
        className="text-sm text-[var(--ink-soft)] no-underline hover:text-[var(--ink)]"
      >
        ← District map
      </Link>

      <header className="mt-4 mb-8 flex flex-wrap items-end justify-between gap-3 border-b border-[var(--rule)] pb-6">
        <div>
          <h1 className="font-[family-name:var(--font-display)] text-[length:var(--step-2)] font-semibold tracking-tight">
            Audit certificate
          </h1>
          <p className="mt-1 text-sm text-[var(--ink-soft)]">{cert.scope}</p>
        </div>
        <CertificateBadge
          upperBound={cert.upper_bound}
          nAudits={cert.n_audits}
          confidence={cert.confidence}
        />
      </header>

      <section className="mb-8 rounded-[var(--radius-panel)] border border-[var(--rule)] bg-[var(--sheet-raised)] p-6">
        <CertificateGauge
          upperBound={cert.upper_bound}
          nAudits={cert.n_audits}
          confidence={cert.confidence}
        />
      </section>

      <section className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
        {[
          ["Audits", String(cert.n_audits)],
          ["False closures", String(cert.n_false_closures)],
          ["Method", cert.method],
          ["Population", cert.population.replace(/_/g, " ")],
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

      <p className="mt-6 text-xs text-[var(--ink-soft)]">
        Only random audits count toward the certificate. Targeted audits are
        excluded and labelled separately.
      </p>
    </main>
  );
}
