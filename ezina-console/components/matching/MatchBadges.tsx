import { Pill } from "@/components/ops/Badges";
import { MATCH_STATUS_LABEL, type Flag, type MatchStatus } from "@/lib/matching";

const TONE: Record<MatchStatus, "ok" | "warn" | "bad" | "info" | "muted"> = {
  suggested: "info",
  ops_approved: "info",
  notified: "info",
  farmer_interested: "warn",
  buyer_interested: "warn",
  both_interested: "ok",
  connected: "ok",
  ops_rejected: "bad",
  declined: "muted",
  invalidated: "muted",
  expired: "muted",
};

export function MatchStatusPill({ status, title }: { status: MatchStatus; title?: string | null }) {
  return (
    <Pill tone={TONE[status] ?? "muted"} title={title ?? undefined}>
      {MATCH_STATUS_LABEL[status] ?? status}
    </Pill>
  );
}

/** The 0–100 match score; colour is a hint only, the number is always shown. */
export function ScorePill({ score }: { score: number }) {
  const tone = score >= 80 ? "ok" : score >= 65 ? "info" : "muted";
  return (
    <Pill tone={tone} title={`Match score ${score} of 100`}>
      {score}
    </Pill>
  );
}

export function FlagChips({ flags }: { flags: Flag[] }) {
  if (flags.length === 0) return null;
  return (
    <span className="inline-flex flex-wrap gap-1">
      {flags.map((f) => (
        <Pill key={f.code} tone="warn">
          <span aria-hidden>⚠</span>
          {f.label}
        </Pill>
      ))}
    </span>
  );
}
