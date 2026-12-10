"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { StatusPill } from "@/components/ops/Badges";
import { Fields, MapEmbed, Section } from "@/components/ops/Detail";
import { FilePreview } from "@/components/ops/FilePreview";
import { ReviewActions } from "@/components/ops/ReviewActions";
import { ReviewTimeline } from "@/components/ops/ReviewTimeline";
import { useToast } from "@/components/ops/Toast";
import { VerificationPanel } from "@/components/ops/VerificationPanel";
import { Alert, Button, Spinner } from "@/components/ui";
import { FARMER_TYPE_LABEL, fmtDate, fmtMonth, fmtNum, opsApi, type FarmerDetail } from "@/lib/ops";

const PURPOSE: Record<string, string> = { org_certificate: "Registration certificate" };

export function FarmerDetailView({ id }: { id: string }) {
  const toast = useToast();
  const [f, setF] = useState<FarmerDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    opsApi
      .farmer(id)
      .then((d) => {
        setF(d);
        setError(null);
      })
      .catch((e: Error) => setError(e.message));
  }, [id]);
  useEffect(load, [load]);

  if (error) return <Alert tone="bad">{error}</Alert>;
  if (!f) return <Spinner />;
  const name = f.full_name ?? "This farmer";
  const fieldLabels = { ...f.review_fields };

  async function release() {
    try {
      await opsApi.releaseHandoff(id);
      toast.show("ok", "The bot answers this farmer again.");
      load();
    } catch (e) {
      toast.show("bad", e instanceof Error ? e.message : "Something went wrong.");
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <Link href="/ops/farmers" className="text-sm text-orange-ink hover:underline">
          ← Farmers
        </Link>
        <div className="mt-2 flex flex-wrap items-center gap-3">
          <h1 className="font-display text-2xl font-bold text-navy">{name}</h1>
          <StatusPill status={f.status} />
        </div>
        <p className="text-sm text-muted">
          <span className="font-mono">{f.phone_masked}</span> · submitted {fmtDate(f.submitted_at, true)}
        </p>
      </div>

      <Section title="Decision">
        {f.status === "needs_info" && f.review_note && <p className="mb-3 text-sm">Asked for: “{f.review_note}”</p>}
        {f.status === "rejected" && f.review_note && <p className="mb-3 text-sm">Reason: “{f.review_note}”</p>}
        <ReviewActions kind="farmer" id={f.id} name={name} updatedAt={f.updated_at} canReview={f.can_review} canApprove={f.can_review} fields={fieldLabels} onDone={load} onConflict={load} />
      </Section>

      <div className="grid gap-6 lg:grid-cols-2">
        <Section title="Details">
          <Fields
            rows={[
              ["Full name", f.full_name],
              ["WhatsApp name", f.profile_name],
              ["Farmer type", f.farmer_type ? `${FARMER_TYPE_LABEL[f.farmer_type] ?? f.farmer_type}${f.farmer_type_other ? `: ${f.farmer_type_other}` : ""}` : null],
              ["Country", f.country],
              ["Address", f.address_text],
              ["Consent", f.consent_given ? `Given ${fmtDate(f.consent_at, true)} (text ${f.consent_text_version ?? "—"})` : "Not given"],
              ["Registered", fmtDate(f.created_at, true)],
              ["Last reviewed", fmtDate(f.reviewed_at, true)],
            ]}
          />
          {f.address_lat != null && f.address_lng != null && (
            <div className="mt-4">
              <MapEmbed lat={f.address_lat} lng={f.address_lng} label="Address location" />
            </div>
          )}
        </Section>
        <VerificationPanel farmer={f} />
      </div>

      {f.organization && (
        <Section title="Organisation">
          <Fields
            rows={[
              ["Name", f.organization.org_name],
              ["Legal structure", f.organization.legal_structure?.replace(/_/g, " ")],
              ["Registration number", f.organization.registration_number],
              ["Members", f.organization.member_count],
              ["Applicant's role", f.organization.applicant_role],
            ]}
          />
        </Section>
      )}

      {f.files.length > 0 && (
        <Section title="Documents">
          <div className="grid gap-4 sm:grid-cols-2">
            {f.files.map((m) => (
              <figure key={m.id}>
                <FilePreview file={m.file} label={PURPOSE[m.purpose] ?? m.purpose} />
                <figcaption className="mt-1 text-xs text-muted">
                  {PURPOSE[m.purpose] ?? m.purpose} · {fmtDate(m.created_at)}
                </figcaption>
              </figure>
            ))}
          </div>
        </Section>
      )}

      <Section title="Crops">
        {f.crops.length === 0 ? (
          <p className="text-sm text-muted">No crops registered.</p>
        ) : (
          <ul className="divide-y divide-line text-sm">
            {f.crops.map((c) => (
              <li key={c.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                <Link href={`/ops/crops/${c.id}`} className="font-medium text-navy hover:underline">
                  {c.crop_name} {c.variety_name ? `(${c.variety_name})` : ""}
                </Link>
                <span className="text-muted">
                  {fmtNum(c.area_value, 2)} {c.area_unit} · harvest {fmtMonth(c.expected_harvest_month)}
                </span>
                <StatusPill status={c.status} kind="crop" />
              </li>
            ))}
          </ul>
        )}
      </Section>

      <div className="grid gap-6 lg:grid-cols-2">
        <Section title="History">
          <ReviewTimeline
            items={f.review_history}
            labels={fieldLabels}
            extra={[
              { at: f.created_at, text: "Registration started on WhatsApp" },
              ...(f.submitted_at ? [{ at: f.submitted_at, text: "Submitted for review" }] : []),
            ]}
          />
        </Section>
        <Section
          title="WhatsApp"
          action={
            f.session?.handoff ? (
              <Button variant="secondary" onClick={release}>
                Hand back to the bot
              </Button>
            ) : undefined
          }
        >
          {f.session?.handoff && <Alert tone="warn">The farmer asked for a person{f.session.handoff_reason ? `: ${f.session.handoff_reason}` : ""}. The bot is silent.</Alert>}
          <ul className="mt-2 max-h-80 space-y-1.5 overflow-y-auto text-sm">
            {f.recent_messages.map((m, i) => (
              <li key={i} className={m.direction === "INBOUND" ? "text-ink" : "text-muted"}>
                <span className="text-xs">{fmtDate(m.at, true)}</span> {m.direction === "INBOUND" ? "Farmer" : "Ezina"}: {m.text ?? `[${m.type}]`}
              </li>
            ))}
          </ul>
        </Section>
      </div>
    </div>
  );
}
