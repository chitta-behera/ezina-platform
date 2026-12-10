"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { FlagChips, MatchStatusPill, ScorePill } from "@/components/matching/MatchBadges";
import { Section } from "@/components/ops/Detail";
import { Alert, Spinner } from "@/components/ui";
import { opsMatchApi, type RequestGroup } from "@/lib/matching";
import { fmtNum } from "@/lib/ops";

const COVERAGE = {
  below_min: { tone: "warn", text: "Together these farmers can't yet cover the buyer's minimum." },
  within: { tone: "ok", text: "Together these farmers can cover the buyer's range." },
  above_max: { tone: "info", text: "Together these farmers have more than the buyer's maximum: pick the best." },
} as const;

function kg(v: number): string {
  return v >= 1000 ? `${fmtNum(v / 1000, 2)} t` : `${fmtNum(v, 0)} kg`;
}

/** All crops matched to one buying request, and whether together they cover the quantity the buyer wants. */
export function MatchGroupView({ requestId }: { requestId: string }) {
  const [closed, setClosed] = useState(false);
  const [g, setG] = useState<RequestGroup | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    opsMatchApi
      .byRequest(requestId, closed)
      .then(setG)
      .catch((e: Error) => setError(e.message));
  }, [requestId, closed]);

  if (error) return <Alert tone="bad">{error}</Alert>;
  if (!g) return <Spinner />;
  const max = Math.max(g.max_qty_kg, g.total_available_kg, 1);
  const cov = COVERAGE[g.coverage];
  return (
    <div className="space-y-6">
      <div>
        <Link href="/ops/matches" className="text-sm text-orange-ink hover:underline">
          ← Matches
        </Link>
        <h1 className="mt-2 font-display text-2xl font-bold text-navy">
          {g.request.crop_name} for {g.buyer.company_name ?? g.buyer.name}
        </h1>
        <p className="text-sm text-muted">
          {g.request.quantity_text} · {g.request.price_text} · {g.request.dates_text} ·{" "}
          <Link href={`/ops/buying-requests/${g.request.id}`} className="text-orange-ink hover:underline">
            open the request
          </Link>
        </p>
      </div>

      <Section title="Supply against demand">
        <p className="text-sm">
          <strong>{kg(g.total_available_kg)}</strong> for sale from {g.items.length} crop{g.items.length === 1 ? "" : "s"}; the buyer wants {kg(g.min_qty_kg)}–{kg(g.max_qty_kg)}.
        </p>
        <div className="relative mt-3 h-4 rounded-full bg-cream" role="img" aria-label={`${kg(g.total_available_kg)} available against ${kg(g.min_qty_kg)} to ${kg(g.max_qty_kg)} wanted`}>
          <div className="absolute inset-y-0 left-0 rounded-full bg-orange-strong" style={{ width: `${(g.total_available_kg / max) * 100}%` }} />
          <div className="absolute inset-y-[-4px] border-l-2 border-navy" style={{ left: `${(g.min_qty_kg / max) * 100}%` }} title="Minimum" />
          <div className="absolute inset-y-[-4px] border-l-2 border-dashed border-navy" style={{ left: `${(g.max_qty_kg / max) * 100}%` }} title="Maximum" />
        </div>
        <div className="mt-3">
          <Alert tone={cov.tone}>{cov.text}</Alert>
        </div>
      </Section>

      <div className="flex items-center justify-end">
        <label className="flex items-center gap-2 text-sm text-muted">
          <input type="checkbox" checked={closed} onChange={(e) => setClosed(e.target.checked)} />
          Show closed matches
        </label>
      </div>
      <div className="overflow-x-auto rounded-[var(--radius-card)] border border-line bg-paper">
        {g.items.length === 0 ? (
          <p className="px-4 py-12 text-center text-sm text-muted">No matches for this request.</p>
        ) : (
          <table className="w-full text-left text-sm">
            <thead className="border-b border-line bg-cream text-xs tracking-wide text-muted uppercase">
              <tr>
                <th className="px-3 py-3 font-semibold">Score</th>
                <th className="px-3 py-3 font-semibold">Farmer</th>
                <th className="px-3 py-3 font-semibold">For sale</th>
                <th className="px-3 py-3 font-semibold">Harvest</th>
                <th className="px-3 py-3 font-semibold">Flags</th>
                <th className="px-3 py-3 font-semibold">Status</th>
              </tr>
            </thead>
            <tbody>
              {g.items.map((m) => (
                <tr key={m.id} className="border-b border-line last:border-0 hover:bg-cream/60">
                  <td className="px-3 py-3">
                    <ScorePill score={m.score} />
                  </td>
                  <td className="px-3 py-3">
                    <Link href={`/ops/matches/${m.id}`} className="font-semibold text-navy hover:text-orange-ink hover:underline">
                      {m.farmer?.name ?? "Farmer"}
                    </Link>
                    <div className="text-xs text-muted">{m.district ?? "Location not known"}</div>
                  </td>
                  <td className="px-3 py-3">{m.quantity_available}</td>
                  <td className="px-3 py-3">{m.harvest_month}</td>
                  <td className="px-3 py-3">
                    <FlagChips flags={m.flags} />
                  </td>
                  <td className="px-3 py-3">
                    <MatchStatusPill status={m.status} title={m.status_reason} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
