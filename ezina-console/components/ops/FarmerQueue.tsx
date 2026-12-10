"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { MatchBadge, StatusPill } from "@/components/ops/Badges";
import { Pagination, QueueTabs } from "@/components/ops/QueueTabs";
import { Alert, Spinner } from "@/components/ui";
import { FARMER_TYPE_LABEL, fmtDate, opsApi, type Counts, type FarmerRow, type FarmerStatus, type Page } from "@/lib/ops";

const TABS: { value: FarmerStatus | ""; label: string }[] = [
  { value: "pending_review", label: "Pending review" },
  { value: "needs_info", label: "Needs info" },
  { value: "approved", label: "Approved" },
  { value: "rejected", label: "Rejected" },
  { value: "", label: "All" },
];
const LIMIT = 25;
const select = "rounded-[var(--radius-btn)] border border-line bg-paper px-2 py-1.5 text-sm";

export function FarmerQueue() {
  const [status, setStatus] = useState<FarmerStatus | "">("pending_review");
  const [q, setQ] = useState("");
  const [farmerType, setFarmerType] = useState("");
  const [nameMatch, setNameMatch] = useState("");
  const [faceMatch, setFaceMatch] = useState("");
  const [flagged, setFlagged] = useState(false);
  const [order, setOrder] = useState<"asc" | "desc">("asc");
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<Page<FarmerRow> | null>(null);
  const [counts, setCounts] = useState<Counts<FarmerStatus> | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadCounts = useCallback(() => {
    opsApi.farmerCounts().then(setCounts).catch(() => undefined);
  }, []);
  useEffect(loadCounts, [loadCounts]);

  useEffect(() => {
    const t = setTimeout(() => {
      opsApi
        .farmers({ status, q: q.trim(), farmer_type: farmerType, name_match: nameMatch, face_match: faceMatch, flagged, sort: "submitted_at", order, limit: LIMIT, offset })
        .then((d) => {
          setData(d);
          setError(null);
        })
        .catch((e: Error) => setError(e.message));
    }, 200);
    return () => clearTimeout(t);
  }, [status, q, farmerType, nameMatch, faceMatch, flagged, order, offset]);

  function reset<T>(set: (v: T) => void) {
    return (v: T) => {
      set(v);
      setOffset(0);
    };
  }

  return (
    <div>
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-bold text-navy">Farmers</h1>
          <p className="text-sm text-muted">Farmers who registered on WhatsApp. Check their details and photos, then approve, reject or ask for more.</p>
        </div>
        <input
          type="search"
          placeholder="Search name, phone or address"
          value={q}
          onChange={(e) => reset(setQ)(e.target.value)}
          aria-label="Search farmers"
          className="w-72 rounded-[var(--radius-btn)] border border-line bg-paper px-3 py-2 text-sm"
        />
      </div>
      <div className="mt-6">
        <QueueTabs tabs={TABS} value={status} counts={counts} onChange={reset(setStatus)} />
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2 text-sm">
        <select aria-label="Farmer type" value={farmerType} onChange={(e) => reset(setFarmerType)(e.target.value)} className={select}>
          <option value="">All types</option>
          {Object.entries(FARMER_TYPE_LABEL).map(([v, l]) => (
            <option key={v} value={v}>
              {l}
            </option>
          ))}
        </select>
        <select aria-label="Name check" value={nameMatch} onChange={(e) => reset(setNameMatch)(e.target.value)} className={select}>
          <option value="">Name check: any</option>
          <option value="matched">Name: match</option>
          <option value="partial">Name: partial</option>
          <option value="mismatch">Name: mismatch</option>
          <option value="not_checked">Name: not checked</option>
        </select>
        <select aria-label="Face check" value={faceMatch} onChange={(e) => reset(setFaceMatch)(e.target.value)} className={select}>
          <option value="">Face check: any</option>
          <option value="matched">Face: match</option>
          <option value="partial">Face: partial</option>
          <option value="mismatch">Face: mismatch</option>
          <option value="not_checked">Face: not checked</option>
        </select>
        <label className="flex items-center gap-1.5">
          <input type="checkbox" checked={flagged} onChange={(e) => reset(setFlagged)(e.target.checked)} className="accent-[var(--color-orange-strong)]" />
          Only mismatch / partial
        </label>
        <select aria-label="Order" value={order} onChange={(e) => reset(setOrder)(e.target.value as "asc" | "desc")} className={select}>
          <option value="asc">Oldest first</option>
          <option value="desc">Newest first</option>
        </select>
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
          <p className="px-4 py-12 text-center text-sm text-muted">No farmers here.</p>
        ) : (
          <table className="w-full text-left text-sm">
            <thead className="border-b border-line bg-cream text-xs tracking-wide text-muted uppercase">
              <tr>
                <th className="px-4 py-3 font-semibold">Farmer</th>
                <th className="px-4 py-3 font-semibold">Type</th>
                <th className="px-4 py-3 font-semibold">Address</th>
                <th className="px-4 py-3 font-semibold">Checks</th>
                <th className="px-4 py-3 font-semibold">Status</th>
                <th className="px-4 py-3 font-semibold">Submitted</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((r) => (
                <tr key={r.id} data-flagged={r.verification_flagged || undefined} className={`border-b border-line last:border-0 hover:bg-cream/60 ${r.verification_flagged ? "bg-warn-wash/40" : ""}`}>
                  <td className="px-4 py-3">
                    <Link href={`/ops/farmers/${r.id}`} className="font-semibold text-navy hover:text-orange-ink hover:underline">
                      {r.full_name ?? "(no name yet)"}
                    </Link>
                    <div className="font-mono text-xs text-muted">{r.phone_masked}</div>
                  </td>
                  <td className="px-4 py-3">{r.farmer_type ? (FARMER_TYPE_LABEL[r.farmer_type] ?? r.farmer_type) : "—"}</td>
                  <td className="max-w-56 truncate px-4 py-3" title={r.address_text ?? undefined}>
                    {r.address_text ?? "—"}
                  </td>
                  <td className="px-4 py-3">
                    <div className="flex flex-col items-start gap-1">
                      <MatchBadge what="Name" status={r.name_match_status} />
                      <MatchBadge what="Face" status={r.face_match_status} />
                    </div>
                  </td>
                  <td className="px-4 py-3">
                    <StatusPill status={r.status} />
                  </td>
                  <td className="px-4 py-3 text-muted">{fmtDate(r.submitted_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      {data && <Pagination total={data.total} limit={LIMIT} offset={offset} onChange={setOffset} />}
    </div>
  );
}
