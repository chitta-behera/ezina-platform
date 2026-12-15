"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { BuyerActions } from "@/components/buying/BuyerActions";
import { ExpiryNote, RequestStatusPill } from "@/components/buying/RequestBadges";
import { QueueTabs } from "@/components/ops/QueueTabs";
import { Alert, Spinner } from "@/components/ui";
import { fmtDate } from "@/lib/ops";
import { buyingApi, type BuyingRequest, type Counts, type RequestStatus } from "@/lib/buying";
import { fmtInZone } from "@/lib/countries";

type Tab = RequestStatus | "open" | "closed" | "";
const OPEN: RequestStatus[] = ["active", "pending_review", "needs_info", "paused"];
const CLOSED: RequestStatus[] = ["rejected", "cancelled", "expired"];
const TABS: { value: Tab; label: string }[] = [
  { value: "open", label: "Open" },
  { value: "active", label: "Active" },
  { value: "pending_review", label: "Pending review" },
  { value: "needs_info", label: "Needs changes" },
  { value: "paused", label: "Paused" },
  { value: "draft", label: "Drafts" },
  { value: "closed", label: "Closed" },
  { value: "", label: "All" },
];

/** The buyer's buying requests: tabs by status (drafts apart), key facts, the Ops note, expiry and actions. */
export function RequestList({ canCreate, reason }: { canCreate: boolean; reason: string | null }) {
  const [tab, setTab] = useState<Tab>("open");
  const [all, setAll] = useState<BuyingRequest[] | null>(null);
  const [counts, setCounts] = useState<Counts | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    buyingApi
      .list()
      .then((d) => {
        setAll(d.items);
        setCounts(d.counts);
        setError(null);
      })
      .catch((e: Error) => setError(e.message));
  }, []);
  useEffect(load, [load]);

  const items = (all ?? []).filter((r) => (tab === "" ? true : tab === "open" ? OPEN.includes(r.status) : tab === "closed" ? CLOSED.includes(r.status) : r.status === tab));
  const tabCounts = counts && {
    ...counts,
    open: OPEN.reduce((n, s) => n + counts[s], 0),
    closed: CLOSED.reduce((n, s) => n + counts[s], 0),
    "": counts.all,
  };

  return (
    <section aria-labelledby="requests" className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id="requests" className="font-display text-xl font-bold text-navy">
            Buying requests
          </h2>
          <p className="text-sm text-muted">One request per procurement need. Ezina reviews each before it is used to find matching crops.</p>
        </div>
        {canCreate ? (
          <Link href="/buyer/requests/new" className="inline-flex rounded-[var(--radius-btn)] bg-orange-strong px-4 py-2.5 text-sm font-semibold text-white hover:bg-orange-stronger">
            New buying request
          </Link>
        ) : (
          reason && <p className="max-w-sm text-sm text-muted">{reason}</p>
        )}
      </div>
      <QueueTabs<Tab> tabs={TABS} value={tab} counts={tabCounts as Partial<Record<Tab | "all", number>> | null} onChange={(v) => setTab(v as Tab)} />
      {error && <Alert tone="bad">{error}</Alert>}
      {!all ? (
        <Spinner />
      ) : items.length === 0 ? (
        <p className="rounded-[var(--radius-card)] border border-line bg-paper px-4 py-10 text-center text-sm text-muted">No buying requests here.</p>
      ) : (
        <ul className="space-y-3">
          {items.map((r) => (
            <li key={r.id} className="rounded-[var(--radius-card)] border border-line bg-paper p-4" data-testid="request">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <Link href={`/buyer/requests/${r.id}`} className="font-semibold text-navy hover:text-orange-ink hover:underline">
                    {r.crop_name}
                    {r.variety_label ? ` · ${r.variety_label}` : ""}
                  </Link>
                  <div className="mt-1 flex flex-wrap items-center gap-2">
                    <RequestStatusPill status={r.status} />
                    {r.expiring_soon && <ExpiryNote days={r.days_left} />}
                  </div>
                  {r.matches && r.matches.count > 0 && (
                    <Link href={`/buyer/requests/${r.id}#matches`} className="mt-2 inline-flex items-center gap-1.5 text-sm font-semibold text-orange-ink hover:underline">
                      <span className="inline-block size-2 rounded-full bg-orange-strong" aria-hidden />
                      {r.matches.awaiting_you > 0
                        ? `${r.matches.awaiting_you} new farmer match${r.matches.awaiting_you === 1 ? "" : "es"}: say if you're interested`
                        : `${r.matches.count} matched farmer${r.matches.count === 1 ? "" : "s"}`}
                    </Link>
                  )}
                </div>
                <BuyerActions r={r} onChanged={load} compact />
              </div>
              <dl className="mt-3 grid gap-x-6 gap-y-1 text-sm sm:grid-cols-3">
                <Fact k="Quantity" v={r.quantity_text} />
                <Fact k="Price" v={r.price_text} />
                <Fact k="Frequency" v={r.frequency_label} />
                <Fact k="Delivery" v={r.dates_text} />
                <Fact k="Expires" v={r.expires_at ? fmtInZone(r.expires_at, r.timezone) : null} />
                <Fact k="Updated" v={fmtDate(r.updated_at)} />
              </dl>
              {(r.status === "needs_info" || r.status === "rejected") && r.review_note && (
                <div className="mt-3">
                  <Alert tone={r.status === "rejected" ? "bad" : "warn"}>
                    <strong>Note from Ezina:</strong> {r.review_note}
                  </Alert>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Fact({ k, v }: { k: string; v: string | null }) {
  return (
    <div>
      <dt className="inline text-muted">{k}: </dt>
      <dd className="inline text-ink">{v || "—"}</dd>
    </div>
  );
}
