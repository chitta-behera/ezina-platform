"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { StatusPill } from "@/components/ops/Badges";
import { Fields, MapEmbed, Section } from "@/components/ops/Detail";
import { FilePreview } from "@/components/ops/FilePreview";
import { ReviewActions } from "@/components/ops/ReviewActions";
import { ReviewTimeline } from "@/components/ops/ReviewTimeline";
import { Alert, Spinner } from "@/components/ui";
import { fmtDate, fmtMonth, fmtNum, opsApi, type CropChange, type CropDetail } from "@/lib/ops";

export function DiffTable({ changes, version }: { changes: CropChange[]; version: number | null }) {
  if (changes.length === 0) return <p className="text-sm text-muted">Nothing changed since the approved version{version ? ` (v${version})` : ""}.</p>;
  const show = (v: CropChange["before"]) => (v === null || v === undefined ? "—" : String(v));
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

export function CropDetailView({ id }: { id: string }) {
  const [c, setC] = useState<CropDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    opsApi
      .crop(id)
      .then((d) => {
        setC(d);
        setError(null);
      })
      .catch((e: Error) => setError(e.message));
  }, [id]);
  useEffect(load, [load]);

  if (error) return <Alert tone="bad">{error}</Alert>;
  if (!c) return <Spinner />;
  const title = `${c.crop_name}${c.variety_name ? ` (${c.variety_name})` : ""}`;
  return (
    <div className="space-y-6">
      <div>
        <Link href="/ops/crops" className="text-sm text-orange-ink hover:underline">
          ← Crops
        </Link>
        <div className="mt-2 flex flex-wrap items-center gap-3">
          <h1 className="font-display text-2xl font-bold text-navy">{title}</h1>
          <StatusPill status={c.status} kind="crop" />
          <span className="text-sm text-muted">version {c.version}</span>
        </div>
        <p className="text-sm text-muted">
          Farmer{" "}
          <Link href={`/ops/farmers/${c.farmer.id}`} className="text-orange-ink hover:underline">
            {c.farmer.full_name ?? c.farmer.phone_masked}
          </Link>{" "}
          <StatusPill status={c.farmer.status} /> · submitted {fmtDate(c.submitted_at, true)}
        </p>
      </div>
      {c.deleted_at && <Alert tone="warn">The farmer deleted this crop on {fmtDate(c.deleted_at)}.</Alert>}

      <Section title="Decision">
        <ReviewActions
          kind="crop"
          id={c.id}
          name={title}
          updatedAt={c.updated_at}
          canReview={c.can_review}
          canApprove={c.can_approve}
          approveBlockedReason={c.approve_blocked_reason}
          fields={c.review_fields}
          onDone={load}
          onConflict={load}
        />
      </Section>

      {c.version > 1 && (
        <Section title="Changed since the last approval">
          <DiffTable changes={c.changes_since_approval.changes} version={c.changes_since_approval.last_approved_version} />
        </Section>
      )}

      <div className="grid gap-6 lg:grid-cols-2">
        <Section title="Details">
          <Fields
            rows={[
              ["Crop", c.crop_name],
              ["Variety", c.variety_name],
              ["Variety type", c.variety_type?.replace(/_/g, " ")],
              ["Area", `${fmtNum(c.area_value, 2)} ${c.area_unit} (${fmtNum(c.area_hectares, 2)} ha)`],
              ["Planted", fmtMonth(c.planting_month)],
              ["Harvest", fmtMonth(c.expected_harvest_month)],
              ["Expected quantity", `${fmtNum(c.expected_qty_value)} ${c.expected_qty_unit}${c.kg_per_bag ? ` × ${c.kg_per_bag} kg` : ""} = ${fmtNum(c.expected_qty_kg, 0)} kg`],
              ["For sale", `${fmtNum(c.sale_qty_value)} = ${fmtNum(c.sale_qty_kg, 0)} kg`],
            ]}
          />
        </Section>
        <Section title="Field location">
          {c.latitude != null && c.longitude != null ? <MapEmbed lat={c.latitude} lng={c.longitude} label="Field location" /> : <p className="text-sm text-muted">No location.</p>}
        </Section>
      </div>

      <Section title="Photos">
        {c.photos.length === 0 ? (
          <p className="text-sm text-muted">No photos.</p>
        ) : (
          <div className="grid gap-4 sm:grid-cols-2">
            {c.photos.map((p, i) => (
              <FilePreview key={p.id} file={p.file} label={`Crop photo ${i + 1}`} />
            ))}
          </div>
        )}
      </Section>

      <Section title="History">
        <ReviewTimeline
          items={c.review_history}
          labels={c.review_fields}
          extra={c.history.map((h) => ({ at: h.at, text: `Version ${h.version}: ${h.change_type === "submit" ? "submitted" : h.change_type} by ${h.changed_by}` }))}
        />
      </Section>
    </div>
  );
}
