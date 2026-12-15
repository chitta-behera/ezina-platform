// Calls to ezina-core through the console's own origin (/api is proxied, see next.config.ts).

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public field?: string,
    public code?: string,
  ) {
    super(message);
  }
}

type Detail = string | { field?: string; message?: string; code?: string } | { msg: string; loc: string[] }[];

function toError(status: number, detail: Detail | undefined): ApiError {
  if (typeof detail === "string") return new ApiError(status, detail);
  if (Array.isArray(detail)) {
    // FastAPI validation errors: [{loc: ["body", "email"], msg: "..."}]
    const first = detail[0];
    const field = first?.loc?.[first.loc.length - 1];
    const msg = (first?.msg ?? "Please check this field.").replace(/^Value error, /, "");
    return new ApiError(status, field === "email" ? "Please enter a valid email address." : msg, field);
  }
  if (detail && typeof detail === "object") return new ApiError(status, detail.message ?? "Something went wrong.", detail.field, detail.code);
  return new ApiError(status, status >= 500 ? "Ezina is not reachable right now. Please try again." : "Something went wrong.");
}

export async function api<T = unknown>(path: string, init: { method?: string; json?: unknown; form?: FormData } = {}): Promise<T> {
  const headers: Record<string, string> = {};
  let body: BodyInit | undefined;
  if (init.json !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(init.json);
  } else if (init.form) {
    body = init.form;
  }
  let res: Response;
  try {
    res = await fetch(`/api${path}`, { method: init.method ?? (body ? "POST" : "GET"), headers, body, credentials: "same-origin", cache: "no-store" });
  } catch {
    throw new ApiError(0, "Can't reach Ezina. Check your connection and try again.");
  }
  const data = res.status === 204 ? null : await res.json().catch(() => null);
  if (!res.ok) throw toError(res.status, data?.detail);
  return data as T;
}

export type Role = "admin" | "operation" | "buyer";

export interface Me {
  id: string;
  email: string;
  first_name: string;
  last_name: string;
  role: Role;
  email_verified: boolean;
  buyer_status?: BuyerStatus;
  next: string;
}

export type BuyerStatus =
  | "profile"
  | "business"
  | "submitted"
  | "verification_pending"
  | "needs_information"
  | "verified"
  | "rejected"
  | "suspended";

export type BuyerType = "individual_trader" | "processor" | "wholesaler" | "retailer" | "exporter" | "institution" | "other";

export const BUYER_TYPES: { value: BuyerType; label: string }[] = [
  { value: "individual_trader", label: "Individual trader" },
  { value: "processor", label: "Processor" },
  { value: "wholesaler", label: "Wholesaler" },
  { value: "retailer", label: "Retailer" },
  { value: "exporter", label: "Exporter" },
  { value: "institution", label: "Institution" },
  { value: "other", label: "Other" },
];

export interface BuyerDocument {
  id: string;
  kind: "registration_certificate" | "identity_evidence";
  mime: string;
  size: number;
  name: string | null;
  preview: "image" | "pdf" | "download";
  url: string;
  uploaded_at: string | null;
}

export interface Buyer {
  status: BuyerStatus;
  editable: boolean;
  status_note: string | null;
  submitted_at: string | null;
  profile: { phone: string | null; phone_verified: boolean; buyer_type: BuyerType | null; buyer_type_other: string | null; company_name: string | null; country?: string | null };
  business: {
    registration_number: string | null;
    legal_name: string | null;
    tax_id: string | null;
    business_address: string | null;
    website: string | null;
    years_in_operation: number | null;
    contact_person: string | null;
    contact_designation: string | null;
  };
  documents: BuyerDocument[];
}

export const STATUS_LABEL: Record<BuyerStatus, string> = {
  profile: "Profile not finished",
  business: "Business details not finished",
  submitted: "Submitted",
  verification_pending: "Verification pending",
  needs_information: "Needs information",
  verified: "Verified",
  rejected: "Rejected",
  suspended: "Suspended",
};

export const TERMS_URL = "https://www.ezina.ai/terms";
export const PRIVACY_URL = "https://www.ezina.ai/privacy";
