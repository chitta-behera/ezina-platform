"use client";

import { useMemo, useState } from "react";
import { SOURCE_LABEL, type PriceSource, type PriceStat } from "@/lib/prices";
import { money } from "@/lib/countries";

// Categorical slots 1–3 of the validated reference palette (light; the console has no dark mode). Two of them are below
// 3:1 against white, so every line is direct-labelled and the table view below the chart carries the numbers.
const COLOR: Partial<Record<PriceSource, string>> = { combined: "#257de0", offers: "#f47230", market: "#00b894" };
const ORDER: PriceSource[] = ["combined", "offers", "market"];
const W = 720;
const H = 280;
const PAD = { top: 16, right: 96, bottom: 32, left: 56 };

function niceMax(v: number): number {
  if (v <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(v));
  return Math.ceil(v / p) * p;
}

function label(period: string, type: "week" | "month"): string {
  const d = new Date(`${period}T00:00:00`);
  return type === "month" ? d.toLocaleDateString("en-GB", { month: "short", year: "2-digit" }) : d.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
}

/** Median price per kg over time, one line per source, with the combined middle half (p25–p75) as a band. */
export function PriceTrend({ stats, periodType, currency, symbol }: { stats: PriceStat[]; periodType: "week" | "month"; currency: string; symbol?: string }) {
  const [hover, setHover] = useState<number | null>(null);
  const periods = useMemo(() => [...new Set(stats.map((s) => s.period_start))].sort(), [stats]);
  const series = useMemo(
    () =>
      ORDER.map((src) => ({ src, rows: new Map(stats.filter((s) => s.source === src && s.median !== null).map((s) => [s.period_start, s])) })).filter(
        (s) => s.rows.size > 0,
      ),
    [stats],
  );
  if (periods.length === 0 || series.length === 0) return <p className="py-10 text-center text-sm text-muted">No prices for these filters yet.</p>;

  const top = niceMax(Math.max(...stats.map((s) => Math.max(s.p75 ?? 0, s.median ?? 0))) * 1.1);
  const iw = W - PAD.left - PAD.right;
  const ih = H - PAD.top - PAD.bottom;
  const x = (i: number) => PAD.left + (periods.length === 1 ? iw / 2 : (i / (periods.length - 1)) * iw);
  const y = (v: number) => PAD.top + ih - (v / top) * ih;
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((t) => t * top);
  const combined = series.find((s) => s.src === "combined");
  const band = combined
    ? periods
        .map((p, i) => ({ i, s: combined.rows.get(p) }))
        .filter((r): r is { i: number; s: PriceStat } => !!r.s && r.s.p25 !== null && r.s.p75 !== null)
    : [];
  const bandPath =
    band.length > 1
      ? `M${band.map((r) => `${x(r.i)},${y(r.s.p75!)}`).join("L")}L${[...band]
          .reverse()
          .map((r) => `${x(r.i)},${y(r.s.p25!)}`)
          .join("L")}Z`
      : null;
  const step = Math.max(1, Math.ceil(periods.length / 8));
  const fmt = (v: number | null) => (v === null ? "—" : v.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 }));

  return (
    <div>
      <ul className="mb-2 flex flex-wrap gap-4 text-xs text-ink" aria-label="Legend">
        {series.map((s) => (
          <li key={s.src} className="flex items-center gap-1.5">
            <span className="inline-block h-0.5 w-4 rounded" style={{ background: COLOR[s.src] }} aria-hidden />
            {SOURCE_LABEL[s.src]}
          </li>
        ))}
        {bandPath && (
          <li className="flex items-center gap-1.5">
            <span className="inline-block h-2.5 w-4 rounded-sm" style={{ background: COLOR.combined, opacity: 0.15 }} aria-hidden />
            Middle half of prices (combined)
          </li>
        )}
        <li className="flex items-center gap-1.5 text-muted">
          <svg width="10" height="10" aria-hidden>
            <circle cx="5" cy="5" r="3.5" fill="#fff" stroke="#5a6570" strokeWidth="1.5" />
          </svg>
          Not published (too few buyers)
        </li>
      </ul>
      <div className="relative">
        <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label={`Median price per kg in ${currency}, by ${periodType}`} onMouseLeave={() => setHover(null)}>
          {ticks.map((t) => (
            <g key={t}>
              <line x1={PAD.left} x2={W - PAD.right} y1={y(t)} y2={y(t)} stroke="#e8e2d4" strokeWidth={1} />
              <text x={PAD.left - 8} y={y(t)} textAnchor="end" dominantBaseline="middle" className="fill-muted text-[11px]">
                {fmt(t)}
              </text>
            </g>
          ))}
          {periods.map((p, i) =>
            i % step === 0 || i === periods.length - 1 ? (
              <text key={p} x={x(i)} y={H - 10} textAnchor="middle" className="fill-muted text-[11px]">
                {label(p, periodType)}
              </text>
            ) : null,
          )}
          {bandPath && <path d={bandPath} fill={COLOR.combined} opacity={0.12} />}
          {hover !== null && <line x1={x(hover)} x2={x(hover)} y1={PAD.top} y2={PAD.top + ih} stroke="#5a6570" strokeWidth={1} />}
          {series.map((s) => {
            const pts = periods.map((p, i) => ({ i, st: s.rows.get(p) })).filter((r): r is { i: number; st: PriceStat } => !!r.st);
            const last = pts[pts.length - 1];
            if (!last) return null;
            return (
              <g key={s.src}>
                {pts.length > 1 && (
                  <path
                    d={`M${pts.map((r) => `${x(r.i)},${y(r.st.median!)}`).join("L")}`}
                    fill="none"
                    stroke={COLOR[s.src]}
                    strokeWidth={2}
                    strokeLinejoin="round"
                    strokeLinecap="round"
                  />
                )}
                {pts.map((r) => (
                  <circle
                    key={r.i}
                    cx={x(r.i)}
                    cy={y(r.st.median!)}
                    r={hover === r.i ? 5 : 4}
                    fill={r.st.published ? COLOR[s.src] : "#fff"}
                    stroke={r.st.published ? "#fff" : COLOR[s.src]}
                    strokeWidth={2}
                  />
                ))}
                <text x={x(last.i) + 10} y={y(last.st.median!)} dominantBaseline="middle" className="fill-ink text-[11px] font-semibold">
                  {SOURCE_LABEL[s.src]} {fmt(last.st.median)}
                </text>
              </g>
            );
          })}
          {periods.map((p, i) => {
            const half = periods.length === 1 ? iw / 2 : iw / (periods.length - 1) / 2;
            return <rect key={p} x={x(i) - half} y={PAD.top} width={half * 2} height={ih} fill="transparent" onMouseEnter={() => setHover(i)} onFocus={() => setHover(i)} />;
          })}
        </svg>
        {hover !== null && periods[hover] && (
          <div
            className="pointer-events-none absolute top-2 z-10 min-w-44 rounded-md border border-line bg-paper px-3 py-2 text-xs shadow-md"
            style={{ left: `${(x(hover) / W) * 100}%`, transform: x(hover) > W / 2 ? "translateX(calc(-100% - 12px))" : "translateX(12px)" }}
          >
            <div className="mb-1 font-semibold text-ink">
              {periodType === "month" ? "Month of" : "Week of"} {label(periods[hover]!, periodType)}
            </div>
            {series.map((s) => {
              const st = s.rows.get(periods[hover]!);
              return (
                <div key={s.src} className="flex items-center justify-between gap-3">
                  <span className="flex items-center gap-1.5">
                    <span className="inline-block size-2 rounded-full" style={{ background: COLOR[s.src] }} aria-hidden />
                    {SOURCE_LABEL[s.src]}
                  </span>
                  <span className="tabular-nums">
                    {st ? money(st.median, symbol ?? currency, "kg") : "—"}
                    {st && !st.published && " (not published)"}
                  </span>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
