// Buyer–farmer matches (ezina-core /api/admin/matches, /api/buyer/matches) and the matching settings / jobs.
import { api } from "@/lib/api";
import { qs, type BuyerSummary, type BuyingRequest, type Page } from "@/lib/buying";
import type { CropRow, FarmerRow, MediaFile } from "@/lib/ops";
import type { PriceInsight } from "@/lib/prices";

export type MatchStatus =
  | "suggested"
  | "ops_approved"
  | "ops_rejected"
  | "notified"
  | "farmer_interested"
  | "buyer_interested"
  | "both_interested"
  | "connected"
  | "declined"
  | "invalidated"
  | "expired";

export type MatchTab = "suggested" | "ops_approved" | "notified" | "both_interested" | "connected" | "closed";

export interface Flag {
  code: string;
  label: string;
}

export interface MatchRow {
  id: string;
  version: number;
  status: MatchStatus;
  status_reason: string | null;
  score: number;
  flags: Flag[];
  reasons: string[];
  crop_id: string;
  crop_name: string;
  country: string;
  district: string | null;
  farm_area_id: string | null;
  crop_registration_id: string;
  buying_request_id: string;
  farmer: { id: string; name: string | null; status: string } | null;
  buyer: { id: string; company_name: string | null; name: string | null; status: string | null };
  harvest_month: string | null;
  quantity_available: string | null;
  request_quantity: string | null;
  request_price: string | null;
  request_dates: string | null;
  farmer_response: string | null;
  buyer_response: string | null;
  declined_by: string | null;
  ops_note: string | null;
  created_at: string | null;
  updated_at: string | null;
  notified_farmer_at: string | null;
  connected_at: string | null;
}

export interface BreakdownPart {
  weight: number;
  fraction: number;
  points: number;
  reason: string;
}

export interface MatchEvent {
  event: string;
  from_status: string | null;
  to_status: string | null;
  actor: string;
  by: string;
  note: string | null;
  at: string | null;
}

export interface MatchDetail extends MatchRow {
  score_breakdown: Record<string, BreakdownPart>;
  eligible: boolean;
  ineligible_reason: string | null;
  crop: CropRow & { photos: MediaFile[]; farm_area: string | null; point: [number, number] | null };
  farmer_detail: FarmerRow;
  request: BuyingRequest & { areas: { text: string; area_id: string | null; label: string | null; centre: [number, number] | null }[] };
  buyer_detail: BuyerSummary;
  events: MatchEvent[];
  notifications: { kind: string; status: string; result: string | null; attempts: number; sent_at: string | null; created_at: string | null }[];
  price: { insight: PriceInsight; comparison: { offer_mid_per_kg: number; median_per_kg: number; difference_pct: number } | null };
  can: { approve: boolean; reject: boolean; connect: boolean; note: boolean };
}

export interface RequestGroup {
  request: BuyingRequest;
  buyer: BuyerSummary;
  items: MatchRow[];
  total_available_kg: number;
  min_qty_kg: number;
  max_qty_kg: number;
  coverage: "below_min" | "within" | "above_max";
  coverage_pct_of_min: number | null;
}

export type MatchCounts = Record<MatchStatus | `tab_${MatchTab}` | "all", number>;

export interface MatchFilters {
  tab?: MatchTab | "";
  crop?: string;
  country?: string;
  district?: string;
  score_min?: number | "";
  score_max?: number | "";
  flag?: string;
  created_from?: string;
  created_to?: string;
  buying_request_id?: string;
  q?: string;
  sort?: "score" | "created_at" | "updated_at";
  order?: "asc" | "desc";
  limit?: number;
  offset?: number;
}

export type MatchAction = "approve" | "reject" | "note" | "connect";

export interface ConfigSetting {
  key: string;
  label: string;
  value: number | boolean;
  default: number | boolean;
  min: number | null;
  max: number | null;
  type: "number" | "bool";
}

export interface ConfigChange {
  key: string;
  old_value: number | boolean | null;
  new_value: number | boolean;
  by: string;
  at: string | null;
}

export interface JobRun {
  id: string;
  job: string;
  status: "running" | "ok" | "failed";
  counts: Record<string, unknown> | null;
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
  params: Record<string, unknown> | null;
}

export interface BuyerMatch {
  id: string;
  version: number;
  status: MatchStatus;
  score: number;
  reasons: string[];
  flags: Flag[];
  request_id: string;
  crop_name: string;
  variety: string | null;
  district: string | null;
  area_hectares: number | null;
  harvest_month: string;
  quantity_available: string;
  quantity_available_kg: number;
  farmer: string;
  photos: string[];
  your_response: "interested" | "not_interested" | null;
  farmer_interested: boolean;
  notified_at: string | null;
  can_respond: boolean;
  contact: { name: string; phone: string } | null;
}

const A = "/admin/matches";

export const opsMatchApi = {
  counts: () => api<MatchCounts>(`${A}/counts`),
  list: (f: MatchFilters) => api<Page<MatchRow> & { flags: Flag[] }>(`${A}${qs(f as Record<string, string | number | undefined>)}`),
  get: (id: string) => api<MatchDetail>(`${A}/${id}`),
  byRequest: (requestId: string, includeClosed = false) =>
    api<RequestGroup>(`${A}/by-request/${requestId}${qs({ include_closed: includeClosed ? "true" : undefined })}`),
  review: (id: string, action: MatchAction, expected_version: number, note?: string) =>
    api<MatchRow>(`${A}/${id}/review`, { json: { action, note: note || null, expected_version } }),
  bulkApprove: (items: { id: string; expected_version: number }[]) =>
    api<{ approved: number; results: { id: string; ok: boolean; code?: string; message?: string; status?: string }[] }>(`${A}/bulk-approve`, {
      json: { items },
    }),
  config: () => api<{ settings: ConfigSetting[]; changes: ConfigChange[] }>("/admin/matching-config"),
  saveConfig: (changes: Record<string, number | boolean>) =>
    api<{ settings: ConfigSetting[]; changes: ConfigChange[] }>("/admin/matching-config", { method: "PUT", json: changes }),
  jobs: () => api<{ items: JobRun[]; jobs: string[] }>("/admin/jobs"),
  runJob: (name: string, range?: { start?: string; end?: string }) =>
    api<{ job: string; counts: Record<string, unknown> | null }>(`/admin/jobs/${name}/run`, { json: range ?? {} }),
};

export const buyerMatchApi = {
  list: (requestId?: string) => api<{ items: BuyerMatch[] }>(`/buyer/matches${qs({ request_id: requestId })}`),
  respond: (id: string, response: "interested" | "not_interested", expected_version: number) =>
    api<BuyerMatch>(`/buyer/matches/${id}/respond`, { json: { response, expected_version } }),
  preferences: () => api<{ show_company_to_farmers: boolean }>("/buyer/matching-preferences"),
  savePreferences: (show_company_to_farmers: boolean) =>
    api<{ show_company_to_farmers: boolean }>("/buyer/matching-preferences", { method: "PUT", json: { show_company_to_farmers } }),
};

export const MATCH_STATUS_LABEL: Record<MatchStatus, string> = {
  suggested: "Suggested",
  ops_approved: "Approved",
  ops_rejected: "Rejected",
  notified: "Sent to both",
  farmer_interested: "Farmer interested",
  buyer_interested: "Buyer interested",
  both_interested: "Both interested",
  connected: "Connected",
  declined: "Declined",
  invalidated: "No longer valid",
  expired: "Expired",
};

export const MATCH_TABS: { value: MatchTab; label: string }[] = [
  { value: "suggested", label: "Suggested" },
  { value: "ops_approved", label: "Approved" },
  { value: "notified", label: "Waiting for answers" },
  { value: "both_interested", label: "Both interested" },
  { value: "connected", label: "Connected" },
  { value: "closed", label: "Closed" },
];

export const EVENT_LABEL: Record<string, string> = {
  created: "Match found",
  rescored: "Score updated",
  terms_changed: "Crop or request changed",
  revived: "Eligible again",
  approve: "Approved",
  reject: "Rejected",
  note: "Note",
  auto_approve: "Approved automatically",
  notified: "Sent to farmer and buyer",
  farmer_interested: "Farmer interested",
  farmer_not_interested: "Farmer not interested",
  buyer_interested: "Buyer interested",
  buyer_not_interested: "Buyer not interested",
  connect: "Connected",
  invalidated: "No longer valid",
  expired: "Expired",
};

export const SCORE_PARTS: { key: string; label: string }[] = [
  { key: "location", label: "Location" },
  { key: "timing", label: "Timing" },
  { key: "quantity", label: "Quantity" },
  { key: "variety", label: "Variety" },
  { key: "grade", label: "Grade" },
];

export function scoreTone(score: number): string {
  return score >= 80 ? "bg-ok-wash text-ok" : score >= 65 ? "bg-orange-wash text-orange-ink" : "bg-cream text-muted";
}
