"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { RequestStatusPill } from "@/components/buying/RequestBadges";
import { RequestFacts } from "@/components/buying/RequestFacts";
import { Fields, Section } from "@/components/ops/Detail";
import { ReviewActions } from "@/components/ops/ReviewActions";
import { Alert, Spinner } from "@/components/ui";
import { fmtDate } from "@/lib/ops";
import { opsBuyingApi, type Change, type OpsRequestDetail } from "@/lib/buying";

const CHANGE: Record<string, string> = {
  create: "Draft saved", edit: "Edited", submit: "Submitted", renew: "Created by renewal", pause: "Paused", resume: "Resumed",
  cancel: "Cancelled", approve: "Approved", reject: "Rejected", request_info: "Changes requested", expire: "Expired",
};

export function ChangesTable({ changes, version }: { changes: Change[]; version: number | null }) {
  if (changes.length === 0) return <p className="text-sm text-muted">Nothing changed since the approved version{version ? ` (v${version})` : ""}.</p>;
  const show = (v: Change["before"]) => (v === null || v === undefined ? "—" : String(v));
  return (
    <table className="w-full text-left text-sm">
      <thead className="text-xs text-muted uppercase">
        <tr>
          <th className="py-1 pr-4 font-semibold">Field</th>
          <th className="py-1 pr-4 font-semibold">Approved{version ? ` (v${version})` : ""}</th>
          <th className="py-1 font-semibold">Now</th>
        </tr>
      </thead>
      <tbody>
        {changes.map((c) => (
          <tr key={c.field} className="border-t border-line">
            <td className="py-1.5 pr-4 font-medium">{c.label}</td>
            <td className="py-1.5 pr-4 text-muted line-through">{show(c.before)}</td>
            <td className="py-1.5 font-medium text-ink">{show(c.after)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function BuyingDetailView({ id }: { id: string }) {
  const [r, setR] = useState<OpsRequestDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    opsBuyingApi
      .get(id)
      .then((d) => {
        setR(d);
        setError(null);
      })
      .catch((e: Error) => setError(e.message));
  }, [id]);
  useEffect(load, [load]);

  if (error) return <Alert tone="bad">{error}</Alert>;
  if (!r) return <Spinner />;
  const title = `${r.crop_name}${r.variety_label ? ` · ${r.variety_label}` : ""}`;
  const resubmitted = r.changes_since_approval.last_approved_version !== null;
  return (
    <div className="space-y-6">
      <div>
        <Link href="/ops/buying-requests" className="text-sm text-orange-ink hover:underline">
          ← Buying requests
        </Link>
        <div className="mt-2 flex flex-wrap items-center gap-3">
          <h1 className="font-display text-2xl font-bold text-navy">{title}</h1>
          <RequestStatusPill status={r.status} />
          <span className="text-sm text-muted">version {r.version}</span>
        </div>
        <p className="text-sm text-muted">
          {r.buyer.company_name ?? r.buyer.name} · submitted {fmtDate(r.submitted_at, true)}
          {r.renewed_from && (
            <>
              {" "}
              · renewal of{" "}
              <Link href={`/ops/buying-requests/${r.renewed_from.id}`} className="text-orange-ink hover:underline">
                an earlier request
              </Link>
            </>
          )}
        </p>
      </div>

      <Section title="Decision">
        {r.review_note && r.status !== "active" && <p className="mb-3 text-sm">Last note to the buyer: “{r.review_note}”</p>}
        <ReviewActions
          kind="buying_request"
          id={r.id}
          name={title}
          updatedAt={r.updated_at}
          expectedVersion={r.version}
          canReview={r.can_review}
          canApprove={r.can_approve}
          approveBlockedReason={r.approve_blocked_reason}
          fields={{}}
          onDone={load}
          onConflict={load}
        />
      </Section>

      {resubmitted && (
        <Section title="Changed since the last approval">
          <ChangesTable changes={r.changes_since_approval.changes} version={r.changes_since_approval.last_approved_version} />
        </Section>
      )}

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="lg:col-span-2">
          <RequestFacts r={r} perKg />
        </div>
        <Section title="Buyer">
          {!r.buyer.verified && <Alert tone="bad">This buyer is not verified ({r.buyer.status ?? "no profile"}).</Alert>}
          <Fields
            rows={[
              ["Company", r.buyer.company_name],
              ["Contact", r.buyer.name],
              ["Email", r.buyer.email],
              ["Phone", r.buyer.phone],
              ["Country", r.buyer.country],
              ["Buyer status", r.buyer.status?.replace(/_/g, " ")],
              ["Legal name", r.buyer.legal_name],
              ["Registration number", r.buyer.registration_number],
              ["Business address", r.buyer.business_address],
            ]}
          />
          {r.buyer.id && (
            <Link href={`/staff/buyers/${r.buyer.id}`} className="mt-3 inline-block text-sm text-orange-ink hover:underline">
              Open the buyer
            </Link>
          )}
        </Section>
      </div>

      <Section title="History">
        <ol className="space-y-2 text-sm">
          {r.history.map((h, i) => (
            <li key={i} className="border-l-2 border-line pl-3">
              <span className="text-xs text-muted">{fmtDate(h.at, true)}</span> <span className="font-medium">{CHANGE[h.change_type] ?? h.change_type}</span>
              <span className="text-muted">
                {" "}
                by {h.by ?? "—"} · v{h.version}
              </span>
              {h.note && <div className="text-ink">“{h.note}”</div>}
            </li>
          ))}
        </ol>
      </Section>
    </div>
  );
}
