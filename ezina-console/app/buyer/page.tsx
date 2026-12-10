"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { RequestList } from "@/components/buying/RequestList";
import { Alert, Card, Spinner, StatusBadge } from "@/components/ui";
import { api, BUYER_TYPES, type Buyer, type BuyerStatus } from "@/lib/api";
import { buyingApi, type FormDefaults } from "@/lib/buying";
import { useMe } from "@/lib/useMe";

const ROLES = ["buyer" as const];
const STEPS: BuyerStatus[] = ["submitted", "verification_pending", "verified"];
const MESSAGE: Partial<Record<BuyerStatus, { tone: "info" | "ok" | "warn" | "bad"; text: string }>> = {
  submitted: { tone: "info", text: "Thanks! Your details were submitted. The Ezina team will start verifying them soon." },
  verification_pending: { tone: "info", text: "The Ezina team is verifying your details. We'll email you when it's done." },
  needs_information: { tone: "warn", text: "The Ezina team needs more information before they can verify you." },
  verified: { tone: "ok", text: "Your buyer account is verified." },
  rejected: { tone: "bad", text: "Sorry, we couldn't verify your buyer account." },
  suspended: { tone: "bad", text: "Your buyer account is suspended. Contact Ezina for help." },
};

export default function BuyerHome() {
  const { me } = useMe(ROLES);
  const [b, setB] = useState<Buyer | null>(null);
  const [defaults, setDefaults] = useState<FormDefaults | null>(null);

  useEffect(() => {
    if (!me) return;
    void api<Buyer>("/buyer").then(setB);
    buyingApi.defaults().then(setDefaults).catch(() => undefined);
  }, [me]);

  if (!me || !b) return <Spinner />;
  const msg = MESSAGE[b.status];
  const reached = STEPS.indexOf(b.status === "needs_information" ? "verification_pending" : b.status);
  const typeLabel = BUYER_TYPES.find((t) => t.value === b.profile.buyer_type)?.label ?? b.profile.buyer_type_other;

  return (
    <AppShell me={me}>
      <div className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h1 className="font-display text-2xl font-bold text-navy">Your buyer account</h1>
          <StatusBadge status={b.status} />
        </div>
        {msg && (
          <Alert tone={msg.tone}>
            {msg.text}
            {b.status_note && (
              <>
                {" "}
                <strong>Note from Ezina:</strong> {b.status_note}
              </>
            )}
          </Alert>
        )}
        {b.editable && (
          <Link href={b.status === "profile" ? "/onboarding/profile" : "/onboarding/business"} className="inline-flex rounded-[var(--radius-btn)] bg-orange-strong px-4 py-2.5 text-sm font-semibold text-white hover:bg-orange-stronger">
            {b.status === "needs_information" ? "Update your details" : "Continue onboarding"}
          </Link>
        )}
        {!["rejected", "suspended", "profile", "business"].includes(b.status) && (
          <ol className="grid gap-2 sm:grid-cols-3" aria-label="Verification progress">
            {["Submitted", "Verification pending", "Verified"].map((label, i) => (
              <li key={label} className={`rounded-[var(--radius-btn)] border px-3 py-2 text-sm font-medium ${i <= reached ? "border-ok/30 bg-ok-wash text-ok" : "border-line bg-paper text-muted"}`}>
                {i <= reached ? "✓ " : ""}
                {label}
              </li>
            ))}
          </ol>
        )}
        {(b.status === "verified" || b.status === "suspended") && defaults && <RequestList canCreate={defaults.can_create} reason={defaults.reason} />}
        <Card>
          <h2 className="font-semibold text-navy">Your details</h2>
          <dl className="mt-4 grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2">
            <Item k="Phone" v={b.profile.phone} />
            <Item k="Buyer type" v={typeLabel} />
            <Item k="Company / business name" v={b.profile.company_name} />
            <Item k="Registered legal name" v={b.business.legal_name} />
            <Item k="Registration number" v={b.business.registration_number} />
            <Item k="Tax ID" v={b.business.tax_id} />
            <Item k="Documents" v={b.documents.length ? `${b.documents.length} uploaded` : null} />
            <Item k="Submitted" v={b.submitted_at ? new Date(b.submitted_at).toLocaleString() : null} />
          </dl>
        </Card>
      </div>
    </AppShell>
  );
}

function Item({ k, v }: { k: string; v: string | null | undefined }) {
  return (
    <div>
      <dt className="text-muted">{k}</dt>
      <dd className="font-medium text-ink">{v || "—"}</dd>
    </div>
  );
}
