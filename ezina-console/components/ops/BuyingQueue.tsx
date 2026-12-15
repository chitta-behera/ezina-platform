"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { RequestStatusPill } from "@/components/buying/RequestBadges";
import { Pagination, QueueTabs } from "@/components/ops/QueueTabs";
import { Alert, Spinner } from "@/components/ui";
import { fmtDate } from "@/lib/ops";
import { opsBuyingApi, referenceApi, type Counts, type OpsRequestRow, type Page, type RequestStatus } from "@/lib/buying";
import { useCountries } from "@/lib/countries";

const TABS: { value: RequestStatus | ""; label: string }[] = [
  { value: "pending_review", label: "Pending review" },
  { value: "needs_info", label: "Needs info" },
  { value: "active", label: "Active" },
  { value: "paused", label: "Paused" },
  { value: "rejected", label: "Rejected" },
  { value: "expired", label: "Expired" },
  { value: "", label: "All" },
];
const LIMIT = 25;
const control = "rounded-[var(--radius-btn)] border border-line bg-paper px-2 py-1.5 text-sm";

export function BuyingQueue() {
  const [status, setStatus] = useState<RequestStatus | "">("pending_review");
  const [q, setQ] = useState("");
  const [crop, setCrop] = useState("");
  const countries = useCountries();
  const [country, setCountry] = useState("");
  const [frequency, setFrequency] = useState("");
  const [location, setLocation] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<Page<OpsRequestRow> | null>(null);
  const [counts, setCounts] = useState<Counts | null>(null);
  const [crops, setCrops] = useState<{ id: string; name: string }[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    opsBuyingApi.counts().then(setCounts).catch(() => undefined);
    referenceApi.crops().then((r) => setCrops(r.items)).catch(() => undefined);
  }, []);

  useEffect(() => {
    const t = setTimeout(() => {
      opsBuyingApi
        .list({ status, q: q.trim(), crop, country, frequency, location: location.trim(), delivery_from: from, delivery_to: to, limit: LIMIT, offset })
        .then((d) => {
          setData(d);
          setError(null);
        })
        .catch((e: Error) => setError(e.message));
    }, 200);
    return () => clearTimeout(t);
  }, [status, q, crop, country, frequency, location, from, to, offset]);

  const reset =
    <T,>(set: (v: T) => void) =>
    (v: T) => {
      set(v);
      setOffset(0);
    };

  return (
    <div>
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-bold text-navy">Buying requests</h1>
          <p className="text-sm text-muted">Buyers&apos; procurement needs. Approved requests are used to match farmers&apos; crops.</p>
        </div>
        <input type="search" placeholder="Search buyer, company or crop" value={q} onChange={(e) => reset(setQ)(e.target.value)} aria-label="Search buying requests" className="w-72 rounded-[var(--radius-btn)] border border-line bg-paper px-3 py-2 text-sm" />
      </div>
      <div className="mt-6">
        <QueueTabs tabs={TABS} value={status} counts={counts} onChange={reset(setStatus)} />
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <select aria-label="Crop" value={crop} onChange={(e) => reset(setCrop)(e.target.value)} className={control}>
          <option value="">All crops</option>
          {crops.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
        <select aria-label="Country" value={country} onChange={(e) => reset(setCountry)(e.target.value)} className={control}>
          <option value="">All countries</option>
          {countries.map((c) => (
            <option key={c.code} value={c.code}>
              {c.name}
            </option>
          ))}
        </select>
        <select aria-label="Frequency" value={frequency} onChange={(e) => reset(setFrequency)(e.target.value)} className={control}>
          <option value="">Any frequency</option>
          <option value="one_time">One-time</option>
          <option value="weekly">Weekly</option>
          <option value="monthly">Monthly</option>
        </select>
        <input aria-label="Location" placeholder="Location" value={location} onChange={(e) => reset(setLocation)(e.target.value)} className={`${control} w-36`} />
        <label className="flex items-center gap-1 text-sm text-muted">
          Delivery from
          <input type="date" aria-label="Delivery from" value={from} onChange={(e) => reset(setFrom)(e.target.value)} className={control} />
        </label>
        <label className="flex items-center gap-1 text-sm text-muted">
          to
          <input type="date" aria-label="Delivery to" value={to} onChange={(e) => reset(setTo)(e.target.value)} className={control} />
        </label>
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
          <p className="px-4 py-12 text-center text-sm text-muted">No buying requests here.</p>
        ) : (
          <table className="w-full text-left text-sm">
            <thead className="border-b border-line bg-cream text-xs tracking-wide text-muted uppercase">
              <tr>
                <th className="px-4 py-3 font-semibold">Crop</th>
                <th className="px-4 py-3 font-semibold">Buyer</th>
                <th className="px-4 py-3 font-semibold">Quantity</th>
                <th className="px-4 py-3 font-semibold">Price</th>
                <th className="px-4 py-3 font-semibold">Delivery</th>
                <th className="px-4 py-3 font-semibold">Status</th>
                <th className="px-4 py-3 font-semibold">Submitted</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((r) => (
                <tr key={r.id} className="border-b border-line last:border-0 hover:bg-cream/60">
                  <td className="px-4 py-3">
                    <Link href={`/ops/buying-requests/${r.id}`} className="font-semibold text-navy hover:text-orange-ink hover:underline">
                      {r.crop_name}
                    </Link>
                    <div className="text-xs text-muted">
                      {r.variety_label ?? "—"} · v{r.version}
                    </div>
                  </td>
                  <td className="px-4 py-3">
                    {r.buyer.company_name ?? r.buyer.name}
                    <div className="text-xs text-muted">
                      {r.buyer.name} · {r.country}
                    </div>
                    {!r.buyer.verified && <div className="text-xs font-semibold text-bad">Buyer not verified</div>}
                  </td>
                  <td className="px-4 py-3">{r.quantity_text ?? "—"}</td>
                  <td className="px-4 py-3">
                    {r.price_text ?? "—"}
                    {r.price_unit !== "kg" && r.price_per_kg_text && <div className="text-xs text-muted">{r.price_per_kg_text}</div>}
                  </td>
                  <td className="px-4 py-3">{r.dates_text ?? "—"}</td>
                  <td className="px-4 py-3">
                    <RequestStatusPill status={r.status} />
                    {r.status === "pending_review" && !r.can_approve && (
                      <div className="mt-1 text-xs text-warn" title={r.approve_blocked_reason ?? undefined}>
                        Can&apos;t approve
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
