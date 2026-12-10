"use client";

import { useCallback, useEffect, useState } from "react";
import { Section } from "@/components/ops/Detail";
import { useToast } from "@/components/ops/Toast";
import { Alert, Button, Spinner } from "@/components/ui";
import { opsMatchApi, type ConfigChange, type ConfigSetting, type JobRun } from "@/lib/matching";
import { fmtDate } from "@/lib/ops";

const JOBS: Record<string, { label: string; what: string }> = {
  match_triggers: {
    label: "Match new approvals",
    what: "Finds farmers for crops and buying requests approved or changed since the last run. Runs every 30 seconds.",
  },
  match_sweep: {
    label: "Send approved matches to farmers",
    what: "Closes matches that are no longer valid and sends the WhatsApp message for matches Ops approved (one per farmer per day). Buyers see the match at the same time. Runs every 5 minutes.",
  },
  match_nightly: {
    label: "Full re-match",
    what: "Checks every approved crop against every active buying request. Run it once after setup to match existing data. Runs every night.",
  },
  buyer_digest: {
    label: "Email buyers their new matches",
    what: "One summary email per buyer listing the matches they can now see. Does not message farmers. Runs every night.",
  },
  price_aggregation: {
    label: "Update price figures",
    what: "Recalculates the price figures from buyer offers and market data. Runs every night.",
  },
  expiry: {
    label: "Expire old buying requests",
    what: "Closes buying requests after their last day and warns buyers 3 days before. Runs every hour.",
  },
};
const jobLabel = (name: string) => JOBS[name]?.label ?? name;

/** Matching weights, threshold and limits (admins edit, Ops read), every change audited; and the background jobs. */
export function MatchingSettings({ isAdmin }: { isAdmin: boolean }) {
  const toast = useToast();
  const [settings, setSettings] = useState<ConfigSetting[] | null>(null);
  const [changes, setChanges] = useState<ConfigChange[]>([]);
  const [draft, setDraft] = useState<Record<string, number | boolean>>({});
  const [runs, setRuns] = useState<JobRun[]>([]);
  const [jobs, setJobs] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);
  const [running, setRunning] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    opsMatchApi
      .config()
      .then((r) => {
        setSettings(r.settings);
        setChanges(r.changes);
        setDraft({});
      })
      .catch((e: Error) => setError(e.message));
    opsMatchApi
      .jobs()
      .then((r) => {
        setRuns(r.items);
        setJobs(r.jobs);
      })
      .catch(() => undefined);
  }, []);
  useEffect(load, [load]);

  async function save() {
    setSaving(true);
    setError(null);
    try {
      await opsMatchApi.saveConfig(draft);
      toast.show("ok", "Settings saved. They apply from the next matching run.");
      load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }

  async function run(name: string) {
    setRunning(name);
    try {
      const r = await opsMatchApi.runJob(name);
      toast.show("ok", r.counts ? `${jobLabel(name)}: done` : `${jobLabel(name)} is already running`);
      load();
    } catch (e) {
      toast.show("bad", (e as Error).message);
    } finally {
      setRunning(null);
    }
  }

  if (!settings) return error ? <Alert tone="bad">{error}</Alert> : <Spinner />;
  const value = (s: ConfigSetting) => (s.key in draft ? draft[s.key] : s.value);
  const weights = settings.filter((s) => s.key.startsWith("weight_"));
  const total = weights.reduce((n, s) => n + Number(value(s)), 0);
  const dirty = Object.keys(draft).length > 0;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-display text-2xl font-bold text-navy">Matching settings</h1>
        <p className="text-sm text-muted">{isAdmin ? "Changes are recorded with your name." : "Only admins can change these settings."}</p>
      </div>
      <Section title="Settings">
        <div className="grid gap-4 sm:grid-cols-2">
          {settings.map((s) => (
            <label key={s.key} className="block text-sm">
              <span className="font-medium text-ink">{s.label}</span>
              {s.type === "bool" ? (
                <span className="mt-1 flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={Boolean(value(s))}
                    disabled={!isAdmin}
                    onChange={(e) => setDraft({ ...draft, [s.key]: e.target.checked })}
                    aria-label={s.label}
                  />
                  <span className="text-muted">{value(s) ? "On" : "Off"}</span>
                </span>
              ) : (
                <input
                  type="number"
                  aria-label={s.label}
                  value={String(value(s))}
                  min={s.min ?? undefined}
                  max={s.max ?? undefined}
                  step={s.key === "price_deal_weight" ? 0.5 : 1}
                  disabled={!isAdmin}
                  onChange={(e) => setDraft({ ...draft, [s.key]: e.target.value === "" ? 0 : Number(e.target.value) })}
                  className="mt-1 block w-32 rounded-[var(--radius-btn)] border border-line bg-paper px-2 py-1.5"
                />
              )}
              <span className="mt-0.5 block text-xs text-muted">Default {String(s.default)}</span>
            </label>
          ))}
        </div>
        <p className="mt-4 text-sm text-muted">
          The weights add up to {total}; each is scaled so a perfect match scores 100.
        </p>
        {error && (
          <div className="mt-3">
            <Alert tone="bad">{error}</Alert>
          </div>
        )}
        {isAdmin && (
          <div className="mt-4 flex gap-2">
            <Button onClick={save} loading={saving} disabled={!dirty}>
              Save settings
            </Button>
            {dirty && (
              <Button variant="secondary" onClick={() => setDraft({})}>
                Discard
              </Button>
            )}
          </div>
        )}
      </Section>

      {changes.length > 0 && (
        <Section title="Change log">
          <ul className="space-y-1 text-sm">
            {changes.map((c, i) => (
              <li key={i}>
                <span className="font-medium">{settings.find((s) => s.key === c.key)?.label ?? c.key}</span>: {String(c.old_value)} → {String(c.new_value)}
                <span className="text-muted">
                  {" "}
                  · {c.by} · {fmtDate(c.at, true)}
                </span>
              </li>
            ))}
          </ul>
        </Section>
      )}

      <Section title="Background jobs">
        <p className="mb-3 text-sm text-muted">
          These run on their own while background jobs are on (<code>CORE_JOBS_ENABLED=true</code>).{isAdmin && " Run now starts one at once."}
        </p>
        <ul className="mb-5 divide-y divide-line rounded-[var(--radius-card)] border border-line">
          {(jobs.length ? jobs : Object.keys(JOBS)).map((j) => (
            <li key={j} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
              <div className="min-w-0 flex-1">
                <div className="text-sm font-semibold text-ink">{jobLabel(j)}</div>
                <div className="text-xs text-muted">{JOBS[j]?.what}</div>
              </div>
              {isAdmin && (
                <Button variant="secondary" onClick={() => run(j)} loading={running === j} className="py-1.5" aria-label={`Run now: ${jobLabel(j)}`}>
                  Run now
                </Button>
              )}
            </li>
          ))}
        </ul>
        <h3 className="mb-2 text-sm font-semibold text-navy">Recent runs</h3>
        {runs.length === 0 ? (
          <p className="text-sm text-muted">No runs recorded yet.</p>
        ) : (
          <table className="w-full text-left text-sm">
            <thead className="text-xs text-muted uppercase">
              <tr>
                <th className="py-1 pr-3 font-semibold">Job</th>
                <th className="py-1 pr-3 font-semibold">Started</th>
                <th className="py-1 pr-3 font-semibold">Status</th>
                <th className="py-1 font-semibold">Result</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((r) => (
                <tr key={r.id} className="border-t border-line align-top">
                  <td className="py-1.5 pr-3">{jobLabel(r.job)}</td>
                  <td className="py-1.5 pr-3 whitespace-nowrap text-muted">{fmtDate(r.started_at, true)}</td>
                  <td className={`py-1.5 pr-3 ${r.status === "failed" ? "font-semibold text-bad" : ""}`}>{r.status}</td>
                  <td className="py-1.5 text-xs break-all text-muted">
                    {r.error ??
                      Object.entries(r.counts ?? {})
                        .filter(([, v]) => typeof v !== "object")
                        .map(([k, v]) => `${k.replace(/_/g, " ")} ${String(v)}`)
                        .join(" · ")}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Section>
    </div>
  );
}
