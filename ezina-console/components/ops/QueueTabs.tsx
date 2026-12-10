"use client";

export function QueueTabs<S extends string>({
  tabs,
  value,
  counts,
  onChange,
}: {
  tabs: { value: S | ""; label: string }[];
  value: S | "";
  counts: Partial<Record<S | "all", number>> | null;
  onChange: (v: S | "") => void;
}) {
  return (
    <div className="flex flex-wrap gap-1 border-b border-line" role="tablist" aria-label="Queue">
      {tabs.map((t) => {
        const n = counts?.[(t.value || "all") as S | "all"];
        const active = value === t.value;
        return (
          <button
            key={t.value || "all"}
            role="tab"
            aria-selected={active}
            onClick={() => onChange(t.value)}
            className={`-mb-px border-b-2 px-3 py-2 text-sm font-medium ${active ? "border-orange-strong text-orange-ink" : "border-transparent text-muted hover:text-ink"}`}
          >
            {t.label}
            {n !== undefined && <span className={`ml-1.5 rounded-full px-1.5 text-xs ${active ? "bg-orange-wash" : "bg-cream"}`}>{n}</span>}
          </button>
        );
      })}
    </div>
  );
}

export function Pagination({ total, limit, offset, onChange }: { total: number; limit: number; offset: number; onChange: (offset: number) => void }) {
  if (total <= limit) return <p className="mt-3 text-xs text-muted">{total} result{total === 1 ? "" : "s"}</p>;
  const page = Math.floor(offset / limit) + 1;
  const pages = Math.ceil(total / limit);
  return (
    <nav className="mt-3 flex items-center justify-between text-sm" aria-label="Pagination">
      <span className="text-muted">
        {offset + 1}–{Math.min(offset + limit, total)} of {total}
      </span>
      <div className="flex gap-2">
        <button disabled={page <= 1} onClick={() => onChange(offset - limit)} className="rounded-md border border-line bg-paper px-3 py-1 disabled:opacity-50">
          Previous
        </button>
        <span className="px-1 py-1 text-muted">
          Page {page} of {pages}
        </span>
        <button disabled={page >= pages} onClick={() => onChange(offset + limit)} className="rounded-md border border-line bg-paper px-3 py-1 disabled:opacity-50">
          Next
        </button>
      </div>
    </nav>
  );
}
