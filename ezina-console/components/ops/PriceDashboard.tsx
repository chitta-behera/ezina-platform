"use client";

import { useCallback, useEffect, useState } from "react";
import { Section } from "@/components/ops/Detail";
import { PriceTrend } from "@/components/ops/PriceTrend";
import { useToast } from "@/components/ops/Toast";
import { Alert, Button, Spinner } from "@/components/ui";
import { referenceApi } from "@/lib/buying";
import { fmtDate } from "@/lib/ops";
import { SOURCE_LABEL, priceApi, type MarketImport, type PriceStat } from "@/lib/prices";
import { useCountries } from "@/lib/countries";

const control = "rounded-[var(--radius-btn)] border border-line bg-paper px-2 py-1.5 text-sm";
const num = (v: number | null) => (v === null ? "—" : v.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 }));

function ImportPanel() {
  const toast = useToast();
  const [items, setItems] = useState<MarketImport[] | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [last, setLast] = useState<MarketImport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    priceApi
      .imports()
      .then((r) => setItems(r.items))
      .catch((e: Error) => setError(e.message));
  }, []);
  useEffect(load, [load]);

  async function upload() {
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      const r = await priceApi.upload(file);
      setLast(r);
      setFile(null);
      toast.show("ok", `${r.rows_imported} of ${r.rows_total} rows imported`);
      load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function remove(m: MarketImport) {
    if (!window.confirm(`Delete the import “${m.filename}” and its ${m.rows_imported} prices?`)) return;
    try {
      const r = await priceApi.removeImport(m.id);
      toast.show("ok", `${r.observations_removed} prices removed`);
      load();
    } catch (e) {
      toast.show("bad", (e as Error).message);
    }
  }

  return (
    <Section title="Market price data">
      <p className="text-sm text-muted">
        Upload a CSV with the columns <code>country, market, crop, variety_grade, unit, price, currency, date</code> (up to 5,000 rows, 2 MB). Prices are converted to per kg;
        the figures are updated by the nightly price job (or run it from Matching settings).
      </p>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <input type="file" accept=".csv,text/csv" aria-label="CSV file" onChange={(e) => setFile(e.target.files?.[0] ?? null)} className="text-sm" />
        <Button onClick={upload} loading={busy} disabled={!file}>
          Import
        </Button>
      </div>
      {error && (
        <div className="mt-3">
          <Alert tone="bad">{error}</Alert>
        </div>
      )}
      {last && last.errors.length > 0 && (
        <div className="mt-3">
          <Alert tone="warn">
            {last.errors.length} row{last.errors.length === 1 ? "" : "s"} skipped:
            <ul className="mt-1 list-disc pl-5">
              {last.errors.slice(0, 10).map((e, i) => (
                <li key={i}>
                  Row {e.row}, {e.field}: {e.message}
                </li>
              ))}
            </ul>
          </Alert>
        </div>
      )}
      {!items ? (
        <Spinner />
      ) : items.length > 0 ? (
        <table className="mt-4 w-full text-left text-sm">
          <thead className="text-xs text-muted uppercase">
            <tr>
              <th className="py-1 pr-3 font-semibold">File</th>
              <th className="py-1 pr-3 font-semibold">Rows</th>
              <th className="py-1 pr-3 font-semibold">Status</th>
              <th className="py-1 pr-3 font-semibold">Uploaded</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {items.map((m) => (
              <tr key={m.id} className="border-t border-line">
                <td className="py-1.5 pr-3">{m.filename}</td>
                <td className="py-1.5 pr-3 tabular-nums">
                  {m.rows_imported} / {m.rows_total}
                </td>
                <td className="py-1.5 pr-3">{m.status}</td>
                <td className="py-1.5 pr-3 text-muted">{fmtDate(m.created_at, true)}</td>
                <td className="py-1.5 text-right">
                  {m.status !== "deleted" && (
                    <button onClick={() => remove(m)} className="text-xs text-bad underline">
                      Delete
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
    </Section>
  );
}

export function PriceDashboard() {
  const countries = useCountries();
  const [chosen, setCountry] = useState("");
  // until one is chosen: the default country (Zambia)
  const country = chosen || countries.find((c) => c.default)?.code || countries[0]?.code || "";
  const [crop, setCrop] = useState("");
  const [grade, setGrade] = useState("any");
  const [area, setArea] = useState("*");
  const [periodType, setPeriodType] = useState<"week" | "month">("month");
  const [crops, setCrops] = useState<{ id: string; name: string }[]>([]);
  const [grades, setGrades] = useState<{ code: string; label: string }[]>([]);
  const [areas, setAreas] = useState<{ id: string; name: string; level: number }[]>([]);
  const [stats, setStats] = useState<PriceStat[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    referenceApi
      .crops()
      .then((r) => {
        setCrops(r.items);
        setCrop((c) => c || r.items[0]?.id || "");
      })
      .catch(() => undefined);
  }, []);
  useEffect(() => {
    referenceApi.grades(crop || undefined).then((r) => setGrades(r.items)).catch(() => undefined);
  }, [crop]);
  useEffect(() => {
    if (!country) return;
    priceApi.areas(country).then((r) => setAreas(r.items)).catch(() => setAreas([]));
  }, [country]);
  useEffect(() => {
    if (!crop || !country) return;
    priceApi
      .stats({ country, crop, grade, area, period_type: periodType })
      .then((r) => {
        setStats(r.items);
        setError(null);
      })
      .catch((e: Error) => setError(e.message));
  }, [country, crop, grade, area, periodType]);

  const info = countries.find((c) => c.code === country);
  const currency = info?.currency ?? "";
  const symbol = info?.currency_symbol ?? currency;
  const rows = (stats ?? []).slice().sort((a, b) => (a.period_start < b.period_start ? 1 : a.period_start > b.period_start ? -1 : a.source.localeCompare(b.source)));
  const latestCombined = rows.find((s) => s.source === "combined");

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-display text-2xl font-bold text-navy">Prices</h1>
        <p className="text-sm text-muted">
          Medians per kg from buyers&apos; approved offers, deals and market data. Offer figures are shown to buyers only when at least 3 different buyers are behind them;
          currencies are never mixed.
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <select aria-label="Country" value={country} onChange={(e) => (setCountry(e.target.value), setArea("*"))} className={control}>
          {countries.map((c) => (
            <option key={c.code} value={c.code}>
              {c.name}
            </option>
          ))}
        </select>
        <select aria-label="Crop" value={crop} onChange={(e) => setCrop(e.target.value)} className={control}>
          {crops.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
        <select aria-label="Grade" value={grade} onChange={(e) => setGrade(e.target.value)} className={control}>
          {(grades.length ? grades : [{ code: "any", label: "Any grade" }]).map((g) => (
            <option key={g.code} value={g.code}>
              {g.code === "any" ? "All grades" : g.label}
            </option>
          ))}
        </select>
        <select aria-label="Area" value={area} onChange={(e) => setArea(e.target.value)} className={control}>
          <option value="*">Whole country</option>
          {areas
            .filter((a) => a.level === 1)
            .map((a) => (
              <option key={a.id} value={a.id}>
                {a.name}
              </option>
            ))}
        </select>
        <div className="flex rounded-[var(--radius-btn)] border border-line bg-paper p-0.5 text-sm" role="group" aria-label="Period">
          {(["month", "week"] as const).map((p) => (
            <button key={p} onClick={() => setPeriodType(p)} aria-pressed={periodType === p} className={`rounded px-3 py-1 ${periodType === p ? "bg-navy text-white" : "text-muted"}`}>
              {p === "month" ? "Monthly" : "Weekly"}
            </button>
          ))}
        </div>
      </div>
      {error && <Alert tone="bad">{error}</Alert>}

      <Section title={`Median price per kg (${currency})`}>{!stats ? <Spinner /> : <PriceTrend stats={stats} periodType={periodType} currency={currency} symbol={symbol} />}</Section>

      {latestCombined && (
        <Section title="Where the latest figure comes from">
          <p className="text-sm">
            {periodType === "month" ? "Month of" : "Week of"} {fmtDate(latestCombined.period_start)}: median <strong>{num(latestCombined.median)} {currency}/kg</strong> from{" "}
            {Object.entries(latestCombined.source_counts)
              .map(([k, n]) => `${n} ${SOURCE_LABEL[k as keyof typeof SOURCE_LABEL]?.toLowerCase() ?? k}`)
              .join(", ")}
            {latestCombined.change_pct !== null && ` · ${latestCombined.change_pct >= 0 ? "+" : ""}${latestCombined.change_pct}% on the previous ${periodType}`}
          </p>
        </Section>
      )}

      {stats && stats.length > 0 && (
        <Section title="Table view">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="text-xs text-muted uppercase">
                <tr>
                  <th className="py-1 pr-3 font-semibold">Period</th>
                  <th className="py-1 pr-3 font-semibold">Source</th>
                  <th className="py-1 pr-3 text-right font-semibold">Median</th>
                  <th className="py-1 pr-3 text-right font-semibold">p25–p75</th>
                  <th className="py-1 pr-3 text-right font-semibold">Min–max</th>
                  <th className="py-1 pr-3 text-right font-semibold">Prices</th>
                  <th className="py-1 pr-3 text-right font-semibold">Buyers</th>
                  <th className="py-1 pr-3 text-right font-semibold">Change</th>
                  <th className="py-1 font-semibold">Shown to buyers</th>
                </tr>
              </thead>
              <tbody className="tabular-nums">
                {rows.map((s) => (
                  <tr key={`${s.period_start}-${s.source}`} className="border-t border-line">
                    <td className="py-1.5 pr-3">{fmtDate(s.period_start)}</td>
                    <td className="py-1.5 pr-3">{SOURCE_LABEL[s.source]}</td>
                    <td className="py-1.5 pr-3 text-right">{num(s.median)}</td>
                    <td className="py-1.5 pr-3 text-right">
                      {num(s.p25)}–{num(s.p75)}
                    </td>
                    <td className="py-1.5 pr-3 text-right">
                      {num(s.min)}–{num(s.max)}
                    </td>
                    <td className="py-1.5 pr-3 text-right">{s.n_obs}</td>
                    <td className="py-1.5 pr-3 text-right">{s.n_buyers}</td>
                    <td className="py-1.5 pr-3 text-right">{s.change_pct === null ? "—" : `${s.change_pct >= 0 ? "+" : ""}${s.change_pct}%`}</td>
                    <td className="py-1.5">{s.published ? "Yes" : "No (too few buyers)"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Section>
      )}

      <ImportPanel />
    </div>
  );
}
