"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { FlagChips, MatchStatusPill, ScorePill } from "@/components/matching/MatchBadges";
import { Pagination, QueueTabs } from "@/components/ops/QueueTabs";
import { useToast } from "@/components/ops/Toast";
import { Alert, Button, Spinner } from "@/components/ui";
import { referenceApi, type AreaOption, type Page } from "@/lib/buying";
import { MATCH_TABS, opsMatchApi, type Flag, type MatchCounts, type MatchFilters, type MatchRow, type MatchTab } from "@/lib/matching";
import { fmtDate } from "@/lib/ops";
import { useCountries } from "@/lib/countries";

const LIMIT = 25;
const control = "rounded-[var(--radius-btn)] border border-line bg-paper px-2 py-1.5 text-sm";

export function MatchQueue() {
  const countries = useCountries();
  const toast = useToast();
  const [tab, setTab] = useState<MatchTab | "">("suggested");
  const [f, setF] = useState<MatchFilters>({ sort: "score", order: "desc" });
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<(Page<MatchRow> & { flags: Flag[] }) | null>(null);
  const [counts, setCounts] = useState<MatchCounts | null>(null);
  const [crops, setCrops] = useState<{ id: string; name: string }[]>([]);
  const [areas, setAreas] = useState<AreaOption[]>([]);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    referenceApi.crops().then((r) => setCrops(r.items)).catch(() => undefined);
  }, []);
  useEffect(() => {
    opsMatchApi.counts().then(setCounts).catch(() => undefined);
  }, [tick]);
  useEffect(() => {
    if (!f.country) return;
    referenceApi.areas(f.country, undefined, 1).then((r) => setAreas(r.items)).catch(() => setAreas([]));
  }, [f.country]);

  useEffect(() => {
    const t = setTimeout(() => {
      opsMatchApi
        .list({ ...f, q: f.q?.trim(), tab, limit: LIMIT, offset })
        .then((d) => {
          setData(d);
          setError(null);
          setPicked(new Set());
        })
        .catch((e: Error) => setError(e.message));
    }, 200);
    return () => clearTimeout(t);
  }, [f, tab, offset, tick]);

  const set = useCallback((patch: Partial<MatchFilters>) => {
    setF((old) => ({ ...old, ...patch }));
    setOffset(0);
  }, []);

  const tabCounts = counts ? Object.fromEntries([...MATCH_TABS.map((t) => [t.value, counts[`tab_${t.value}`]]), ["all", counts.all]]) : null;
  const approvable = data?.items.filter((m) => m.status === "suggested") ?? [];
  const allPicked = approvable.length > 0 && approvable.every((m) => picked.has(m.id));

  async function bulkApprove() {
    if (!data) return;
    setBusy(true);
    try {
      const items = data.items.filter((m) => picked.has(m.id)).map((m) => ({ id: m.id, expected_version: m.version }));
      const r = await opsMatchApi.bulkApprove(items);
      const failed = r.results.filter((x) => !x.ok);
      toast.show(failed.length ? "bad" : "ok", `${r.approved} approved${failed.length ? `, ${failed.length} not: ${failed[0]?.message ?? ""}` : ""}`);
      setTick((n) => n + 1);
    } catch (e) {
      toast.show("bad", (e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-bold text-navy">Matches</h1>
          <p className="text-sm text-muted">Approved crops matched to active buying requests. Check each match before the farmer and the buyer see it.</p>
        </div>
        <input
          type="search"
          placeholder="Search farmer, buyer or company"
          value={f.q ?? ""}
          onChange={(e) => set({ q: e.target.value })}
          aria-label="Search matches"
          className="w-72 rounded-[var(--radius-btn)] border border-line bg-paper px-3 py-2 text-sm"
        />
      </div>
      <div className="mt-6">
        <QueueTabs
          tabs={[...MATCH_TABS, { value: "", label: "All" }]}
          value={tab}
          counts={tabCounts}
          onChange={(v) => {
            setTab(v);
            setOffset(0);
          }}
        />
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <select aria-label="Crop" value={f.crop ?? ""} onChange={(e) => set({ crop: e.target.value })} className={control}>
          <option value="">All crops</option>
          {crops.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
        <select aria-label="Country" value={f.country ?? ""} onChange={(e) => set({ country: e.target.value, district: "" })} className={control}>
          <option value="">All countries</option>
          {countries.map((c) => (
            <option key={c.code} value={c.code}>
              {c.name}
            </option>
          ))}
        </select>
        <select aria-label="District" value={f.district ?? ""} onChange={(e) => set({ district: e.target.value })} className={control} disabled={!f.country}>
          <option value="">{f.country ? "All districts" : "District: pick a country"}</option>
          {(f.country ? areas : []).map((a) => (
            <option key={a.id} value={a.id}>
              {a.name}
            </option>
          ))}
        </select>
        <select aria-label="Flag" value={f.flag ?? ""} onChange={(e) => set({ flag: e.target.value })} className={control}>
          <option value="">Any flags</option>
          {(data?.flags ?? []).map((x) => (
            <option key={x.code} value={x.code}>
              {x.label}
            </option>
          ))}
        </select>
        <label className="flex items-center gap-1 text-sm text-muted">
          Score
          <input type="number" min={0} max={100} aria-label="Minimum score" placeholder="min" value={f.score_min ?? ""} onChange={(e) => set({ score_min: e.target.value === "" ? "" : Number(e.target.value) })} className={`${control} w-16`} />
          –
          <input type="number" min={0} max={100} aria-label="Maximum score" placeholder="max" value={f.score_max ?? ""} onChange={(e) => set({ score_max: e.target.value === "" ? "" : Number(e.target.value) })} className={`${control} w-16`} />
        </label>
        <label className="flex items-center gap-1 text-sm text-muted">
          Found from
          <input type="date" aria-label="Found from" value={f.created_from ?? ""} onChange={(e) => set({ created_from: e.target.value })} className={control} />
        </label>
        <label className="flex items-center gap-1 text-sm text-muted">
          to
          <input type="date" aria-label="Found to" value={f.created_to ?? ""} onChange={(e) => set({ created_to: e.target.value })} className={control} />
        </label>
        <select aria-label="Sort" value={`${f.sort}:${f.order}`} onChange={(e) => {
          const [sort, order] = e.target.value.split(":") as [MatchFilters["sort"], MatchFilters["order"]];
          set({ sort, order });
        }} className={control}>
          <option value="score:desc">Best score first</option>
          <option value="score:asc">Lowest score first</option>
          <option value="created_at:desc">Newest first</option>
          <option value="updated_at:desc">Recently changed</option>
        </select>
      </div>
      {error && (
        <div className="mt-4">
          <Alert tone="bad">{error}</Alert>
        </div>
      )}
      {picked.size > 0 && (
        <div className="mt-3 flex items-center gap-3 rounded-[var(--radius-card)] border border-orange/30 bg-orange-wash px-4 py-2 text-sm">
          <span>{picked.size} selected</span>
          <Button onClick={bulkApprove} loading={busy} className="py-1.5">
            Approve selected
          </Button>
          <button onClick={() => setPicked(new Set())} className="text-muted underline">
            Clear
          </button>
        </div>
      )}
      <div className="mt-4 overflow-x-auto rounded-[var(--radius-card)] border border-line bg-paper">
        {!data ? (
          <Spinner />
        ) : data.items.length === 0 ? (
          <p className="px-4 py-12 text-center text-sm text-muted">No matches here.</p>
        ) : (
          <table className="w-full text-left text-sm">
            <thead className="border-b border-line bg-cream text-xs tracking-wide text-muted uppercase">
              <tr>
                <th className="w-8 px-3 py-3">
                  {approvable.length > 0 && (
                    <input
                      type="checkbox"
                      aria-label="Select all suggested matches on this page"
                      checked={allPicked}
                      onChange={() => setPicked(allPicked ? new Set() : new Set(approvable.map((m) => m.id)))}
                    />
                  )}
                </th>
                <th className="px-3 py-3 font-semibold">Score</th>
                <th className="px-3 py-3 font-semibold">Crop and farm</th>
                <th className="px-3 py-3 font-semibold">Buyer request</th>
                <th className="px-3 py-3 font-semibold">Why</th>
                <th className="px-3 py-3 font-semibold">Status</th>
                <th className="px-3 py-3 font-semibold">Found</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((m) => (
                <tr key={m.id} className="border-b border-line align-top last:border-0 hover:bg-cream/60">
                  <td className="px-3 py-3">
                    {m.status === "suggested" && (
                      <input
                        type="checkbox"
                        aria-label={`Select match ${m.crop_name} for ${m.buyer.company_name ?? m.buyer.name}`}
                        checked={picked.has(m.id)}
                        onChange={() => {
                          const next = new Set(picked);
                          if (next.has(m.id)) next.delete(m.id);
                          else next.add(m.id);
                          setPicked(next);
                        }}
                      />
                    )}
                  </td>
                  <td className="px-3 py-3">
                    <ScorePill score={m.score} />
                  </td>
                  <td className="px-3 py-3">
                    <Link href={`/ops/matches/${m.id}`} className="font-semibold text-navy hover:text-orange-ink hover:underline">
                      {m.crop_name}: {m.farmer?.name ?? "Farmer"}
                    </Link>
                    <div className="text-xs text-muted">
                      {m.district ?? "Location not known"} · {m.quantity_available ?? "—"} · harvest {m.harvest_month ?? "—"}
                    </div>
                  </td>
                  <td className="px-3 py-3">
                    {m.buyer.company_name ?? m.buyer.name}
                    <div className="text-xs text-muted">
                      {m.request_quantity ?? "—"} · {m.request_price ?? "—"}
                    </div>
                    <Link href={`/ops/matches/request/${m.buying_request_id}`} className="text-xs text-orange-ink hover:underline">
                      All matches for this request
                    </Link>
                  </td>
                  <td className="max-w-xs px-3 py-3 text-xs text-muted">
                    <div>{m.reasons.slice(0, 2).join(" · ")}</div>
                    <div className="mt-1">
                      <FlagChips flags={m.flags} />
                    </div>
                  </td>
                  <td className="px-3 py-3">
                    <MatchStatusPill status={m.status} title={m.status_reason} />
                    {m.status_reason && <div className="mt-1 max-w-[12rem] text-xs text-muted">{m.status_reason}</div>}
                  </td>
                  <td className="px-3 py-3 text-muted">{fmtDate(m.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      {data && <Pagination total={data.total} limit={LIMIT} offset={offset} onChange={setOffset} />}
    </div>
  );
}
