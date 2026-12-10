"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { BuyerActions } from "@/components/buying/BuyerActions";
import { BuyerMatches } from "@/components/buying/BuyerMatches";
import { ExpiryNote, RequestStatusPill } from "@/components/buying/RequestBadges";
import { RequestFacts } from "@/components/buying/RequestFacts";
import { Alert, Card, Spinner } from "@/components/ui";
import { fmtDate } from "@/lib/ops";
import { buyingApi, STATUS_LABEL, type BuyingRequestDetail, type RequestStatus } from "@/lib/buying";
import { useMe } from "@/lib/useMe";

const ROLES = ["buyer" as const];
const CHANGE: Record<string, string> = {
  create: "Draft saved",
  edit: "Edited",
  submit: "Submitted for review",
  renew: "Created by renewing a request",
  pause: "Paused",
  resume: "Resumed",
  cancel: "Cancelled",
  approve: "Approved",
  reject: "Rejected",
  request_info: "Changes requested",
  expire: "Expired",
};

export default function RequestPage() {
  const { me } = useMe(ROLES);
  const { id } = useParams<{ id: string }>();
  const [r, setR] = useState<BuyingRequestDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    buyingApi
      .get(id)
      .then((d) => {
        setR(d);
        setError(null);
      })
      .catch((e: Error) => setError(e.message));
  }, [id]);
  useEffect(() => {
    if (me) load();
  }, [me, load]);

  if (!me) return <Spinner />;
  return (
    <AppShell me={me}>
      <div className="mx-auto max-w-3xl space-y-6">
        <Link href="/buyer" className="text-sm text-orange-ink hover:underline">
          ← Dashboard
        </Link>
        {error && <Alert tone="bad">{error}</Alert>}
        {!r ? (
          !error && <Spinner />
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-3">
              <h1 className="font-display text-2xl font-bold text-navy">
                {r.crop_name}
                {r.variety_label ? ` · ${r.variety_label}` : ""}
              </h1>
              <RequestStatusPill status={r.status} />
              {r.expiring_soon && <ExpiryNote days={r.days_left} />}
            </div>
            {(r.status === "needs_info" || r.status === "rejected") && r.review_note && (
              <Alert tone={r.status === "rejected" ? "bad" : "warn"}>
                <strong>{r.status === "rejected" ? "Not approved." : "Ezina asks for changes."}</strong> {r.review_note}
              </Alert>
            )}
            {r.status === "pending_review" && <Alert tone="info">Ezina is reviewing this request. We&apos;ll email you when it&apos;s done.</Alert>}
            {r.status === "cancelled" && r.cancel_reason && <Alert tone="info">Cancelled: {r.cancel_reason}</Alert>}
            {r.renewed_from_id && (
              <p className="text-sm text-muted">
                Renewed from{" "}
                <Link className="text-orange-ink underline" href={`/buyer/requests/${r.renewed_from_id}`}>
                  an earlier request
                </Link>
                .
              </p>
            )}
            <BuyerActions r={r} onChanged={(d) => (d ? setR(d) : load())} />
            <RequestFacts r={r} />
            {["active", "paused", "expired", "cancelled"].includes(r.status) && <BuyerMatches requestId={r.id} />}
            <Card>
              <h2 className="font-semibold text-navy">History</h2>
              <ol className="mt-3 space-y-2 text-sm">
                {r.history.map((h, i) => (
                  <li key={i} className="border-l-2 border-line pl-3">
                    <span className="text-xs text-muted">{fmtDate(h.at, true)}</span>{" "}
                    <span className="font-medium">{CHANGE[h.change_type] ?? h.change_type}</span>
                    <span className="text-muted"> by {h.by}</span>
                    {h.change_type === "edit" && h.from_status !== h.to_status && <span className="text-muted"> → {STATUS_LABEL[h.to_status as RequestStatus]}</span>}
                    {h.note && <div className="text-ink">“{h.note}”</div>}
                  </li>
                ))}
              </ol>
            </Card>
          </>
        )}
      </div>
    </AppShell>
  );
}
