import { STATUS_LABEL, type RequestStatus } from "@/lib/buying";

const TONE: Record<RequestStatus, string> = {
  draft: "border-line bg-cream text-muted",
  pending_review: "border-orange/30 bg-orange-wash text-orange-ink",
  needs_info: "border-warn/30 bg-warn-wash text-warn",
  active: "border-ok/30 bg-ok-wash text-ok",
  paused: "border-line bg-cream text-ink",
  rejected: "border-bad/30 bg-bad-wash text-bad",
  cancelled: "border-line bg-cream text-muted",
  expired: "border-line bg-cream text-muted",
};

export function RequestStatusPill({ status }: { status: RequestStatus }) {
  return <span className={`inline-flex rounded-full border px-2 py-0.5 text-xs font-semibold whitespace-nowrap ${TONE[status]}`}>{STATUS_LABEL[status]}</span>;
}

export function ExpiryNote({ days }: { days: number | null }) {
  if (days === null) return null;
  const text = days === 0 ? "Expires today" : days === 1 ? "Expires in 1 day" : `Expires in ${days} days`;
  return <span className="text-xs font-semibold text-warn">{text}</span>;
}
