"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { MatchStatusPill } from "@/components/matching/MatchBadges";
import { CONFLICT } from "@/components/buying/RequestForm";
import { Alert, Button, Card } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { buyerMatchApi, type BuyerMatch } from "@/lib/matching";

/** Farmers Ezina matched to this request (shown once Ops approved the match). The farmer's identity and phone are shared
 * only after both sides are interested and Ezina connects them. */
export function BuyerMatches({ requestId }: { requestId: string }) {
  const [items, setItems] = useState<BuyerMatch[] | null>(null);
  const [showCompany, setShowCompany] = useState<boolean | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const box = useRef<HTMLDivElement>(null);

  const load = useCallback(() => {
    buyerMatchApi
      .list(requestId)
      .then((r) => setItems(r.items))
      .catch((e: Error) => setError(e.message));
  }, [requestId]);
  useEffect(load, [load]);
  // links from the email and the dashboard end in #matches: scroll here once the list has loaded
  const loaded = items !== null;
  useEffect(() => {
    if (loaded && window.location.hash === "#matches") box.current?.scrollIntoView?.({ behavior: "smooth", block: "start" });
  }, [loaded]);
  useEffect(() => {
    buyerMatchApi
      .preferences()
      .then((p) => setShowCompany(p.show_company_to_farmers))
      .catch(() => undefined);
  }, []);

  async function respond(m: BuyerMatch, response: "interested" | "not_interested") {
    setBusy(m.id + response);
    setError(null);
    try {
      const updated = await buyerMatchApi.respond(m.id, response, m.version);
      setItems((old) => (old ?? []).map((x) => (x.id === m.id ? updated : x)));
    } catch (e) {
      const err = e as ApiError;
      setError(err.code === "conflict" ? CONFLICT : err.message);
      load();
    } finally {
      setBusy(null);
    }
  }

  async function toggleCompany(v: boolean) {
    setShowCompany(v);
    try {
      await buyerMatchApi.savePreferences(v);
    } catch (e) {
      setShowCompany(!v);
      setError((e as Error).message);
    }
  }

  return (
    <div id="matches" ref={box} className="scroll-mt-4">
    <Card>
      <h2 className="font-semibold text-navy">Matched farmers</h2>
      <p className="mt-1 text-sm text-muted">
        Verified farmers whose crops fit this request. Say whether you&apos;re interested; when the farmer is interested too, Ezina connects you and shares contact details.
      </p>
      {error && (
        <div className="mt-3">
          <Alert tone="bad">{error}</Alert>
        </div>
      )}
      {items === null ? null : items.length === 0 ? (
        <p className="mt-4 text-sm text-muted">No matches yet. We&apos;ll email you when Ezina finds farmers for this request.</p>
      ) : (
        <ul className="mt-4 space-y-4">
          {items.map((m) => (
            <li key={m.id} className="rounded-[var(--radius-card)] border border-line p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="font-semibold text-ink">
                  {m.crop_name}
                  {m.variety ? ` (${m.variety})` : ""}: {m.quantity_available}
                </div>
                <MatchStatusPill status={m.status} />
              </div>
              <p className="mt-1 text-sm text-muted">
                {m.contact ? m.contact.name : m.farmer} · {m.district ?? "Location to confirm"} · harvest {m.harvest_month}
                {m.area_hectares ? ` · ${m.area_hectares.toLocaleString(undefined, { maximumFractionDigits: 1 })} ha` : ""}
              </p>
              {m.reasons.length > 0 && <p className="mt-1 text-xs text-muted">{m.reasons.slice(0, 3).join(" · ")}</p>}
              {m.flags.length > 0 && <p className="mt-1 text-xs text-warn">To confirm with the farmer: {m.flags.map((f) => f.label.toLowerCase()).join(", ")}</p>}
              {m.photos.length > 0 && (
                <div className="mt-3 flex gap-2">
                  {m.photos.slice(0, 3).map((src, i) => (
                    <img key={src} src={src} alt={`Crop photo ${i + 1}`} className="size-24 rounded-md border border-line object-cover" />
                  ))}
                </div>
              )}
              {m.contact ? (
                <div className="mt-3">
                  <Alert tone="ok">
                    Connected: {m.contact.name},{" "}
                    <a href={`tel:${m.contact.phone}`} className="underline">
                      {m.contact.phone}
                    </a>{" "}
                    (WhatsApp)
                  </Alert>
                </div>
              ) : m.your_response ? (
                <p className="mt-3 text-sm">
                  You said: <strong>{m.your_response === "interested" ? "Interested" : "Not interested"}</strong>
                  {m.your_response === "interested" && (m.farmer_interested ? ". The farmer is interested too: Ezina will connect you." : ". Waiting for the farmer.")}
                </p>
              ) : (
                m.can_respond && (
                  <div className="mt-3 flex flex-wrap items-center gap-2">
                    <Button onClick={() => respond(m, "interested")} loading={busy === m.id + "interested"} className="py-1.5">
                      Interested
                    </Button>
                    <Button variant="secondary" onClick={() => respond(m, "not_interested")} loading={busy === m.id + "not_interested"} className="py-1.5">
                      Not interested
                    </Button>
                    {m.farmer_interested && <span className="text-sm text-ok">The farmer is interested.</span>}
                  </div>
                )
              )}
            </li>
          ))}
        </ul>
      )}
      {showCompany !== null && (
        <label className="mt-4 flex items-start gap-2 border-t border-line pt-4 text-sm">
          <input type="checkbox" className="mt-0.5" checked={showCompany} onChange={(e) => toggleCompany(e.target.checked)} />
          <span>
            Show my company name to farmers
            <span className="block text-xs text-muted">Otherwise farmers see “Verified buyer”. Your phone and email are shared only once you&apos;re connected.</span>
          </span>
        </label>
      )}
    </Card>
    </div>
  );
}
