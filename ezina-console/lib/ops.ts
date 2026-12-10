// Typed client for the Ops review API of ezina-core (/api/admin/*). The console never calls ezina-connect.
import { api } from "@/lib/api";

export type FarmerStatus = "in_progress" | "pending_review" | "needs_info" | "approved" | "rejected";
export type CropStatus = "draft" | "pending_review" | "needs_info" | "approved" | "rejected";
export type ReviewAction = "approve" | "reject" | "request_info";
export type Counts<S extends string> = Record<S, number> & { all: number };

export interface FileLink {
  url: string;
  preview: "image" | "pdf" | "download";
  expires_at: number;
}

export interface FarmerRow {
  id: string;
  wa_id: string;
  phone_masked: string;
  full_name: string | null;
  farmer_type: string | null;
  status: FarmerStatus;
  country: string | null;
  address_text: string | null;
  address_lat: number | null;
  address_lng: number | null;
  id_document_status: string;
  selfie_status: string;
  name_match_status: string | null;
  name_match_score: number | null;
  face_match_status: string | null;
  face_match_score: number | null;
  verification_flagged: boolean;
  submitted_at: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface NotificationState {
  id: string;
  status: "pending" | "sent" | "skipped" | "failed";
  result: string | null;
  attempts: number;
  last_error: string | null;
  next_attempt_at: string | null;
  sent_at: string | null;
}

export interface ReviewEntry {
  id: string;
  action: ReviewAction;
  note: string | null;
  requested_fields: string[] | null;
  ops_user_id: string | null;
  ops_user_name: string | null;
  at: string | null;
  notification: NotificationState | null;
}

export interface IdentityDoc {
  id: string;
  kind: "ID_FRONT" | "ID_BACK" | "SELFIE";
  id_document_type: string | null;
  status: string;
  mime: string;
  extracted_name: string | null;
  name_check_status: string | null;
  name_match_score: number | null;
  face_check_status: string | null;
  face_similarity: number | null;
  face_threshold: number | null;
  face_confidence_band: string | null;
  face_warnings: string[] | null;
  uploaded_at: string | null;
  file: FileLink;
}

export interface MediaFile {
  id: string;
  purpose: string;
  mime: string;
  size: number;
  created_at: string | null;
  deleted_at: string | null;
  file: FileLink;
}

export interface CropRow {
  id: string;
  farmer_id: string;
  crop_id: string;
  crop_name: string;
  variety_name: string | null;
  variety_type: string | null;
  status: CropStatus;
  version: number;
  latitude: number | null;
  longitude: number | null;
  area_value: number;
  area_unit: string;
  area_hectares: number;
  planting_month: string | null;
  expected_harvest_month: string | null;
  expected_qty_value: number;
  expected_qty_unit: string;
  kg_per_bag: number | null;
  expected_qty_kg: number;
  sale_qty_value: number;
  sale_qty_kg: number;
  review_note: string | null;
  review_requested_fields: string[] | null;
  submitted_at: string | null;
  deleted_at: string | null;
  updated_at: string | null;
}

export interface FarmerSummary {
  id: string;
  full_name: string | null;
  status: FarmerStatus;
  phone_masked: string;
  farmer_type: string | null;
  country: string | null;
  address_text: string | null;
}

export interface CropListRow extends CropRow {
  farmer: FarmerSummary;
  can_approve: boolean;
  approve_blocked_reason: string | null;
}

export interface FarmerDetail extends FarmerRow {
  profile_name: string | null;
  farmer_type_other: string | null;
  consent_given: boolean;
  consent_text_version: string | null;
  consent_at: string | null;
  review_note: string | null;
  review_requested_fields: string[] | null;
  reviewed_at: string | null;
  verification: {
    name_match_status: string | null;
    name_match_score: number | null;
    id_extracted_name: string | null;
    face_match_status: string | null;
    face_match_score: number | null;
    checked_at: string | null;
  };
  organization: { org_name: string; legal_structure: string | null; registration_number: string | null; member_count: number | null; applicant_role: string | null } | null;
  files: MediaFile[];
  identity_documents: IdentityDoc[];
  crops: CropRow[];
  review_history: ReviewEntry[];
  session: { current_flow: string | null; current_step: string | null; handoff: boolean; handoff_reason: string | null; last_inbound_at: string | null } | null;
  recent_messages: { direction: string; type: string; text: string | null; status: string; at: string | null }[];
  can_review: boolean;
  review_fields: Record<string, string>;
}

export interface CropChange {
  field: string;
  label: string;
  before: string | number | boolean | null;
  after: string | number | boolean | null;
}

export interface CropDetail extends CropRow {
  photos: MediaFile[];
  history: { version: number; change_type: string; changed_by: string; at: string | null }[];
  review_history: ReviewEntry[];
  farmer: FarmerSummary;
  can_review: boolean;
  can_approve: boolean;
  approve_blocked_reason: string | null;
  changes_since_approval: { last_approved_version: number | null; approved_at: string | null; changes: CropChange[] };
  review_fields: Record<string, string>;
}

export interface Page<T> {
  total: number;
  items: T[];
  limit: number;
  offset: number;
}

export interface ReviewBody {
  action: ReviewAction;
  note?: string | null;
  fields?: string[] | null;
  expected_updated_at?: string | null;
}

export interface ReviewResult {
  status: string;
  notification: string;
  review_action_id: string;
  updated_at: string | null;
}

function qs(params: Record<string, string | number | boolean | undefined | null>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "" && v !== false) p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
}

export const opsApi = {
  farmerCounts: () => api<Counts<FarmerStatus>>("/admin/farmers/counts"),
  farmers: (params: Record<string, string | number | boolean | undefined>) => api<Page<FarmerRow>>(`/admin/farmers${qs(params)}`),
  farmer: (id: string) => api<FarmerDetail>(`/admin/farmers/${id}`),
  reviewFarmer: (id: string, body: ReviewBody) => api<ReviewResult>(`/admin/farmers/${id}/review`, { json: body }),
  releaseHandoff: (id: string) => api(`/admin/farmers/${id}/handoff/release`, { method: "POST" }),
  cropCounts: () => api<Counts<CropStatus>>("/admin/crops/counts"),
  crops: (params: Record<string, string | number | boolean | undefined>) => api<Page<CropListRow>>(`/admin/crops${qs(params)}`),
  crop: (id: string) => api<CropDetail>(`/admin/crops/${id}`),
  reviewCrop: (id: string, body: ReviewBody) => api<ReviewResult>(`/admin/crops/${id}/review`, { json: body }),
  cropCatalog: () => api<{ crops: { id: string; name: string }[]; varieties: { id: string; crop_id: string; name: string }[] }>("/admin/crop-catalog"),
};

export const FARMER_STATUS_LABEL: Record<FarmerStatus, string> = {
  in_progress: "In progress",
  pending_review: "Pending review",
  needs_info: "Needs info",
  approved: "Approved",
  rejected: "Rejected",
};
export const CROP_STATUS_LABEL: Record<CropStatus, string> = {
  draft: "Draft",
  pending_review: "Pending review",
  needs_info: "Needs info",
  approved: "Approved",
  rejected: "Rejected",
};
export const FARMER_TYPE_LABEL: Record<string, string> = {
  individual: "Individual",
  group: "Farmer group",
  cooperative: "Cooperative / FPO",
  commercial: "Commercial farm",
  other: "Other",
};

export function fmtDate(v: string | null | undefined, withTime = false): string {
  if (!v) return "—";
  const d = new Date(v);
  return withTime ? d.toLocaleString() : d.toLocaleDateString();
}

export function fmtMonth(v: string | null | undefined): string {
  if (!v) return "—";
  const [y, m] = v.split("-");
  return new Date(Number(y), Number(m) - 1, 1).toLocaleDateString(undefined, { month: "short", year: "numeric" });
}

export function fmtNum(v: number | null | undefined, digits = 1): string {
  return v === null || v === undefined ? "—" : Number(v).toLocaleString(undefined, { maximumFractionDigits: digits });
}

/** Who may use the Ops pages (the server checks it again on every call). */
export const OPS_ROLES: ("admin" | "operation")[] = ["admin", "operation"];
