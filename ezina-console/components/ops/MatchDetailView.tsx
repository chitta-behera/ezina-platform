"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { RequestFacts } from "@/components/buying/RequestFacts";
import { FlagChips, MatchStatusPill, ScorePill } from "@/components/matching/MatchBadges";
import { Fields, MapEmbed, Section } from "@/components/ops/Detail";
import { FilePreview } from "@/components/ops/FilePreview";
import { Modal } from "@/components/ops/Modal";
import { CONFLICT } from "@/components/ops/ReviewActions";
import { useToast } from "@/components/ops/Toast";
import { Alert, Button, Spinner, TextArea } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { EVENT_LABEL, SCORE_PARTS, opsMatchApi, type MatchAction, type MatchDetail } from "@/lib/matching";
import { fmtDate, fmtMonth, fmtNum } from "@/lib/ops";
import { money, symbolFor, useCountries } from "@/lib/countries";

const DIALOG: Record<"reject" | "note", { title: string; label: string; button: string }> = {
  reject: { title: "Reject this match", label: "Reason (only Ops see it)", button: "Reject match" },
  note: { title: "Add a note", label: "Note", button: "Save note" },
};

export function ScoreBreakdown({ m }: { m: MatchDetail }) {
  return (
    <table className="w-full text-left text-sm">
      <thead className="text-xs text-muted uppercase">
        <tr>
          <th className="py-1 pr-3 font-semibold">Part</th>
          <th className="py-1 pr-3 font-semibold">Points</th>
          <th className="py-1 font-semibold">Why</th>
        </tr>
      </thead>
      <tbody>
        {SCORE_PARTS.map(({ key, label }) => {
          const p = m.score_breakdown[key];
          if (!p) return null;
          return (
            <tr key={key} className="border-t border-line align-top">
              <td className="py-1.5 pr-3 font-medium">{label}</td>
              <td className="py-1.5 pr-3 whitespace-nowrap tabular-nums">
                {fmtNum(p.points, 1)} / {fmtNum(p.weight, 0)}
              </td>
              <td className="py-1.5 text-muted">{p.reason}</td>
            </tr>
          );
        })}
        <tr className="border-t border-line font-semibold">
          <td className="py-1.5 pr-3">Total</td>
          <td className="py-1.5 pr-3 tabular-nums">{m.score} / 100</td>
          <td />
        </tr>
      </tbody>
    </table>
  );
}

function PriceCompare({ m }: { m: MatchDetail }) {
  const countries = useCountries();
  const i = m.price.insight;
  const c = m.price.comparison;
  if (!i.available) return <p className="text-sm text-muted">Not enough price data for this crop and area yet.</p>;
  const sym = symbolFor(countries, i.currency);
  return (
    <div className="space-y-2 text-sm">
      <p>{i.text}</p>
      {i.p25 !== null && i.p75 !== null && (
        <p className="text-muted">
          Middle half of prices: {money(i.p25, sym)}–{money(i.p75, sym, "kg")} ({i.period_type === "month" ? "month of" : "week of"} {fmtDate(i.period_start)})
        </p>
      )}
      {c && (
        <p className={c.difference_pct >= 0 ? "text-ok" : "text-warn"}>
          This buyer offers {money(c.offer_mid_per_kg, sym, "kg")} at the midpoint:{" "}
          <strong>
            {Math.abs(c.difference_pct)}% {c.difference_pct >= 0 ? "above" : "below"}
          </strong>{" "}
          the median.
        </p>
      )}
    </div>
  );
}

export function MatchDetailView({ id }: { id: string }) {
  const toast = useToast();
  const [m, setM] = useState<MatchDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [dialog, setDialog] = useState<"reject" | "note" | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState<MatchAction | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const load = useCallback(() => {
    opsMatchApi
      .get(id)
      .then((d) => {
        setM(d);
        setError(null);
      })
      .catch((e: Error) => setError(e.message));
  }, [id]);
  useEffect(load, [load]);

  async function act(action: MatchAction, text?: string) {
    if (!m) return;
    setBusy(action);
    setActionError(null);
    try {
      await opsMatchApi.review(m.id, action, m.version, text);
      toast.show("ok", { approve: "Match approved", reject: "Match rejected", note: "Note saved", connect: "Farmer and buyer connected" }[action]);
      setDialog(null);
      setNote("");
      load();
    } catch (e) {
      const err = e as ApiError;
      const msg = err.code === "conflict" ? CONFLICT : err.message;
      if (dialog) setActionError(msg);
      else toast.show("bad", msg);
      if (err.code === "not_eligible") load();
    } finally {
      setBusy(null);
    }
  }

  if (error) return <Alert tone="bad">{error}</Alert>;
  if (!m) return <Spinner />;
  const point = m.crop.point;
  const reqCentre = m.request.areas.find((a) => a.centre)?.centre ?? null;

  return (
    <div className="space-y-6">
      <div>
        <Link href="/ops/matches" className="text-sm text-orange-ink hover:underline">
          ← Matches
        </Link>
        <div className="mt-2 flex flex-wrap items-center gap-3">
          <h1 className="font-display text-2xl font-bold text-navy">
            {m.crop_name}: {m.farmer?.name ?? "Farmer"} → {m.buyer.company_name ?? m.buyer.name}
          </h1>
          <ScorePill score={m.score} />
          <MatchStatusPill status={m.status} />
        </div>
        <p className="mt-1 text-sm text-muted">
          Found {fmtDate(m.created_at, true)} · version {m.version}
          {m.status_reason && ` · ${m.status_reason}`}
        </p>
        <div className="mt-2">
          <FlagChips flags={m.flags} />
        </div>
      </div>

      {!m.eligible && <Alert tone="warn">This pair is not eligible any more: {m.ineligible_reason}</Alert>}

      <Section title="Decision">
        {m.ops_note && <p className="mb-3 text-sm">Ops note: “{m.ops_note}”</p>}
        <div className="flex flex-wrap gap-2">
          {m.can.approve && (
            <Button onClick={() => act("approve")} loading={busy === "approve"}>
              Approve and notify
            </Button>
          )}
          {m.can.connect && (
            <Button onClick={() => act("connect")} loading={busy === "connect"}>
              Connect farmer and buyer
            </Button>
          )}
          {m.can.reject && (
            <Button variant="secondary" onClick={() => setDialog("reject")}>
              Reject
            </Button>
          )}
          <Button variant="secondary" onClick={() => setDialog("note")}>
            Add note
          </Button>
        </div>
        <p className="mt-3 text-xs text-muted">
          Approving sends the farmer a WhatsApp message (one match a day per farmer) and shows the match to the buyer. Contact details are shared only after both are
          interested and you connect them.
        </p>
      </Section>

      <div className="grid gap-6 lg:grid-cols-2">
        <Section title="Farmer's crop">
          <Fields
            rows={[
              ["Farmer", <Link key="f" href={`/ops/farmers/${m.farmer_detail.id}`} className="text-orange-ink hover:underline">{m.farmer_detail.full_name ?? m.farmer_detail.phone_masked}</Link>],
              ["Phone", m.farmer_detail.wa_id],
              ["Crop", <Link key="c" href={`/ops/crops/${m.crop.id}`} className="text-orange-ink hover:underline">{m.crop.crop_name}{m.crop.variety_name ? ` (${m.crop.variety_name})` : ""}</Link>],
              ["Harvest", fmtMonth(m.crop.expected_harvest_month)],
              ["For sale", m.quantity_available],
              ["Field", `${fmtNum(m.crop.area_value)} ${m.crop.area_unit} (${fmtNum(m.crop.area_hectares, 2)} ha)`],
              ["Farm area", m.crop.farm_area ?? "Not known"],
              ["Address", m.farmer_detail.address_text],
            ]}
          />
          {point && (
            <div className="mt-4">
              <MapEmbed lat={point[0]} lng={point[1]} label="Field location" />
            </div>
          )}
          {m.crop.photos.length > 0 && (
            <div className="mt-4 grid grid-cols-2 gap-3">
              {m.crop.photos.slice(0, 4).map((p, i) => (
                <FilePreview key={p.id} file={p.file} label={`Crop photo ${i + 1}`} height="h-40" />
              ))}
            </div>
          )}
        </Section>
        <Section title="Buyer's request">
          <p className="mb-3 text-sm">
            <Link href={`/ops/buying-requests/${m.request.id}`} className="text-orange-ink hover:underline">
              Open the request
            </Link>{" "}
            ·{" "}
            <Link href={`/ops/matches/request/${m.request.id}`} className="text-orange-ink hover:underline">
              All matches for it
            </Link>
          </p>
          <Fields
            rows={[
              ["Buyer", m.buyer_detail.company_name ?? m.buyer_detail.name],
              ["Verified", m.buyer_detail.verified ? "Yes" : `No (${m.buyer_detail.status ?? "no profile"})`],
              ["Sourcing areas", m.request.areas.map((a) => (a.label ? `${a.text} (${a.label})` : `${a.text} (not recognised)`)).join("; ")],
            ]}
          />
          <div className="mt-4">
            <RequestFacts r={m.request} perKg />
          </div>
          {!point && reqCentre && (
            <div className="mt-4">
              <MapEmbed lat={reqCentre[0]} lng={reqCentre[1]} label="Buyer's sourcing area" />
            </div>
          )}
        </Section>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Section title="Why this match">
          <ScoreBreakdown m={m} />
        </Section>
        <Section title="Price check">
          <PriceCompare m={m} />
        </Section>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Section title="Answers">
          <Fields
            rows={[
              ["Farmer", m.farmer_response === "interested" ? "Interested" : m.farmer_response === "not_interested" ? "Not interested" : "No answer yet"],
              ["Buyer", m.buyer_response === "interested" ? "Interested" : m.buyer_response === "not_interested" ? "Not interested" : "No answer yet"],
              ["Farmer messaged", fmtDate(m.notified_farmer_at, true)],
              ["Connected", fmtDate(m.connected_at, true)],
            ]}
          />
          {m.notifications.length > 0 && (
            <ul className="mt-3 space-y-1 text-xs text-muted">
              {m.notifications.map((n, i) => (
                <li key={i}>
                  WhatsApp {n.kind === "match_found" ? "match message" : "contact details"}: {n.status}
                  {n.result ? ` (${n.result})` : ""} · {fmtDate(n.sent_at ?? n.created_at, true)}
                </li>
              ))}
            </ul>
          )}
        </Section>
        <Section title="History">
          <ol className="space-y-2 text-sm">
            {m.events.map((e, i) => (
              <li key={i} className="border-l-2 border-line pl-3">
                <span className="font-medium">{EVENT_LABEL[e.event] ?? e.event}</span>
                <span className="text-muted">
                  {" "}
                  · {e.by} · {fmtDate(e.at, true)}
                </span>
                {e.note && <div className="text-muted">{e.note}</div>}
              </li>
            ))}
          </ol>
        </Section>
      </div>

      {dialog && (
        <Modal title={DIALOG[dialog].title} onClose={() => setDialog(null)}>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (!note.trim()) return setActionError("Please write a note.");
              act(dialog, note.trim());
            }}
            className="space-y-4"
          >
            <TextArea label={DIALOG[dialog].label} value={note} onChange={(e) => setNote(e.target.value)} rows={4} maxLength={2000} error={actionError ?? undefined} />
            <div className="flex justify-end gap-2">
              <Button type="button" variant="secondary" onClick={() => setDialog(null)}>
                Cancel
              </Button>
              <Button type="submit" variant={dialog === "reject" ? "danger" : "primary"} loading={busy === dialog}>
                {DIALOG[dialog].button}
              </Button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  );
}
