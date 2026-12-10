import { MatchBadge } from "@/components/ops/Badges";
import { FilePreview } from "@/components/ops/FilePreview";
import type { FarmerDetail } from "@/lib/ops";

/** Entered vs extracted name, and the selfie next to the ID photo with the (advisory) face result. */
export function VerificationPanel({ farmer }: { farmer: FarmerDetail }) {
  const docs = farmer.identity_documents.filter((d) => d.status === "ACCEPTED" || d.status === "RECEIVED");
  const id = docs.find((d) => d.kind === "ID_FRONT") ?? farmer.identity_documents.find((d) => d.kind === "ID_FRONT");
  const selfie = docs.find((d) => d.kind === "SELFIE") ?? farmer.identity_documents.find((d) => d.kind === "SELFIE");
  const v = farmer.verification;
  return (
    <section aria-labelledby="verification" className="rounded-[var(--radius-card)] border border-line bg-paper p-5">
      <h2 id="verification" className="font-display text-lg font-bold text-navy">
        Verification
      </h2>
      <p className="text-xs text-muted">The checks are advisory. You decide.</p>
      <div className="mt-4 grid gap-3 sm:grid-cols-2">
        <div>
          <div className="text-xs text-muted uppercase">Name entered</div>
          <div className="font-medium">{farmer.full_name ?? "—"}</div>
        </div>
        <div>
          <div className="text-xs text-muted uppercase">Name read from the ID</div>
          <div className="font-medium">{v.id_extracted_name ?? id?.extracted_name ?? "—"}</div>
        </div>
      </div>
      <div className="mt-2 flex flex-wrap gap-2">
        <MatchBadge what="Name" status={v.name_match_status} score={v.name_match_score} />
        <MatchBadge what="Face" status={v.face_match_status} score={v.face_match_score ?? selfie?.face_similarity} />
      </div>
      <div className="mt-4 grid gap-4 sm:grid-cols-2">
        {[
          { label: "ID photo", doc: id, status: farmer.id_document_status },
          { label: "Selfie", doc: selfie, status: farmer.selfie_status },
        ].map(({ label, doc, status }) => (
          <figure key={label}>
            {doc ? <FilePreview file={doc.file} label={label} /> : <div className="flex h-56 items-center justify-center rounded-md border border-dashed border-line text-sm text-muted">No {label.toLowerCase()}</div>}
            <figcaption className="mt-1 text-xs text-muted">
              {label}: {status.toLowerCase()}
              {doc?.kind === "SELFIE" && doc.face_warnings && doc.face_warnings.length > 0 && ` · ${doc.face_warnings.join(", ").replace(/_/g, " ")}`}
            </figcaption>
          </figure>
        ))}
      </div>
    </section>
  );
}
