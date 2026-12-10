import { CROP_STATUS_LABEL, FARMER_STATUS_LABEL, type CropStatus, type FarmerStatus } from "@/lib/ops";

export const TONE = {
  ok: "border-ok/30 bg-ok-wash text-ok",
  warn: "border-warn/30 bg-warn-wash text-warn",
  bad: "border-bad/30 bg-bad-wash text-bad",
  info: "border-orange/30 bg-orange-wash text-orange-ink",
  muted: "border-line bg-cream text-muted",
};

export function Pill({ tone, children, title }: { tone: keyof typeof TONE; children: React.ReactNode; title?: string }) {
  return (
    <span title={title} className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-semibold whitespace-nowrap ${TONE[tone]}`}>
      {children}
    </span>
  );
}

const STATUS_TONE: Record<string, keyof typeof TONE> = {
  pending_review: "info",
  needs_info: "warn",
  approved: "ok",
  rejected: "bad",
  in_progress: "muted",
  draft: "muted",
};

export function StatusPill({ status, kind = "farmer" }: { status: FarmerStatus | CropStatus; kind?: "farmer" | "crop" }) {
  const label = kind === "farmer" ? FARMER_STATUS_LABEL[status as FarmerStatus] : CROP_STATUS_LABEL[status as CropStatus];
  return <Pill tone={STATUS_TONE[status] ?? "muted"}>{label ?? status}</Pill>;
}

/** Advisory name / face check result. Partial and mismatch are highlighted for the reviewer. */
export function MatchBadge({ status, score, what }: { status: string | null; score?: number | null; what: "Name" | "Face" }) {
  const s = (status ?? "").toUpperCase();
  const tone: keyof typeof TONE = s === "MATCHED" ? "ok" : s === "PARTIAL" ? "warn" : s === "MISMATCH" ? "bad" : "muted";
  const label = !s ? "Not checked" : s === "MATCHED" ? "Match" : s === "PARTIAL" ? "Partial" : s === "MISMATCH" ? "Mismatch" : s.replace(/_/g, " ").toLowerCase();
  return (
    <Pill tone={tone} title={`${what} check (advisory): ${label}${score != null ? `, score ${score}` : ""}`}>
      {(s === "MISMATCH" || s === "PARTIAL") && <span aria-hidden>⚠</span>}
      {what}: {label}
      {score != null && <span className="font-normal">({Math.round(score)})</span>}
    </Pill>
  );
}
