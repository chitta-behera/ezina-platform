import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { BuyerMatches } from "@/components/buying/BuyerMatches";
import { RequestForm } from "@/components/buying/RequestForm";
import { RequestList } from "@/components/buying/RequestList";
import { MatchDetailView } from "@/components/ops/MatchDetailView";
import { MatchQueue } from "@/components/ops/MatchQueue";
import { MatchingSettings } from "@/components/ops/MatchingSettings";
import { PriceTrend } from "@/components/ops/PriceTrend";
import { ToastProvider } from "@/components/ops/Toast";
import { EMPTY_FIELDS, type FormDefaults } from "@/lib/buying";
import type { BuyerMatch, MatchDetail, MatchRow } from "@/lib/matching";
import type { PriceStat } from "@/lib/prices";
import { mockApi } from "./mockApi";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), useSearchParams: () => new URLSearchParams() }));

const row: MatchRow = {
  id: "m1", version: 1, status: "suggested", status_reason: null, score: 92, flags: [{ code: "partial_quantity", label: "Partial quantity" }],
  reasons: ["In Nakuru county (Njoro)", "Harvest Mar 2027 inside the delivery window"], crop_id: "maize", crop_name: "Maize", country: "KE",
  district: "Njoro, Nakuru", farm_area_id: "KE-32-02", crop_registration_id: "c1", buying_request_id: "r1",
  farmer: { id: "f1", name: "Wanjiru Kamau", status: "approved" }, buyer: { id: "b1", company_name: "Agro Ltd", name: "Amina Otieno", status: "verified" },
  harvest_month: "Mar 2027", quantity_available: "1.5 t", request_quantity: "1–2 tonnes", request_price: "KSh 9.80–KSh 10.50/kg",
  request_dates: "15 Mar 2027", farmer_response: null, buyer_response: null, declined_by: null, ops_note: null,
  created_at: "2026-12-10T08:00:00Z", updated_at: null, notified_farmer_at: null, connected_at: null,
};
const second: MatchRow = { ...row, id: "m2", version: 3, score: 70, flags: [], farmer: { id: "f2", name: "John Otieno", status: "approved" } };
const counts = { tab_suggested: 2, tab_ops_approved: 0, tab_notified: 0, tab_both_interested: 0, tab_connected: 0, tab_closed: 0, all: 2 };

describe("Ops matches queue", () => {
  it("lists matches with score, flags and reasons, and bulk-approves the selected ones with their versions", async () => {
    const calls = mockApi((u) => {
      if (u.pathname === "/api/reference/crops") return { body: { items: [{ id: "maize", name: "Maize" }] } };
      if (u.pathname === "/api/admin/matches/counts") return { body: counts };
      if (u.pathname === "/api/admin/matches") return { body: { total: 2, limit: 25, offset: 0, items: [row, second], flags: row.flags } };
      if (u.pathname === "/api/admin/matches/bulk-approve") return { body: { approved: 2, results: [{ id: "m1", ok: true }, { id: "m2", ok: true }] } };
      return undefined;
    });
    const user = userEvent.setup();
    render(<ToastProvider><MatchQueue /></ToastProvider>);
    const link = await screen.findByRole("link", { name: "Maize: Wanjiru Kamau" });
    expect(link).toHaveAttribute("href", "/ops/matches/m1");
    expect(screen.getByText("92")).toBeInTheDocument();
    expect(screen.getAllByText("Partial quantity").length).toBeGreaterThan(0);
    expect(calls.find((c) => c.path === "/api/admin/matches")!.query.get("tab")).toBe("suggested");
    await user.click(screen.getByLabelText("Select all suggested matches on this page"));
    await user.click(screen.getByRole("button", { name: "Approve selected" }));
    await waitFor(() => expect(calls.some((c) => c.path === "/api/admin/matches/bulk-approve")).toBe(true));
    expect(calls.find((c) => c.path === "/api/admin/matches/bulk-approve")!.body).toEqual({
      items: [{ id: "m1", expected_version: 1 }, { id: "m2", expected_version: 3 }],
    });
  });

  it("filters by flag and minimum score", async () => {
    const calls = mockApi((u) => {
      if (u.pathname === "/api/admin/matches") return { body: { total: 0, limit: 25, offset: 0, items: [], flags: row.flags } };
      if (u.pathname === "/api/admin/matches/counts") return { body: counts };
      if (u.pathname === "/api/reference/crops") return { body: { items: [] } };
      return undefined;
    });
    const user = userEvent.setup();
    render(<ToastProvider><MatchQueue /></ToastProvider>);
    await screen.findByText("No matches here.");
    await user.selectOptions(screen.getByLabelText("Flag"), "partial_quantity");
    await user.type(screen.getByLabelText("Minimum score"), "80");
    await waitFor(() => {
      const last = calls.filter((c) => c.path === "/api/admin/matches").at(-1)!;
      expect(last.query.get("flag")).toBe("partial_quantity");
      expect(last.query.get("score_min")).toBe("80");
    });
  });
});

const detail: MatchDetail = {
  ...row,
  score_breakdown: {
    location: { weight: 40, fraction: 1, points: 40, reason: "In Nakuru county (Njoro)" },
    timing: { weight: 25, fraction: 1, points: 25, reason: "Harvest Mar 2027 inside the delivery window" },
    quantity: { weight: 20, fraction: 0.6, points: 12, reason: "Covers 1.2 t of 2 t minimum" },
    variety: { weight: 10, fraction: 1, points: 10, reason: "Buyer accepts any variety" },
    grade: { weight: 5, fraction: 1, points: 5, reason: "Buyer accepts any grade" },
  },
  eligible: true, ineligible_reason: null,
  crop: { id: "c1", farmer_id: "f1", crop_id: "maize", crop_name: "Maize", variety_name: "H614", variety_type: "hybrid", status: "approved", version: 1, latitude: -0.33, longitude: 35.94, area_value: 2, area_unit: "acre", area_hectares: 0.81, planting_month: "2026-09-01", expected_harvest_month: "2027-03-01", expected_qty_value: 20, expected_qty_unit: "bag", kg_per_bag: 90, expected_qty_kg: 1800, sale_qty_value: 10, sale_qty_kg: 1500, review_note: null, review_requested_fields: null, submitted_at: null, deleted_at: null, updated_at: null, photos: [], farm_area: "Njoro, Nakuru", point: [-0.33, 35.94] },
  farmer_detail: { id: "f1", wa_id: "+254711000001", phone_masked: "+2547•••001", full_name: "Wanjiru Kamau", farmer_type: "individual", status: "approved", country: "KE", address_text: "Kiamba, Njoro", address_lat: null, address_lng: null, id_document_status: "RECEIVED", selfie_status: "RECEIVED", name_match_status: null, name_match_score: null, face_match_status: null, face_match_score: null, verification_flagged: false, submitted_at: null, created_at: null, updated_at: null },
  request: { id: "r1", crop_name: "Maize", qty_unit: "kg", price_unit: "kg", min_qty_kg: 1000, max_qty_kg: 2000, quantity_text: "1,000–2,000 kg", price_text: "KSh 9.80–10.50/kg", locations: ["Nakuru"], payment_methods: [], areas: [{ text: "Nakuru", area_id: "KE-32", label: "Nakuru", centre: [-0.5, 36.0] }] } as unknown as MatchDetail["request"],
  buyer_detail: { id: "b1", name: "Amina Otieno", email: "amina@agro.co.ke", active: true, status: "verified", verified: true, company_name: "Agro Ltd", buyer_type: "processor", country: "KE", phone: "+254712345678", business_address: null, legal_name: null, registration_number: null },
  events: [{ event: "created", from_status: null, to_status: "suggested", actor: "system", by: "System", note: null, at: "2026-12-10T08:00:00Z" }],
  notifications: [],
  price: { insight: { available: false, text: "Not enough data", message: "Not enough data" }, comparison: null },
  can: { approve: true, reject: true, connect: false, note: true },
};

describe("Ops match detail", () => {
  it("shows the score breakdown and approves with the version; reject needs a reason", async () => {
    const calls = mockApi((u, init) => {
      if (u.pathname === "/api/admin/matches/m1" && (init.method ?? "GET") === "GET") return { body: detail };
      if (u.pathname === "/api/admin/matches/m1/review") return { body: { ...row, status: "ops_approved", version: 2 } };
      return undefined;
    });
    const user = userEvent.setup();
    render(<ToastProvider><MatchDetailView id="m1" /></ToastProvider>);
    expect(await screen.findByText("Covers 1.2 t of 2 t minimum")).toBeInTheDocument();
    expect(screen.getByText("92 / 100")).toBeInTheDocument();
    expect(screen.getByText("Not enough price data for this crop and area yet.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Connect farmer and buyer" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Reject" }));
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Reject match" }));
    expect(within(dialog).getByText("Please write a note.")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await user.click(screen.getByRole("button", { name: "Approve and notify" }));
    await waitFor(() => expect(calls.some((c) => c.path === "/api/admin/matches/m1/review")).toBe(true));
    expect(calls.find((c) => c.path === "/api/admin/matches/m1/review")!.body).toEqual({ action: "approve", note: null, expected_version: 1 });
  });

  it("shows the reload message on a conflict", async () => {
    mockApi((u, init) => {
      if (u.pathname === "/api/admin/matches/m1" && (init.method ?? "GET") === "GET") return { body: detail };
      if (u.pathname === "/api/admin/matches/m1/review") return { status: 409, body: { detail: { code: "conflict", message: "changed" } } };
      return undefined;
    });
    const user = userEvent.setup();
    render(<ToastProvider><MatchDetailView id="m1" /></ToastProvider>);
    await user.click(await screen.findByRole("button", { name: "Approve and notify" }));
    expect(await screen.findByText(/just updated by someone else/)).toBeInTheDocument();
  });
});

const bm: BuyerMatch = {
  id: "m1", version: 4, status: "notified", score: 92, reasons: ["In Nakuru county (Njoro)"], flags: [], request_id: "r1", crop_name: "Maize",
  variety: "H614", district: "Njoro, Nakuru", area_hectares: 0.81, harvest_month: "Mar 2027", quantity_available: "1.5 t", quantity_available_kg: 1500,
  farmer: "Verified farmer", photos: [], your_response: null, farmer_interested: false, notified_at: null, can_respond: true, contact: null,
};

describe("Buyer matches", () => {
  it("shows matched farmers without their identity and sends Interested with the version", async () => {
    const calls = mockApi((u) => {
      if (u.pathname === "/api/buyer/matches") return { body: { items: [bm] } };
      if (u.pathname === "/api/buyer/matching-preferences") return { body: { show_company_to_farmers: false } };
      if (u.pathname === "/api/buyer/matches/m1/respond") return { body: { ...bm, version: 5, your_response: "interested", can_respond: false } };
      return undefined;
    });
    const user = userEvent.setup();
    render(<BuyerMatches requestId="r1" />);
    expect(await screen.findByText(/Verified farmer · Njoro, Nakuru/)).toBeInTheDocument();
    expect(calls[0]!.query.get("request_id")).toBe("r1");
    await user.click(screen.getByRole("button", { name: "Interested" }));
    expect(await screen.findByText("Interested")).toBeInTheDocument();
    expect(screen.getByText(/Waiting for the farmer/)).toBeInTheDocument();
    expect(calls.find((c) => c.path === "/api/buyer/matches/m1/respond")!.body).toEqual({ response: "interested", expected_version: 4 });
  });

  it("shows the farmer's contact once connected, and saves the company-name setting", async () => {
    const calls = mockApi((u) => {
      if (u.pathname === "/api/buyer/matches") return { body: { items: [{ ...bm, status: "connected", can_respond: false, your_response: "interested", contact: { name: "Wanjiru Kamau", phone: "+254711000001" } }] } };
      if (u.pathname === "/api/buyer/matching-preferences") return { body: { show_company_to_farmers: false } };
      return undefined;
    });
    const user = userEvent.setup();
    render(<BuyerMatches requestId="r1" />);
    expect(await screen.findByRole("link", { name: "+254711000001" })).toHaveAttribute("href", "tel:+254711000001");
    await user.click(await screen.findByLabelText(/Show my company name to farmers/));
    await waitFor(() => expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ show_company_to_farmers: true }));
  });
});

describe("Request form price hint and place suggestions", () => {
  const defaults: FormDefaults = { can_create: true, reason: null, country: "KE", currency: "KES", currency_symbol: "KSh", timezone: "Africa/Nairobi", delivery_address: null };
  it("shows the published price for the crop and suggests places", async () => {
    const calls = mockApi((u) => {
      if (u.pathname === "/api/reference/crops") return { body: { items: [{ id: "maize", name: "Maize" }] } };
      if (u.pathname.endsWith("/varieties")) return { body: { items: [] } };
      if (u.pathname === "/api/reference/grades") return { body: { items: [{ code: "any", label: "Any", requires_text: false }] } };
      if (u.pathname === "/api/buyer/price-insights") return { body: { available: true, text: "Recent prices for Maize in Nakuru: median KSh 11.00/kg (from 3 buyers)" } };
      if (u.pathname === "/api/reference/areas") return { body: { items: [{ id: "KE-32-02", name: "Njoro", level: 2, kind: "sub_county", label: "Njoro, Nakuru" }] } };
      return undefined;
    });
    const user = userEvent.setup();
    const { container } = render(<ToastProvider><RequestForm mode="new" initial={{ ...EMPTY_FIELDS, crop_id: "maize", locations: ["Nakuru"] }} defaults={defaults} onDone={vi.fn()} /></ToastProvider>);
    expect(await screen.findByText(/median KSh 11.00\/kg \(from 3 buyers\)/)).toBeInTheDocument();
    expect(calls.find((c) => c.path === "/api/buyer/price-insights")!.query.get("location")).toBe("Nakuru");
    await user.type(screen.getByLabelText("District or town"), "Njo");
    await waitFor(() => expect(container.querySelector('#area-suggestions option[value="Njoro, Nakuru"]')).not.toBeNull());
  });
});

describe("Matching settings", () => {
  it("lets only admins edit, and sends only the changed values", async () => {
    const settings = [
      { key: "threshold", label: "Minimum score", value: 50, default: 50, min: 0, max: 100, type: "number" },
      { key: "auto_approve_enabled", label: "Auto-approve", value: false, default: false, min: null, max: null, type: "bool" },
    ];
    const calls = mockApi((u) => {
      if (u.pathname === "/api/admin/matching-config") return { body: { settings, changes: [] } };
      if (u.pathname === "/api/admin/jobs") return { body: { items: [], jobs: ["match_nightly"] } };
      return undefined;
    });
    const user = userEvent.setup();
    const { unmount } = render(<ToastProvider><MatchingSettings isAdmin={false} /></ToastProvider>);
    expect(await screen.findByLabelText("Minimum score")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save settings" })).not.toBeInTheDocument();
    unmount();
    render(<ToastProvider><MatchingSettings isAdmin /></ToastProvider>);
    const input = await screen.findByLabelText("Minimum score");
    await user.clear(input);
    await user.type(input, "60");
    await user.click(screen.getByRole("button", { name: "Save settings" }));
    await waitFor(() => expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ threshold: 60 }));
    expect(screen.getByRole("button", { name: "Run now: Full re-match" })).toBeInTheDocument();
    expect(screen.getByText(/Run it once after setup to match existing data/)).toBeInTheDocument();
  });
});

describe("Price trend chart", () => {
  const stat = (period: string, source: PriceStat["source"], median: number, published = true): PriceStat => ({
    country: "KE", crop_id: "maize", grade: "any", area_key: "*", area_name: null, area_level: 0, period_type: "month", period_start: period, source,
    currency: "KES", median, p25: median - 1, p75: median + 1, min: median - 2, max: median + 2, n_obs: 3, n_buyers: 3, source_counts: {}, change_pct: null, published, median_text: null,
  });
  it("labels each line directly and has a legend", () => {
    render(<PriceTrend periodType="month" currency="KES" stats={[stat("2026-10-01", "combined", 10), stat("2026-11-01", "combined", 11), stat("2026-11-01", "offers", 12, false)]} />);
    const legend = screen.getByRole("list", { name: "Legend" });
    expect(within(legend).getByText("Combined")).toBeInTheDocument();
    expect(within(legend).getByText("Buyer offers")).toBeInTheDocument();
    expect(screen.getByText("Combined 11.00")).toBeInTheDocument();
    expect(screen.getByText("Buyer offers 12.00")).toBeInTheDocument();
  });
  it("says when there is nothing to show", () => {
    render(<PriceTrend periodType="month" currency="KES" stats={[]} />);
    expect(screen.getByText("No prices for these filters yet.")).toBeInTheDocument();
  });
});

describe("Buyer dashboard", () => {
  const req = (id: string, matches: { count: number; awaiting_you: number }) =>
    ({ id, status: "active", version: 1, crop_name: "Maize", variety_label: null, actions: [], quantity_text: "1–2 tonnes", price_text: null,
       frequency_label: "One-time", dates_text: null, expires_at: null, updated_at: null, expiring_soon: false, days_left: null, review_note: null, matches });
  it("points to the request's matches and says how many wait for an answer", async () => {
    mockApi((u) => {
      if (u.pathname === "/api/buyer/buying-requests")
        return { body: { total: 3, limit: 100, offset: 0, counts: { active: 3, all: 3 }, items: [req("r1", { count: 2, awaiting_you: 1 }), req("r2", { count: 1, awaiting_you: 0 }), req("r3", { count: 0, awaiting_you: 0 })] } };
      return undefined;
    });
    render(<ToastProvider><RequestList canCreate reason={null} /></ToastProvider>);
    expect(await screen.findByRole("link", { name: /1 new farmer match: say if you're interested/ })).toHaveAttribute("href", "/buyer/requests/r1#matches");
    expect(screen.getByRole("link", { name: /1 matched farmer$/ })).toHaveAttribute("href", "/buyer/requests/r2#matches");
    expect(screen.getAllByRole("link", { name: /match/ })).toHaveLength(2);
  });
});
