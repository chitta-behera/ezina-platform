"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { DocumentPreview } from "@/components/DocumentUpload";
import { Alert, Button, Card, Spinner, StatusBadge, TextArea } from "@/components/ui";
import { api, ApiError, STATUS_LABEL, type Buyer, type BuyerStatus } from "@/lib/api";
import { useMe } from "@/lib/useMe";

const ROLES = ["admin" as const, "operation" as const];
type Target = Exclude<BuyerStatus, "profile" | "business" | "submitted">;

interface Detail extends Buyer {
  id: string;
  user: { email: string; first_name: string; last_name: string; created_at: string | null };
  buyer_type_label: string | null;
  reviewed_at: string | null;
  history: { from: BuyerStatus | null; to: BuyerStatus; note: string | null; by: string | null; at: string | null }[];
  allowed: Target[];
}

const ACTIONS: Record<Target, { label: string; variant: "primary" | "secondary" | "danger"; note: boolean; confirm?: string }> = {
  verification_pending: { label: "Start verification", variant: "secondary", note: false },
  verified: { label: "Verify", variant: "primary", note: false },
  needs_information: { label: "Ask for information", variant: "secondary", note: true },
  rejected: { label: "Reject", variant: "danger", note: true, confirm: "Reject this buyer? This can't be undone." },
  suspended: { label: "Suspend", variant: "danger", note: true, confirm: "Suspend this buyer?" },
};

export default function BuyerDetailPage() {
  const { id } = useParams<{ id: string }>();
  const { me } = useMe(ROLES);
  const [d, setD] = useState<Detail | null>(null);
  const [pending, setPending] = useState<Target | null>(null);
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => api<Detail>(`/staff/buyers/${id}`).then(setD).catch((e) => setError(e.message)), [id]);
  useEffect(() => {
    if (me) void load();
  }, [me, load]);

  async function act(to: Target) {
    const a = ACTIONS[to];
    if (a.note && !note.trim()) {
      setPending(to);
      setError(null);
      return;
    }
    if (a.confirm && !window.confirm(a.confirm)) return;
    setBusy(true);
    setError(null);
    try {
      setD(await api<Detail>(`/staff/buyers/${id}/status`, { json: { to, note: note.trim() || null } }));
      setPending(null);
      setNote("");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  if (!me) return <Spinner />;
  return (
    <AppShell me={me}>
      <Link href="/staff/buyers" className="text-sm font-medium text-orange-ink hover:underline">
        ← All buyers
      </Link>
      {!d ? (
        error ? <div className="mt-4"><Alert tone="bad">{error}</Alert></div> : <Spinner />
      ) : (
        <div className="mt-4 grid gap-6 lg:grid-cols-[1fr_340px]">
          <div className="space-y-6">
            <div className="flex flex-wrap items-center gap-3">
              <h1 className="font-display text-2xl font-bold text-navy">
                {d.user.first_name} {d.user.last_name}
              </h1>
              <StatusBadge status={d.status} />
            </div>
            <Card>
              <h2 className="font-semibold text-navy">Buyer profile</h2>
              <dl className="mt-4 grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2">
                <Item k="Email" v={d.user.email} />
                <Item k="Phone" v={d.profile.phone ? `${d.profile.phone}${d.profile.phone_verified ? " (verified)" : " (not verified)"}` : null} />
                <Item k="Buyer type" v={d.profile.buyer_type === "other" ? `Other: ${d.profile.buyer_type_other}` : d.buyer_type_label} />
                <Item k="Company / business name" v={d.profile.company_name} />
              </dl>
            </Card>
            {d.profile.buyer_type !== "individual_trader" && (
              <Card>
                <h2 className="font-semibold text-navy">Business details</h2>
                <dl className="mt-4 grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2">
                  <Item k="Registration number" v={d.business.registration_number} />
                  <Item k="Registered legal name" v={d.business.legal_name} />
                  <Item k="Tax ID" v={d.business.tax_id} />
                  <Item k="Years in operation" v={d.business.years_in_operation?.toString()} />
                  <Item k="Contact person" v={d.business.contact_person} />
                  <Item k="Designation" v={d.business.contact_designation} />
                  <Item k="Website" v={d.business.website} link />
                  <Item k="Business address" v={d.business.business_address} />
                </dl>
              </Card>
            )}
            <Card>
              <h2 className="font-semibold text-navy">Documents</h2>
              {d.documents.length === 0 ? (
                <p className="mt-3 text-sm text-muted">No documents uploaded.</p>
              ) : (
                <div className="mt-4 space-y-6">
                  {d.documents.map((doc) => (
                    <div key={doc.id} className="space-y-2">
                      <div className="flex items-center justify-between text-sm">
                        <span className="font-medium">{doc.kind === "registration_certificate" ? "Registration certificate" : "Identity evidence"}</span>
                        <a href={doc.url} target="_blank" rel="noopener noreferrer" className="text-orange-ink hover:underline">
                          Open in new tab
                        </a>
                      </div>
                      <DocumentPreview doc={doc} tall />
                    </div>
                  ))}
                </div>
              )}
            </Card>
          </div>

          <aside className="space-y-6">
            <Card>
              <h2 className="font-semibold text-navy">Review</h2>
              {d.status_note && <p className="mt-2 text-sm text-muted">Current note: {d.status_note}</p>}
              {error && <div className="mt-3"><Alert tone="bad">{error}</Alert></div>}
              {d.allowed.length === 0 ? (
                <p className="mt-3 text-sm text-muted">
                  {["profile", "business"].includes(d.status) ? "The buyer hasn't submitted their details yet." : "No further action is possible."}
                </p>
              ) : (
                <div className="mt-4 space-y-3">
                  {(pending || d.allowed.some((t) => ACTIONS[t].note)) && (
                    <TextArea
                      label={pending ? `Note for the buyer (${ACTIONS[pending].label.toLowerCase()})` : "Note for the buyer"}
                      optional={!pending}
                      rows={3}
                      value={note}
                      onChange={(e) => setNote(e.target.value)}
                      maxLength={2000}
                      error={pending && !note.trim() ? "A note is required for this action. It is emailed to the buyer." : undefined}
                    />
                  )}
                  <div className="flex flex-wrap gap-2">
                    {d.allowed.map((t) => (
                      <Button key={t} variant={ACTIONS[t].variant} loading={busy} onClick={() => act(t)}>
                        {t === "verified" && d.status === "suspended" ? "Reinstate" : ACTIONS[t].label}
                      </Button>
                    ))}
                  </div>
                  {me.role !== "admin" && d.status === "verified" && <p className="text-xs text-muted">Only an admin can suspend a buyer.</p>}
                </div>
              )}
            </Card>
            <Card>
              <h2 className="font-semibold text-navy">History</h2>
              <ol className="mt-3 space-y-3 text-sm">
                {d.history.length === 0 && <li className="text-muted">Nothing yet.</li>}
                {d.history.map((h, i) => (
                  <li key={i} className="border-l-2 border-line pl-3">
                    <div className="font-medium">{STATUS_LABEL[h.to] ?? h.to}</div>
                    <div className="text-xs text-muted">
                      {h.by ?? "—"} · {h.at ? new Date(h.at).toLocaleString() : ""}
                    </div>
                    {h.note && <div className="mt-1 text-ink">{h.note}</div>}
                  </li>
                ))}
              </ol>
            </Card>
          </aside>
        </div>
      )}
    </AppShell>
  );
}

function Item({ k, v, link }: { k: string; v: string | null | undefined; link?: boolean }) {
  return (
    <div>
      <dt className="text-muted">{k}</dt>
      <dd className="font-medium break-words text-ink">
        {v && link ? (
          <a href={v} target="_blank" rel="noopener noreferrer nofollow" className="text-orange-ink underline">
            {v}
          </a>
        ) : (
          v || "—"
        )}
      </dd>
    </div>
  );
}
