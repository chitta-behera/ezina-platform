"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { Alert, Spinner, StatusBadge } from "@/components/ui";
import { api, STATUS_LABEL, type BuyerStatus } from "@/lib/api";
import { useMe } from "@/lib/useMe";

const ROLES = ["admin" as const, "operation" as const];
const FILTERS: BuyerStatus[] = ["submitted", "verification_pending", "needs_information", "verified", "rejected", "suspended"];

interface Row {
  id: string;
  name: string;
  email: string;
  company_name: string | null;
  buyer_type_label: string | null;
  status: BuyerStatus;
  submitted_at: string | null;
}

export default function BuyersPage() {
  const { me } = useMe(ROLES);
  const [status, setStatus] = useState<BuyerStatus | "">("submitted");
  const [q, setQ] = useState("");
  const [data, setData] = useState<{ items: Row[]; counts: Partial<Record<BuyerStatus, number>> } | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!me) return;
    const params = new URLSearchParams();
    if (status) params.set("status", status);
    if (q.trim()) params.set("q", q.trim());
    const t = setTimeout(() => {
      api<typeof data>(`/staff/buyers?${params}`)
        .then((d) => {
          setData(d);
          setError(null);
        })
        .catch((e) => setError(e.message));
    }, 200);
    return () => clearTimeout(t);
  }, [me, status, q]);

  if (!me) return <Spinner />;
  return (
    <AppShell me={me}>
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-bold text-navy">Buyers</h1>
          <p className="text-sm text-muted">Review buyer details and documents, then verify, reject or ask for more information.</p>
        </div>
        <input
          type="search"
          placeholder="Search name, email or company"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          aria-label="Search buyers"
          className="w-72 rounded-[var(--radius-btn)] border border-line bg-paper px-3 py-2 text-sm"
        />
      </div>
      <div className="mt-6 flex flex-wrap gap-2" role="tablist" aria-label="Filter by status">
        {[...FILTERS, "" as const].map((s) => (
          <button
            key={s || "all"}
            role="tab"
            aria-selected={status === s}
            onClick={() => setStatus(s)}
            className={`rounded-full border px-3 py-1 text-sm font-medium ${status === s ? "border-orange-strong bg-orange-wash text-orange-ink" : "border-line bg-paper text-muted hover:text-ink"}`}
          >
            {s ? STATUS_LABEL[s] : "All"}
            {s && data?.counts[s] ? <span className="ml-1.5 text-xs">({data.counts[s]})</span> : null}
          </button>
        ))}
      </div>
      {error && (
        <div className="mt-4">
          <Alert tone="bad">{error}</Alert>
        </div>
      )}
      <div className="mt-4 overflow-x-auto rounded-[var(--radius-card)] border border-line bg-paper">
        {!data ? (
          <Spinner />
        ) : data.items.length === 0 ? (
          <p className="px-4 py-12 text-center text-sm text-muted">No buyers here.</p>
        ) : (
          <table className="w-full text-left text-sm">
            <thead className="border-b border-line bg-cream text-xs tracking-wide text-muted uppercase">
              <tr>
                <th className="px-4 py-3 font-semibold">Buyer</th>
                <th className="px-4 py-3 font-semibold">Company</th>
                <th className="px-4 py-3 font-semibold">Type</th>
                <th className="px-4 py-3 font-semibold">Status</th>
                <th className="px-4 py-3 font-semibold">Submitted</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((r) => (
                <tr key={r.id} className="border-b border-line last:border-0 hover:bg-cream/60">
                  <td className="px-4 py-3">
                    <Link href={`/staff/buyers/${r.id}`} className="font-semibold text-navy hover:text-orange-ink hover:underline">
                      {r.name}
                    </Link>
                    <div className="text-xs text-muted">{r.email}</div>
                  </td>
                  <td className="px-4 py-3">{r.company_name ?? "—"}</td>
                  <td className="px-4 py-3">{r.buyer_type_label ?? "—"}</td>
                  <td className="px-4 py-3">
                    <StatusBadge status={r.status} />
                  </td>
                  <td className="px-4 py-3 text-muted">{r.submitted_at ? new Date(r.submitted_at).toLocaleDateString() : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </AppShell>
  );
}
