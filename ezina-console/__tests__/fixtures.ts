import type { CropDetail, CropListRow, FarmerDetail, FarmerRow } from "@/lib/ops";

export const farmerRow = (o: Partial<FarmerRow> = {}): FarmerRow => ({
  id: "f1",
  wa_id: "254712345678",
  phone_masked: "+25*******678",
  full_name: "John Kamau",
  farmer_type: "individual",
  status: "pending_review",
  country: "KE",
  address_text: "Njoro, Nakuru",
  address_lat: null,
  address_lng: null,
  id_document_status: "RECEIVED",
  selfie_status: "RECEIVED",
  name_match_status: "MATCHED",
  name_match_score: 98,
  face_match_status: "MATCHED",
  face_match_score: 96,
  verification_flagged: false,
  submitted_at: "2026-12-01T10:00:00Z",
  created_at: "2026-12-01T09:00:00Z",
  updated_at: "2026-12-01T10:00:00Z",
  ...o,
});

const link = (preview: "image" | "pdf" | "download" = "image") => ({ url: `/api/admin/files/media/x?exp=1&sig=s`, preview, expires_at: 1 });

export const farmerDetail = (o: Partial<FarmerDetail> = {}): FarmerDetail => ({
  ...farmerRow(),
  profile_name: "John",
  farmer_type_other: null,
  consent_given: true,
  consent_text_version: "v1",
  consent_at: "2026-12-01T09:00:00Z",
  review_note: null,
  review_requested_fields: null,
  reviewed_at: null,
  verification: { name_match_status: "PARTIAL", name_match_score: 71, id_extracted_name: "JOHN K KAMAU", face_match_status: "MISMATCH", face_match_score: 40, checked_at: null },
  organization: null,
  files: [{ id: "m1", purpose: "org_certificate", mime: "application/pdf", size: 10, created_at: null, deleted_at: null, file: link("pdf") }],
  identity_documents: [
    { id: "i1", kind: "ID_FRONT", id_document_type: "national_id", status: "ACCEPTED", mime: "image/jpeg", extracted_name: "JOHN K KAMAU", name_check_status: "PARTIAL", name_match_score: 71, face_check_status: null, face_similarity: null, face_threshold: null, face_confidence_band: null, face_warnings: null, uploaded_at: null, file: { ...link(), url: "/api/admin/files/identity/i1?exp=1&sig=a" } },
    { id: "i2", kind: "SELFIE", id_document_type: null, status: "ACCEPTED", mime: "image/jpeg", extracted_name: null, name_check_status: null, name_match_score: null, face_check_status: "MISMATCH", face_similarity: 40, face_threshold: 90, face_confidence_band: "no_match", face_warnings: ["eyes_closed"], uploaded_at: null, file: { ...link(), url: "/api/admin/files/identity/i2?exp=1&sig=b" } },
  ],
  crops: [],
  review_history: [],
  session: null,
  recent_messages: [],
  can_review: true,
  review_fields: { name: "Name", selfie: "Selfie", id_document: "ID photo" },
  ...o,
});

export const cropDetail = (o: Partial<CropDetail> = {}): CropDetail => ({
  id: "c1",
  farmer_id: "f1",
  crop_id: "maize",
  crop_name: "Maize",
  variety_name: "H614",
  variety_type: "hybrid",
  status: "pending_review",
  version: 2,
  latitude: -0.3,
  longitude: 35.9,
  area_value: 2,
  area_unit: "acre",
  area_hectares: 0.81,
  planting_month: "2026-09-01",
  expected_harvest_month: "2027-02-01",
  expected_qty_value: 20,
  expected_qty_unit: "bag",
  kg_per_bag: 90,
  expected_qty_kg: 1800,
  sale_qty_value: 15,
  sale_qty_kg: 1350,
  review_note: null,
  review_requested_fields: null,
  submitted_at: "2026-12-02T10:00:00Z",
  deleted_at: null,
  updated_at: "2026-12-02T10:00:00Z",
  photos: [{ id: "p1", purpose: "crop_photo", mime: "image/jpeg", size: 1, created_at: null, deleted_at: null, file: link() }],
  history: [],
  review_history: [],
  farmer: { id: "f1", full_name: "John Kamau", status: "approved", phone_masked: "+25*******678", farmer_type: "individual", country: "KE", address_text: null },
  can_review: true,
  can_approve: true,
  approve_blocked_reason: null,
  changes_since_approval: { last_approved_version: 1, approved_at: null, changes: [{ field: "area_value", label: "Area", before: 1, after: 2 }] },
  review_fields: { area: "Area", photos: "Photos" },
  ...o,
});

export const cropListRow = (o: Partial<CropListRow> = {}): CropListRow => {
  const d: Partial<CropDetail> = cropDetail();
  for (const k of ["photos", "history", "review_history", "changes_since_approval", "review_fields", "can_review"] as const) delete d[k];
  return { ...(d as CropListRow), can_approve: true, approve_blocked_reason: null, ...o };
};
