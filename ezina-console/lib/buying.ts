// Typed client for buying requests: the buyer's API (/api/buyer/buying-requests), the Ops API
// (/api/admin/buying-requests) and reference data (/api/reference/*). All on ezina-core.
import { api } from "@/lib/api";
import type { ReviewAction, ReviewEntry } from "@/lib/ops";

export type RequestStatus = "draft" | "pending_review" | "needs_info" | "active" | "paused" | "rejected" | "cancelled" | "expired";
export type Unit = "kg" | "tonne" | "bag" | "crate";
export type Frequency = "one_time" | "weekly" | "monthly";
export type Fulfilment = "buyer_collects" | "farmer_delivers";
export type PaymentTerms = "on_delivery" | "within_3_days" | "within_7_days" | "within_14_days" | "within_30_days" | "other";
export type PaymentMethod = "bank_transfer" | "mobile_money" | "cash";
export type BuyerAction = "edit" | "submit" | "pause" | "resume" | "cancel" | "renew";

/** What the form sends (numbers as strings: they are decimals on the server). */
export interface RequestFields {
  crop_id: string | null;
  variety_id: string | null;
  variety_any: boolean;
  variety_other_text: string | null;
  grade_code: string | null;
  grade_other_text: string | null;
  quality_spec_text: string | null;
  qty_min: string | null;
  qty_max: string | null;
  qty_unit: Unit | null;
  kg_per_pack: string | null;
  price_min: string | null;
  price_max: string | null;
  price_unit: Unit | null;
  frequency: Frequency | null;
  delivery_date_from: string | null;
  delivery_date_to: string | null;
  start_date: string | null;
  end_date: string | null;
  preferred_delivery_day: number | null;
  locations: string[];
  fulfilment_mode: Fulfilment | null;
  delivery_address: string | null;
  collection_notes: string | null;
  packaging_text: string | null;
  payment_terms: PaymentTerms | null;
  payment_terms_other: string | null;
  payment_methods: PaymentMethod[];
}

export interface BuyingRequest {
  id: string;
  status: RequestStatus;
  version: number;
  country: string;
  /** The country's time zone: expiry and request dates are shown in it. */
  timezone?: string | null;
  crop_id: string;
  crop_name: string;
  variety_id: string | null;
  variety_any: boolean;
  variety_other_text: string | null;
  variety_label: string | null;
  grade_code: string | null;
  grade_other_text: string | null;
  grade_label: string | null;
  quality_spec_text: string | null;
  qty_min: number | null;
  qty_max: number | null;
  qty_unit: Unit | null;
  kg_per_pack: number | null;
  min_qty_kg: number | null;
  max_qty_kg: number | null;
  quantity_text: string | null;
  currency: string;
  currency_symbol: string;
  price_min: number | null;
  price_max: number | null;
  price_unit: Unit | null;
  price_min_per_kg: number | null;
  price_max_per_kg: number | null;
  price_text: string | null;
  price_per_kg_text: string | null;
  frequency: Frequency | null;
  frequency_label: string | null;
  delivery_date_from: string | null;
  delivery_date_to: string | null;
  start_date: string | null;
  end_date: string | null;
  preferred_delivery_day: number | null;
  dates_text: string | null;
  locations: string[];
  fulfilment_mode: Fulfilment | null;
  fulfilment_label: string | null;
  delivery_address: string | null;
  collection_notes: string | null;
  packaging_text: string | null;
  payment_terms: PaymentTerms | null;
  payment_terms_other: string | null;
  payment_terms_label: string | null;
  payment_methods: PaymentMethod[];
  payment_methods_label: string | null;
  expires_at: string | null;
  days_left: number | null;
  expiring_soon: boolean;
  renewed_from_id: string | null;
  cancel_reason: string | null;
  review_note: string | null;
  reviewed_at: string | null;
  submitted_at: string | null;
  created_at: string | null;
  updated_at: string | null;
  actions: BuyerAction[];
  /** In the buyer's list only: matched farmers shown to the buyer, and how many still wait for the buyer's answer. */
  matches?: { count: number; awaiting_you: number };
}

export interface HistoryEntry {
  version: number;
  change_type: string;
  from_status: string | null;
  to_status: string;
  actor: "buyer" | "ops" | "system";
  by: string | null;
  note: string | null;
  at: string | null;
}

export interface BuyingRequestDetail extends BuyingRequest {
  history: HistoryEntry[];
  renewals: string[];
}

export interface FormDefaults {
  can_create: boolean;
  reason: string | null;
  country: string | null;
  currency: string | null;
  currency_symbol: string | null;
  timezone: string | null;
  delivery_address: string | null;
}

export type Counts = Record<RequestStatus, number> & { all: number };

export interface BuyerSummary {
  id: string | null;
  name: string | null;
  email: string | null;
  active: boolean;
  status: string | null;
  verified: boolean;
  company_name: string | null;
  buyer_type: string | null;
  country: string | null;
  phone: string | null;
  business_address: string | null;
  legal_name: string | null;
  registration_number: string | null;
}

export interface OpsRequestRow extends BuyingRequest {
  buyer: BuyerSummary;
  can_approve: boolean;
  approve_blocked_reason: string | null;
}

export interface Change {
  field: string;
  label: string;
  before: string | number | boolean | null;
  after: string | number | boolean | null;
}

export interface OpsRequestDetail extends OpsRequestRow {
  history: HistoryEntry[];
  review_history: ReviewEntry[];
  changes_since_approval: { last_approved_version: number | null; approved_at: string | null; changes: Change[] };
  renewed_from: { id: string; status: RequestStatus; expires_at: string | null } | null;
  can_review: boolean;
}

export interface Page<T> {
  total: number;
  items: T[];
  limit: number;
  offset: number;
}

export function qs(params: Record<string, string | number | undefined | null>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
}

const B = "/buyer/buying-requests";
const A = "/admin/buying-requests";

export const buyingApi = {
  defaults: () => api<FormDefaults>(`${B}/form-defaults`),
  list: (status?: RequestStatus) => api<Page<BuyingRequest> & { counts: Counts }>(`${B}${qs({ status })}`),
  get: (id: string) => api<BuyingRequestDetail>(`${B}/${id}`),
  create: (f: RequestFields, submit: boolean) => api<BuyingRequestDetail>(B, { json: { ...f, submit } }),
  update: (id: string, f: RequestFields, expected_version: number, submit = false) =>
    api<BuyingRequestDetail>(`${B}/${id}`, { method: "PUT", json: { ...f, expected_version, submit } }),
  submit: (id: string, expected_version: number) => api<BuyingRequestDetail>(`${B}/${id}/submit`, { json: { expected_version } }),
  pause: (id: string, expected_version: number) => api<BuyingRequestDetail>(`${B}/${id}/pause`, { json: { expected_version } }),
  resume: (id: string, expected_version: number) => api<BuyingRequestDetail>(`${B}/${id}/resume`, { json: { expected_version } }),
  cancel: (id: string, expected_version: number, reason: string | null) =>
    api<BuyingRequestDetail>(`${B}/${id}/cancel`, { json: { expected_version, reason } }),
  renew: (id: string, f: RequestFields) => api<BuyingRequestDetail>(`${B}/${id}/renew`, { json: f }),
};

export const opsBuyingApi = {
  counts: () => api<Counts>(`${A}/counts`),
  list: (params: Record<string, string | number | undefined>) => api<Page<OpsRequestRow>>(`${A}${qs(params)}`),
  get: (id: string) => api<OpsRequestDetail>(`${A}/${id}`),
  review: (id: string, body: { action: ReviewAction; note: string | null; expected_version: number }) =>
    api<{ status: string; version: number; review_action_id: string; updated_at: string | null }>(`${A}/${id}/review`, { json: body }),
};

export const referenceApi = {
  crops: () => api<{ items: { id: string; name: string }[] }>("/reference/crops"),
  varieties: (cropId: string) => api<{ items: { id: string; name: string }[] }>(`/reference/crops/${encodeURIComponent(cropId)}/varieties`),
  grades: (cropId?: string) =>
    api<{ items: { code: string; label: string; requires_text: boolean }[] }>(`/reference/grades${qs({ crop_id: cropId })}`),
  areas: (country: string, q?: string, level?: number) =>
    api<{ items: AreaOption[] }>(`/reference/areas${qs({ country, q, level, limit: 30 })}`),
};

export interface AreaOption {
  id: string;
  name: string;
  level: number;
  kind: string;
  label: string;
}

export const STATUS_LABEL: Record<RequestStatus, string> = {
  draft: "Draft",
  pending_review: "Pending review",
  needs_info: "Needs changes",
  active: "Active",
  paused: "Paused",
  rejected: "Rejected",
  cancelled: "Cancelled",
  expired: "Expired",
};
export const UNIT_LABEL: Record<Unit, string> = { kg: "kg", tonne: "tonnes", bag: "bags", crate: "crates" };
export const PER_UNIT_LABEL: Record<Unit, string> = { kg: "per kg", tonne: "per tonne", bag: "per bag", crate: "per crate" };
export const PAYMENT_TERMS_LABEL: Record<PaymentTerms, string> = {
  on_delivery: "On collection / delivery",
  within_3_days: "Within 3 days of delivery",
  within_7_days: "Within 7 days",
  within_14_days: "Within 14 days",
  within_30_days: "Within 30 days",
  other: "Other (specify)",
};
export const PAYMENT_METHOD_LABEL: Record<PaymentMethod, string> = { bank_transfer: "Bank transfer", mobile_money: "Mobile money", cash: "Cash" };
export const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

export const EMPTY_FIELDS: RequestFields = {
  crop_id: null,
  variety_id: null,
  variety_any: false,
  variety_other_text: null,
  grade_code: null,
  grade_other_text: null,
  quality_spec_text: null,
  qty_min: null,
  qty_max: null,
  qty_unit: "kg",
  kg_per_pack: null,
  price_min: null,
  price_max: null,
  price_unit: "kg",
  frequency: "one_time",
  delivery_date_from: null,
  delivery_date_to: null,
  start_date: null,
  end_date: null,
  preferred_delivery_day: null,
  locations: [],
  fulfilment_mode: null,
  delivery_address: null,
  collection_notes: null,
  packaging_text: null,
  payment_terms: null,
  payment_terms_other: null,
  payment_methods: [],
};

/** The editable fields of a saved request (for edit and renew forms). */
export function fieldsOf(r: BuyingRequest, withDates = true): RequestFields {
  const s = (v: number | null) => (v === null || v === undefined ? null : String(v));
  return {
    crop_id: r.crop_id,
    variety_id: r.variety_id,
    variety_any: r.variety_any,
    variety_other_text: r.variety_other_text,
    grade_code: r.grade_code,
    grade_other_text: r.grade_other_text,
    quality_spec_text: r.quality_spec_text,
    qty_min: s(r.qty_min),
    qty_max: s(r.qty_max),
    qty_unit: r.qty_unit,
    kg_per_pack: s(r.kg_per_pack),
    price_min: s(r.price_min),
    price_max: s(r.price_max),
    price_unit: r.price_unit,
    frequency: r.frequency,
    delivery_date_from: withDates ? r.delivery_date_from : null,
    delivery_date_to: withDates ? r.delivery_date_to : null,
    start_date: withDates ? r.start_date : null,
    end_date: withDates ? r.end_date : null,
    preferred_delivery_day: r.preferred_delivery_day,
    locations: [...r.locations],
    fulfilment_mode: r.fulfilment_mode,
    delivery_address: r.delivery_address,
    collection_notes: r.collection_notes,
    packaging_text: r.packaging_text,
    payment_terms: r.payment_terms,
    payment_terms_other: r.payment_terms_other,
    payment_methods: [...r.payment_methods],
  };
}

export const isPack = (u: Unit | null) => u === "bag" || u === "crate";

/** The checks the server makes on submit, run first in the browser so the buyer sees them next to the fields. */
export function checkFields(f: RequestFields, today: string, gradeNeedsText: boolean): Record<string, string> {
  const e: Record<string, string> = {};
  const n = (v: string | null) => (v === null || v.trim() === "" ? null : Number(v));
  if (!f.crop_id) e.crop_id = "Please choose the crop.";
  if (!f.variety_id && !f.variety_any && !f.variety_other_text?.trim()) e.variety_id = "Please choose the variety, or Any variety.";
  if (!f.grade_code) e.grade_code = "Please choose the grade.";
  else if (gradeNeedsText && !f.grade_other_text?.trim()) e.grade_other_text = "Please describe the grade.";
  const [qmin, qmax, pmin, pmax, pack] = [n(f.qty_min), n(f.qty_max), n(f.price_min), n(f.price_max), n(f.kg_per_pack)];
  if (qmin === null) e.qty_min = "Please enter the minimum quantity.";
  else if (!(qmin > 0)) e.qty_min = "The minimum quantity must be more than 0.";
  if (qmax === null) e.qty_max = "Please enter the maximum quantity.";
  else if (qmin !== null && qmax < qmin) e.qty_max = "The maximum quantity can't be less than the minimum.";
  if (pmin === null) e.price_min = "Please enter the minimum price.";
  else if (!(pmin > 0)) e.price_min = "The minimum price must be more than 0.";
  if (pmax === null) e.price_max = "Please enter the maximum price.";
  else if (pmin !== null && pmax < pmin) e.price_max = "The maximum price can't be less than the minimum.";
  if ((isPack(f.qty_unit) || isPack(f.price_unit)) && !(pack !== null && pack > 0)) e.kg_per_pack = "Please enter the kg per bag / crate.";
  if (!f.frequency) e.frequency = "Please choose how often you buy.";
  if (f.frequency === "one_time") {
    if (!f.delivery_date_from) e.delivery_date_from = "Please choose the delivery date.";
    else if (f.delivery_date_from < today) e.delivery_date_from = "The delivery date can't be in the past.";
    if (f.delivery_date_to && f.delivery_date_from && f.delivery_date_to < f.delivery_date_from) e.delivery_date_to = "The window can't end before it starts.";
  } else if (f.frequency) {
    if (!f.start_date) e.start_date = "Please choose the start date.";
    else if (f.start_date < today) e.start_date = "The start date can't be in the past.";
    if (!f.end_date) e.end_date = "Please choose the end date.";
    else if (f.start_date && f.end_date <= f.start_date) e.end_date = "The end date must be after the start date.";
  }
  if (f.locations.length === 0) e.locations = "Please add at least one sourcing location.";
  if (!f.fulfilment_mode) e.fulfilment_mode = "Please choose collection or delivery.";
  else if (f.fulfilment_mode === "farmer_delivers" && !f.delivery_address?.trim()) e.delivery_address = "Please enter the delivery address.";
  if (!f.payment_terms) e.payment_terms = "Please choose the payment terms.";
  else if (f.payment_terms === "other" && !f.payment_terms_other?.trim()) e.payment_terms_other = "Please describe the payment terms.";
  if (f.payment_methods.length === 0) e.payment_methods = "Please choose at least one payment method.";
  return e;
}

/** Today's date (YYYY-MM-DD) in a time zone (the buyer's country). */
export function todayIn(tz: string | null): string {
  const d = new Date();
  try {
    return new Intl.DateTimeFormat("en-CA", { timeZone: tz ?? undefined, year: "numeric", month: "2-digit", day: "2-digit" }).format(d);
  } catch {
    return d.toISOString().slice(0, 10);
  }
}
