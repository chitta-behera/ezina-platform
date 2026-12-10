"use client";

import { useEffect, useId, useState, type ReactNode } from "react";
import { useToast } from "@/components/ops/Toast";
import { Alert, Button, Field, TextArea } from "@/components/ui";
import { ApiError } from "@/lib/api";
import {
  buyingApi,
  checkFields,
  isPack,
  PAYMENT_METHOD_LABEL,
  PAYMENT_TERMS_LABEL,
  PER_UNIT_LABEL,
  referenceApi,
  todayIn,
  UNIT_LABEL,
  WEEKDAYS,
  type AreaOption,
  type BuyingRequest,
  type BuyingRequestDetail,
  type FormDefaults,
  type Frequency,
  type PaymentMethod,
  type PaymentTerms,
  type RequestFields,
  type Unit,
} from "@/lib/buying";
import { priceApi, type PriceInsight } from "@/lib/prices";

export const CONFLICT = "This record was just updated by someone else. Reload to see the latest.";
const UNITS: Unit[] = ["kg", "tonne", "bag", "crate"];
const control = "w-full rounded-[var(--radius-btn)] border bg-paper px-3 py-2.5 text-sm text-ink";

type Mode = "new" | "edit" | "renew";
type VarietyMode = "list" | "any" | "other";

interface Props {
  mode: Mode;
  initial: RequestFields;
  defaults: FormDefaults;
  /** the saved request (edit), or the one being renewed */
  source?: BuyingRequest;
  onDone: (r: BuyingRequestDetail) => void;
}

/** Create, edit or renew a buying request: the form, then a summary to check before it is sent. */
export function RequestForm({ mode, initial, defaults, source, onDone }: Props) {
  const toast = useToast();
  const [f, setF] = useState<RequestFields>(() => ({
    ...initial,
    delivery_address: initial.delivery_address ?? (initial.fulfilment_mode === "farmer_delivers" ? defaults.delivery_address : null),
  }));
  const [varietyMode, setVarietyMode] = useState<VarietyMode>(initial.variety_any ? "any" : initial.variety_other_text ? "other" : "list");
  const [dateWindow, setDateWindow] = useState(Boolean(initial.delivery_date_to));
  const [crops, setCrops] = useState<{ id: string; name: string }[]>([]);
  const [varieties, setVarieties] = useState<{ id: string; name: string }[]>([]);
  const [grades, setGrades] = useState<{ code: string; label: string; requires_text: boolean }[]>([]);
  const [loc, setLoc] = useState("");
  const [areaHints, setAreaHints] = useState<AreaOption[]>([]);
  const [priceHint, setPriceHint] = useState<PriceInsight | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [step, setStep] = useState<"form" | "review">("form");
  const [busy, setBusy] = useState<"draft" | "submit" | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const today = todayIn(defaults.timezone);
  const status = source?.status;
  const isDraft = mode === "new" || (mode === "edit" && status === "draft");
  const backToReview = mode === "edit" && (status === "active" || status === "paused");

  useEffect(() => {
    referenceApi.crops().then((r) => setCrops(r.items)).catch(() => undefined);
  }, []);
  useEffect(() => {
    if (!f.crop_id) return;
    referenceApi.varieties(f.crop_id).then((r) => setVarieties(r.items)).catch(() => setVarieties([]));
    referenceApi.grades(f.crop_id).then((r) => setGrades(r.items)).catch(() => undefined);
  }, [f.crop_id]);

  // place suggestions (counties / sub-counties, districts / towns, states) while the buyer types
  useEffect(() => {
    const q = loc.trim();
    if (!defaults.country || q.length < 2) return;
    const t = setTimeout(() => {
      referenceApi
        .areas(defaults.country!, q)
        .then((r) => setAreaHints(r.items))
        .catch(() => setAreaHints([]));
    }, 200);
    return () => clearTimeout(t);
  }, [loc, defaults.country]);

  // recent prices for the crop (published figures only; never one buyer's offer)
  const firstLocation = f.locations[0];
  useEffect(() => {
    if (!f.crop_id) return;
    const t = setTimeout(() => {
      priceApi
        .insight({ crop_id: f.crop_id!, location: firstLocation, grade: f.grade_code ?? undefined })
        .then(setPriceHint)
        .catch(() => setPriceHint(null));
    }, 300);
    return () => clearTimeout(t);
  }, [f.crop_id, f.grade_code, firstLocation]);

  const set = <K extends keyof RequestFields>(k: K, v: RequestFields[K]) => {
    setF((p) => ({ ...p, [k]: v }));
    setErrors((e) => {
      if (!e[k as string]) return e;
      const n = { ...e };
      delete n[k as string];
      return n;
    });
  };
  const grade = grades.find((g) => g.code === f.grade_code);
  const perDelivery = f.frequency === "weekly" ? " per week" : f.frequency === "monthly" ? " per month" : "";
  const pack = isPack(f.qty_unit) ? f.qty_unit : isPack(f.price_unit) ? f.price_unit : null;
  const symbol = defaults.currency_symbol ?? "";

  function addLocation() {
    const v = loc.trim().replace(/\s+/g, " ");
    if (!v) return;
    if (!f.locations.some((l) => l.toLowerCase() === v.toLowerCase())) set("locations", [...f.locations, v]);
    setLoc("");
  }

  /** What is sent: only the branch that applies (the server clears the rest too). */
  function payload(): RequestFields {
    const one = f.frequency === "one_time";
    return {
      ...f,
      variety_id: varietyMode === "list" ? f.variety_id : null,
      variety_any: varietyMode === "any",
      variety_other_text: varietyMode === "other" ? f.variety_other_text : null,
      grade_other_text: grade?.requires_text ? f.grade_other_text : null,
      kg_per_pack: pack ? f.kg_per_pack : null,
      delivery_date_to: one && dateWindow ? f.delivery_date_to : null,
      delivery_date_from: one ? f.delivery_date_from : null,
      start_date: one ? null : f.start_date,
      end_date: one ? null : f.end_date,
      preferred_delivery_day: one ? null : f.preferred_delivery_day,
      delivery_address: f.fulfilment_mode === "farmer_delivers" ? f.delivery_address : null,
      collection_notes: f.fulfilment_mode === "buyer_collects" ? f.collection_notes : null,
      payment_terms_other: f.payment_terms === "other" ? f.payment_terms_other : null,
    };
  }

  function review() {
    const e = checkFields(payload(), today, Boolean(grade?.requires_text));
    if (varietyMode === "list" && !f.variety_id) e.variety_id = "Please choose the variety, or Any variety.";
    if (varietyMode === "other" && !f.variety_other_text?.trim()) e.variety_id = "Please type the variety.";
    setErrors(e);
    setProblem(Object.keys(e).length ? "Please check the highlighted answers." : null);
    if (!Object.keys(e).length) {
      setStep("review");
      scrollTo({ top: 0 });
    }
  }

  async function send(submit: boolean) {
    setBusy(submit ? "submit" : "draft");
    setProblem(null);
    const body = payload();
    try {
      let r: BuyingRequestDetail;
      if (mode === "renew" && source) r = await buyingApi.renew(source.id, body);
      else if (mode === "edit" && source) r = await buyingApi.update(source.id, body, source.version, submit && (status === "draft" || status === "needs_info"));
      else r = await buyingApi.create(body, submit);
      toast.show("ok", submit ? "Sent to Ezina for review. We'll email you when it's done." : "Draft saved.");
      onDone(r);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409 && e.code === "conflict") setProblem(CONFLICT);
      else if (e instanceof ApiError && e.field) {
        setErrors({ [e.field]: e.message });
        setProblem(e.message);
        setStep("form");
      } else setProblem(e instanceof Error ? e.message : "Something went wrong.");
    } finally {
      setBusy(null);
    }
  }

  if (step === "review") {
    return (
      <div className="space-y-5">
        <h2 className="font-display text-xl font-bold text-navy">Check your buying request</h2>
        {backToReview && <Alert tone="warn">Saving sends this request back to Ezina for review. It isn&apos;t used for matching until it&apos;s approved again.</Alert>}
        <FieldsSummary f={payload()} crops={crops} varieties={varieties} gradeLabel={grade?.label} symbol={symbol} currency={defaults.currency} />
        {problem && <Alert tone="bad">{problem}</Alert>}
        <div className="flex flex-wrap gap-2">
          <Button onClick={() => send(true)} loading={busy === "submit"}>
            {mode === "edit" && !isDraft && status !== "needs_info" ? "Save changes" : "Submit for review"}
          </Button>
          <Button variant="secondary" onClick={() => setStep("form")} disabled={busy !== null}>
            Back to edit
          </Button>
        </div>
      </div>
    );
  }

  return (
    <form
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        review();
      }}
      className="space-y-6"
    >
      {mode === "renew" && <Alert tone="info">A copy of your request. Choose the new dates and check the rest; it goes to Ezina for review.</Alert>}
      {backToReview && <Alert tone="warn">Editing an {status} request sends it back to Ezina for review. It isn&apos;t used for matching until it&apos;s approved again.</Alert>}

      <Section title="Crop">
        <Select label="Crop" value={f.crop_id ?? ""} error={errors.crop_id} onChange={(v) => {
          set("crop_id", v || null);
          set("variety_id", null);
        }}>
          <option value="">Choose a crop</option>
          {crops.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </Select>
        <Select
          label="Variety"
          value={varietyMode === "any" ? "__any" : varietyMode === "other" ? "__other" : (f.variety_id ?? "")}
          error={errors.variety_id}
          disabled={!f.crop_id}
          onChange={(v) => {
            if (v === "__any") setVarietyMode("any");
            else if (v === "__other") setVarietyMode("other");
            else {
              setVarietyMode("list");
              set("variety_id", v || null);
            }
            setErrors((e) => ({ ...e, variety_id: "" }));
          }}
        >
          <option value="">Choose a variety</option>
          {varieties.map((v) => (
            <option key={v.id} value={v.id}>
              {v.name}
            </option>
          ))}
          <option value="__any">Any variety</option>
          <option value="__other">Other (specify)</option>
        </Select>
        {varietyMode === "other" && <Field label="Which variety?" value={f.variety_other_text ?? ""} maxLength={200} onChange={(e) => set("variety_other_text", e.target.value)} />}
      </Section>

      <Section title="Grade and quality">
        <Select label="Grade / quality standard" value={f.grade_code ?? ""} error={errors.grade_code} onChange={(v) => set("grade_code", v || null)}>
          <option value="">Choose a grade</option>
          {grades.map((g) => (
            <option key={g.code} value={g.code}>
              {g.requires_text ? `${g.label} (specify)` : g.label}
            </option>
          ))}
        </Select>
        {grade?.requires_text && <Field label="Describe the grade" value={f.grade_other_text ?? ""} maxLength={200} error={errors.grade_other_text} onChange={(e) => set("grade_other_text", e.target.value)} />}
        <TextArea label="Quality specifications" optional rows={2} maxLength={2000} placeholder="e.g. moisture ≤ 14%, no rot, 60–80 mm" value={f.quality_spec_text ?? ""} onChange={(e) => set("quality_spec_text", e.target.value)} />
      </Section>

      <Section title="How often">
        <Radios<Frequency>
          label="Purchase frequency"
          value={f.frequency}
          error={errors.frequency}
          options={[
            ["one_time", "One-time"],
            ["weekly", "Weekly"],
            ["monthly", "Monthly"],
          ]}
          onChange={(v) => set("frequency", v)}
        />
        {f.frequency === "one_time" && (
          <>
            <Radios<"single" | "window">
              label="Delivery"
              value={dateWindow ? "window" : "single"}
              options={[
                ["single", "A single date"],
                ["window", "A date window"],
              ]}
              onChange={(v) => setDateWindow(v === "window")}
            />
            <div className="grid gap-3 sm:grid-cols-2">
              <Field type="date" label={dateWindow ? "From" : "Required delivery date"} min={today} value={f.delivery_date_from ?? ""} error={errors.delivery_date_from} onChange={(e) => set("delivery_date_from", e.target.value || null)} />
              {dateWindow && <Field type="date" label="To" min={f.delivery_date_from ?? today} value={f.delivery_date_to ?? ""} error={errors.delivery_date_to} onChange={(e) => set("delivery_date_to", e.target.value || null)} />}
            </div>
          </>
        )}
        {(f.frequency === "weekly" || f.frequency === "monthly") && (
          <div className="grid gap-3 sm:grid-cols-3">
            <Field type="date" label="Start date" min={today} value={f.start_date ?? ""} error={errors.start_date} onChange={(e) => set("start_date", e.target.value || null)} />
            <Field type="date" label="End date" min={f.start_date ?? today} value={f.end_date ?? ""} error={errors.end_date} onChange={(e) => set("end_date", e.target.value || null)} />
            <Select label="Preferred delivery day (optional)" value={f.preferred_delivery_day ? String(f.preferred_delivery_day) : ""} onChange={(v) => set("preferred_delivery_day", v ? Number(v) : null)}>
              <option value="">No preference</option>
              {f.frequency === "weekly"
                ? WEEKDAYS.map((d, i) => (
                    <option key={d} value={i + 1}>
                      {d}
                    </option>
                  ))
                : Array.from({ length: 31 }, (_, i) => (
                    <option key={i} value={i + 1}>
                      Day {i + 1}
                    </option>
                  ))}
            </Select>
          </div>
        )}
      </Section>

      <Section title={`Quantity${perDelivery}`}>
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label={`Minimum${perDelivery}`} inputMode="decimal" value={f.qty_min ?? ""} error={errors.qty_min} onChange={(e) => set("qty_min", e.target.value || null)} />
          <Field label={`Maximum${perDelivery}`} inputMode="decimal" value={f.qty_max ?? ""} error={errors.qty_max} onChange={(e) => set("qty_max", e.target.value || null)} />
          <Select label="Unit" value={f.qty_unit ?? ""} error={errors.qty_unit} onChange={(v) => set("qty_unit", (v || null) as Unit | null)}>
            {UNITS.map((u) => (
              <option key={u} value={u}>
                {UNIT_LABEL[u]}
              </option>
            ))}
          </Select>
        </div>
      </Section>

      <Section title="Price offer">
        <p className="text-sm text-muted">
          Currency: <strong className="text-ink">{defaults.currency ?? "—"}</strong> (from your country)
        </p>
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label={`Minimum (${symbol || defaults.currency || ""})`} inputMode="decimal" value={f.price_min ?? ""} error={errors.price_min} onChange={(e) => set("price_min", e.target.value || null)} />
          <Field label={`Maximum (${symbol || defaults.currency || ""})`} inputMode="decimal" value={f.price_max ?? ""} error={errors.price_max} onChange={(e) => set("price_max", e.target.value || null)} />
          <Select label="Per" value={f.price_unit ?? ""} error={errors.price_unit} onChange={(v) => set("price_unit", (v || null) as Unit | null)}>
            {UNITS.map((u) => (
              <option key={u} value={u}>
                {PER_UNIT_LABEL[u]}
              </option>
            ))}
          </Select>
        </div>
        {f.crop_id && priceHint && (
          <p className="text-sm text-muted" aria-live="polite">
            {priceHint.available ? priceHint.text : `Recent prices: ${priceHint.text.toLowerCase()} yet for this crop.`}
          </p>
        )}
        {pack && <Field label={`kg per ${pack}`} inputMode="decimal" value={f.kg_per_pack ?? ""} error={errors.kg_per_pack} hint={`The weight of one ${pack}, used to compare offers per kg.`} onChange={(e) => set("kg_per_pack", e.target.value || null)} />}
      </Section>

      <Section title="Sourcing locations">
        <div className="flex gap-2">
          <div className="flex-1">
            <Field
              label="District or town"
              value={loc}
              maxLength={120}
              error={errors.locations}
              hint="Add each place you want to buy from: a county, sub-county, district or town."
              list="area-suggestions"
              autoComplete="off"
              onChange={(e) => setLoc(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  addLocation();
                }
              }}
            />
          </div>
          <datalist id="area-suggestions">
            {(loc.trim().length >= 2 ? areaHints : []).map((a) => (
              <option key={a.id} value={a.label} />
            ))}
          </datalist>
          <div className="pt-6">
            <Button type="button" variant="secondary" onClick={addLocation}>
              Add
            </Button>
          </div>
        </div>
        {f.locations.length > 0 && (
          <ul className="flex flex-wrap gap-2" aria-label="Sourcing locations">
            {f.locations.map((l) => (
              <li key={l} className="inline-flex items-center gap-1 rounded-full border border-line bg-cream px-3 py-1 text-sm">
                {l}
                <button type="button" aria-label={`Remove ${l}`} className="text-muted hover:text-bad" onClick={() => set("locations", f.locations.filter((x) => x !== l))}>
                  ×
                </button>
              </li>
            ))}
          </ul>
        )}
      </Section>

      <Section title="Collection or delivery">
        <Radios<"buyer_collects" | "farmer_delivers">
          label="Who moves the produce?"
          value={f.fulfilment_mode}
          error={errors.fulfilment_mode}
          options={[
            ["buyer_collects", "I collect"],
            ["farmer_delivers", "Farmer delivers"],
          ]}
          onChange={(v) => {
            set("fulfilment_mode", v);
            if (v === "farmer_delivers" && !f.delivery_address) set("delivery_address", defaults.delivery_address);
          }}
        />
        {f.fulfilment_mode === "buyer_collects" && <TextArea label="Collection notes" optional rows={2} maxLength={2000} value={f.collection_notes ?? ""} onChange={(e) => set("collection_notes", e.target.value)} />}
        {f.fulfilment_mode === "farmer_delivers" && <TextArea label="Delivery address" rows={2} maxLength={2000} value={f.delivery_address ?? ""} error={errors.delivery_address} onChange={(e) => set("delivery_address", e.target.value)} />}
      </Section>

      <Section title="Packaging and payment">
        <Field label="Packaging" optional maxLength={200} placeholder="e.g. 10 kg crates" value={f.packaging_text ?? ""} onChange={(e) => set("packaging_text", e.target.value || null)} />
        <Select label="Payment terms" value={f.payment_terms ?? ""} error={errors.payment_terms} onChange={(v) => set("payment_terms", (v || null) as PaymentTerms | null)}>
          <option value="">Choose payment terms</option>
          {(Object.keys(PAYMENT_TERMS_LABEL) as PaymentTerms[]).map((k) => (
            <option key={k} value={k}>
              {PAYMENT_TERMS_LABEL[k]}
            </option>
          ))}
        </Select>
        {f.payment_terms === "other" && <Field label="Describe the payment terms" maxLength={200} value={f.payment_terms_other ?? ""} error={errors.payment_terms_other} onChange={(e) => set("payment_terms_other", e.target.value)} />}
        <fieldset>
          <legend className="text-sm font-medium text-ink">Payment methods</legend>
          <div className="mt-2 flex flex-wrap gap-4">
            {(Object.keys(PAYMENT_METHOD_LABEL) as PaymentMethod[]).map((m) => (
              <label key={m} className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  className="accent-[var(--color-orange-strong)]"
                  checked={f.payment_methods.includes(m)}
                  onChange={(e) => set("payment_methods", e.target.checked ? [...f.payment_methods, m] : f.payment_methods.filter((x) => x !== m))}
                />
                {PAYMENT_METHOD_LABEL[m]}
              </label>
            ))}
          </div>
          {errors.payment_methods && <p className="mt-1 text-xs text-bad">{errors.payment_methods}</p>}
        </fieldset>
      </Section>

      {problem && <Alert tone="bad">{problem}</Alert>}
      <div className="flex flex-wrap gap-2">
        <Button type="submit">Review</Button>
        {isDraft && (
          <Button
            type="button"
            variant="secondary"
            loading={busy === "draft"}
            onClick={() => {
              if (!f.crop_id) {
                setErrors({ crop_id: "Please choose the crop." });
                return;
              }
              void send(false);
            }}
          >
            Save draft
          </Button>
        )}
      </div>
    </form>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <fieldset className="space-y-3 rounded-[var(--radius-card)] border border-line bg-paper p-5">
      <legend className="px-1 font-display text-base font-bold text-navy">{title}</legend>
      {children}
    </fieldset>
  );
}

function Select({ label, value, onChange, error, disabled, children }: { label: string; value: string; onChange: (v: string) => void; error?: string; disabled?: boolean; children: ReactNode }) {
  const id = useId();
  return (
    <div className="space-y-1">
      <label htmlFor={id} className="block text-sm font-medium text-ink">
        {label}
      </label>
      <select id={id} value={value} disabled={disabled} aria-invalid={!!error} onChange={(e) => onChange(e.target.value)} className={`${control} ${error ? "border-bad" : "border-line"}`}>
        {children}
      </select>
      {error && <p className="text-xs text-bad">{error}</p>}
    </div>
  );
}

function Radios<T extends string>({ label, value, options, onChange, error }: { label: string; value: T | null; options: [T, string][]; onChange: (v: T) => void; error?: string }) {
  const name = useId();
  return (
    <fieldset>
      <legend className="text-sm font-medium text-ink">{label}</legend>
      <div className="mt-2 flex flex-wrap gap-4">
        {options.map(([v, l]) => (
          <label key={v} className="flex items-center gap-2 text-sm">
            <input type="radio" name={name} value={v} checked={value === v} onChange={() => onChange(v)} className="accent-[var(--color-orange-strong)]" />
            {l}
          </label>
        ))}
      </div>
      {error && <p className="mt-1 text-xs text-bad">{error}</p>}
    </fieldset>
  );
}

/** The summary shown before submitting (built from the answers, in the buyer's units). */
export function FieldsSummary({ f, crops, varieties, gradeLabel, symbol, currency }: { f: RequestFields; crops: { id: string; name: string }[]; varieties: { id: string; name: string }[]; gradeLabel?: string; symbol: string; currency: string | null }) {
  const unit = (u: Unit | null) => (u ? UNIT_LABEL[u] : "");
  const per = f.frequency === "weekly" ? " per week" : f.frequency === "monthly" ? " per month" : "";
  const variety = f.variety_any ? "Any variety" : f.variety_other_text || varieties.find((v) => v.id === f.variety_id)?.name;
  const money = (v: string | null) => (v ? `${symbol}${symbol.length > 1 ? " " : ""}${Number(v).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` : "—");
  const dates =
    f.frequency === "one_time"
      ? f.delivery_date_to
        ? `${f.delivery_date_from} – ${f.delivery_date_to}`
        : f.delivery_date_from
      : `${f.frequency === "weekly" ? "Weekly" : "Monthly"}, ${f.start_date} – ${f.end_date}${
          f.preferred_delivery_day ? ` (preferably ${f.frequency === "weekly" ? WEEKDAYS[f.preferred_delivery_day - 1] : `day ${f.preferred_delivery_day}`})` : ""
        }`;
  const rows: [string, ReactNode][] = [
    ["Crop", crops.find((c) => c.id === f.crop_id)?.name ?? f.crop_id],
    ["Variety", variety],
    ["Grade", f.grade_other_text ? `${gradeLabel}: ${f.grade_other_text}` : gradeLabel],
    ["Quality specifications", f.quality_spec_text],
    ["Quantity", `${f.qty_min}–${f.qty_max} ${unit(f.qty_unit)}${per}${isPack(f.qty_unit) && f.kg_per_pack ? ` (${f.kg_per_pack} kg each)` : ""}`],
    ["Price", `${money(f.price_min)}–${money(f.price_max)} ${f.price_unit ? PER_UNIT_LABEL[f.price_unit] : ""} (${currency ?? ""})`],
    ["Delivery", dates],
    ["Sourcing locations", f.locations.join(", ")],
    ["Collection or delivery", f.fulfilment_mode === "farmer_delivers" ? `Farmer delivers to: ${f.delivery_address}` : `I collect${f.collection_notes ? ` (${f.collection_notes})` : ""}`],
    ["Packaging", f.packaging_text],
    ["Payment terms", f.payment_terms === "other" ? f.payment_terms_other : f.payment_terms ? PAYMENT_TERMS_LABEL[f.payment_terms] : null],
    ["Payment methods", f.payment_methods.map((m) => PAYMENT_METHOD_LABEL[m]).join(", ")],
  ];
  return <Facts rows={rows} />;
}

export function Facts({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="grid gap-x-6 gap-y-3 rounded-[var(--radius-card)] border border-line bg-paper p-5 text-sm sm:grid-cols-2">
      {rows.map(([k, v]) => (
        <div key={k}>
          <dt className="text-xs text-muted uppercase">{k}</dt>
          <dd className="mt-0.5 break-words whitespace-pre-line text-ink">{v === null || v === undefined || v === "" ? "—" : v}</dd>
        </div>
      ))}
    </dl>
  );
}
