import { fmtDate, type ReviewEntry } from "@/lib/ops";

const ACTION: Record<string, string> = { approve: "Approved", reject: "Rejected", request_info: "Asked for information" };
const NOTIF: Record<string, string> = { pending: "WhatsApp message queued", sent: "WhatsApp message sent", skipped: "Not sent (opted out)", failed: "WhatsApp message failed" };

export function ReviewTimeline({ items, labels, extra = [] }: { items: ReviewEntry[]; labels: Record<string, string>; extra?: { at: string | null; text: string }[] }) {
  const events = [
    ...extra.map((e) => ({ at: e.at, node: <span>{e.text}</span> })),
    ...items.map((r) => ({
      at: r.at,
      node: (
        <div>
          <div className="font-medium text-ink">
            {ACTION[r.action] ?? r.action} <span className="font-normal text-muted">by {r.ops_user_name ?? "—"}</span>
          </div>
          {r.note && <div className="mt-0.5 text-ink">“{r.note}”</div>}
          {r.requested_fields && r.requested_fields.length > 0 && (
            <div className="mt-0.5 text-xs text-muted">Update: {r.requested_fields.map((f) => labels[f] ?? f).join(", ")}</div>
          )}
          {r.notification && (
            <div className={`mt-0.5 text-xs ${r.notification.status === "failed" ? "text-bad" : "text-muted"}`}>
              {NOTIF[r.notification.status]}
              {r.notification.status === "pending" && r.notification.attempts > 0 && ` (retrying, ${r.notification.attempts} attempt${r.notification.attempts > 1 ? "s" : ""})`}
              {r.notification.status === "failed" && r.notification.last_error && `: ${r.notification.last_error}`}
            </div>
          )}
        </div>
      ),
    })),
  ].sort((a, b) => (a.at ?? "").localeCompare(b.at ?? ""));
  if (events.length === 0) return <p className="text-sm text-muted">Nothing yet.</p>;
  return (
    <ol className="space-y-3 text-sm">
      {events.map((e, i) => (
        <li key={i} className="border-l-2 border-line pl-3">
          <div className="text-xs text-muted">{fmtDate(e.at, true)}</div>
          {e.node}
        </li>
      ))}
    </ol>
  );
}
