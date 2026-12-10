"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { StatusPill } from "@/components/ops/Badges";
import { Pagination, QueueTabs } from "@/components/ops/QueueTabs";
import { Alert, Spinner } from "@/components/ui";
import { fmtDate, fmtMonth, fmtNum, opsApi, type CropListRow, type CropStatus, type Counts, type Page } from "@/lib/ops";

const TABS: { value: CropStatus | ""; label: string }[] = [
  { value: "pending_review", label: "Pending review" },
  { value: "needs_info", label: "Needs info" },
  { value: "approved", label: "Approved" },
  { value: "rejected", label: "Rejected" },
  { value: "", label: "All" },
];
const LIMIT = 25;
const select = "rounded-[var(--radius-btn)] border border-line bg-paper px-2 py-1.5 text-sm";

export function CropQueue() {
  const [status, setStatus] = useState<CropStatus | "">("pending_review");
  const [q, setQ] = useState("");
  const [crop, setCrop] = useState("");
  const [farmerStatus, setFarmerStatus] = useState("");
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<Page<CropListRow> | null>(null);
  const [counts, setCounts] = useState<Counts<CropStatus> | null>(null);
  const [catalog, setCatalog] = useState<{ id: string; name: string }[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    opsApi.cropCounts().then(setCounts).catch(() => undefined);
    opsApi.cropCatalog().then((c) => setCatalog(c.crops)).catch(() => undefined);
  }, []);

  useEffect(() => {
    const t = setTimeout(() => {
      opsApi
        .crops({ status, q: q.trim(), crop, farmer_status: farmerStatus, sort: "submitted_at", order: "asc", limit: LIMIT, offset })
        .then((d) => {
          setData(d);
          setError(null);
        })
        .catch((e: Error) => setError(e.message));
    }, 200);
    return () => clearTimeout(t);
  }, [status, q, crop, farmerStatus, offset]);

  return (
    <div>
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-bold text-navy">Crops</h1>
          <p className="text-sm text-muted">Crops registered by farmers. A crop can be approved only when its farmer is approved.</p>
        </div>
        <input
          type="search"
          placeholder="Search farmer name or phone"
          value={q}
          onChange={(e) => {
            setQ(e.target.value);
            setOffset(0);
          }}
          aria-label="Search crops"
          className="w-72 rounded-[var(--radius-btn)] border border-line bg-paper px-3 py-2 text-sm"
        />
      </div>
      <div className="mt-6">
        <QueueTabs
          tabs={TABS}
          value={status}
          counts={counts}
          onChange={(v) => {
            setStatus(v);
            setOffset(0);
          }}
        />
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        <select aria-label="Crop" value={crop} onChange={(e) => (setCrop(e.target.value), setOffset(0))} className={select}>
          <option value="">All crops</option>
          {catalog.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
        <select aria-label="Farmer status" value={farmerStatus} onChange={(e) => (setFarmerStatus(e.target.value), setOffset(0))} className={select}>
          <option value="">Farmer: any status</option>
          <option value="approved">Farmer approved</option>
          <option value="pending_review">Farmer pending review</option>
          <option value="needs_info">Farmer needs info</option>
          <option value="rejected">Farmer rejected</option>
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
          <p className="px-4 py-12 text-center text-sm text-muted">No crops here.</p>
        ) : (
          <table className="w-full text-left text-sm">
            <thead className="border-b border-line bg-cream text-xs tracking-wide text-muted uppercase">
              <tr>
                <th className="px-4 py-3 font-semibold">Crop</th>
                <th className="px-4 py-3 font-semibold">Farmer</th>
                <th className="px-4 py-3 font-semibold">Area</th>
                <th className="px-4 py-3 font-semibold">Harvest</th>
                <th className="px-4 py-3 font-semibold">Expected / for sale</th>
                <th className="px-4 py-3 font-semibold">Status</th>
                <th className="px-4 py-3 font-semibold">Submitted</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((r) => (
                <tr key={r.id} className="border-b border-line last:border-0 hover:bg-cream/60">
                  <td className="px-4 py-3">
                    <Link href={`/ops/crops/${r.id}`} className="font-semibold text-navy hover:text-orange-ink hover:underline">
                      {r.crop_name}
                    </Link>
                    <div className="text-xs text-muted">
                      {r.variety_name ?? "No variety"} · v{r.version}
                    </div>
                  </td>
                  <td className="px-4 py-3">
                    <Link href={`/ops/farmers/${r.farmer.id}`} className="hover:underline">
                      {r.farmer.full_name ?? r.farmer.phone_masked}
                    </Link>
                    <div className="mt-1">
                      <StatusPill status={r.farmer.status} />
                    </div>
                  </td>
                  <td className="px-4 py-3 whitespace-nowrap">
                    {fmtNum(r.area_value, 2)} {r.area_unit}
                  </td>
                  <td className="px-4 py-3 whitespace-nowrap">{fmtMonth(r.expected_harvest_month)}</td>
                  <td className="px-4 py-3 whitespace-nowrap">
                    {fmtNum(r.expected_qty_kg, 0)} kg / {fmtNum(r.sale_qty_kg, 0)} kg
                  </td>
                  <td className="px-4 py-3">
                    <StatusPill status={r.status} kind="crop" />
                    {r.status === "pending_review" && !r.can_approve && (
                      <div className="mt-1 text-xs text-warn" title={r.approve_blocked_reason ?? undefined}>
                        Can&apos;t approve yet
                      </div>
                    )}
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
