import { stateColor } from "./RegionMap";
import { STATE_LABEL } from "@/lib/labels";

export function StatusPill({ state }: { state: string }) {
  const c = stateColor(state);
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-2 py-0.5 text-xs font-semibold"
      style={{ borderColor: `${c}55`, background: `${c}14`, color: c }}>
      <span className="h-1.5 w-1.5 rounded-full" style={{ background: c }} />
      {STATE_LABEL[state] ?? state}
    </span>
  );
}

export function PageHeader({ title, children, actions }: { title: string; children?: React.ReactNode; actions?: React.ReactNode }) {
  return (
    <header className="mb-6 flex flex-wrap items-end justify-between gap-3 border-b border-[var(--rule)] pb-4">
      <div>
        <h1 className="text-[1.6rem] font-semibold tracking-tight">{title}</h1>
        {children && <p className="mt-1 max-w-3xl text-sm text-[var(--ink-soft)]">{children}</p>}
      </div>
      {actions}
    </header>
  );
}
