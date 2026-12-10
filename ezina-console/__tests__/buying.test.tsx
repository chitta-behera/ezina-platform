import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { BuyerActions } from "@/components/buying/BuyerActions";
import { RequestForm } from "@/components/buying/RequestForm";
import { ReviewActions } from "@/components/ops/ReviewActions";
import { ToastProvider } from "@/components/ops/Toast";
import { checkFields, EMPTY_FIELDS, type BuyingRequest, type FormDefaults, type RequestFields } from "@/lib/buying";
import { mockApi } from "./mockApi";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), useSearchParams: () => new URLSearchParams() }));

const defaults: FormDefaults = { can_create: true, reason: null, country: "BW", currency: "BWP", currency_symbol: "P", timezone: "Africa/Gaborone", delivery_address: "Plot 4, Gaborone" };
const future = "2099-01-10";
const full: RequestFields = {
  ...EMPTY_FIELDS, crop_id: "maize", variety_any: true, grade_code: "any", qty_min: "1", qty_max: "2", qty_unit: "tonne",
  price_min: "9.80", price_max: "10.50", price_unit: "kg", frequency: "one_time", delivery_date_from: future,
  locations: ["Nakuru"], fulfilment_mode: "buyer_collects", payment_terms: "on_delivery", payment_methods: ["cash"],
};

function reference(url: URL) {
  if (url.pathname === "/api/reference/crops") return { body: { items: [{ id: "maize", name: "Maize" }] } };
  if (url.pathname.endsWith("/varieties")) return { body: { items: [{ id: "maize_h614", name: "H614" }] } };
  if (url.pathname === "/api/reference/grades") return { body: { items: [{ code: "any", label: "Any", requires_text: false }, { code: "other", label: "Other", requires_text: true }] } };
  return undefined;
}

describe("checkFields (the browser copy of the submit checks)", () => {
  it("accepts a complete request", () => expect(checkFields(full, "2026-12-09", false)).toEqual({}));
  it("names each problem", () => {
    const e = checkFields({ ...full, qty_min: "5", qty_max: "3", price_unit: "bag", delivery_date_from: "2026-12-01", locations: [], payment_methods: [], payment_terms: "other", fulfilment_mode: "farmer_delivers" }, "2026-12-09", true);
    expect(Object.keys(e).sort()).toEqual(["delivery_address", "delivery_date_from", "grade_other_text", "kg_per_pack", "locations", "payment_methods", "payment_terms_other", "qty_max"].sort());
  });
  it("checks recurring dates", () => {
    const e = checkFields({ ...full, frequency: "weekly", delivery_date_from: null, start_date: "2099-02-01", end_date: "2099-02-01" }, "2026-12-09", false);
    expect(e).toEqual({ end_date: "The end date must be after the start date." });
  });
});

describe("RequestForm", () => {
  it("shows the errors next to the fields instead of submitting an incomplete request", async () => {
    const calls = mockApi((u) => reference(u));
    const user = userEvent.setup();
    render(<ToastProvider><RequestForm mode="new" initial={EMPTY_FIELDS} defaults={defaults} onDone={vi.fn()} /></ToastProvider>);
    await user.click(screen.getByRole("button", { name: "Review" }));
    expect(screen.getByText("Please check the highlighted answers.")).toBeInTheDocument();
    expect(screen.getByText("Please choose the crop.")).toBeInTheDocument();
    expect(calls.filter((c) => c.method !== "GET")).toHaveLength(0);
  });

  it("asks for the pack size when pricing per bag, and shows the currency from the country", async () => {
    mockApi((u) => reference(u));
    const user = userEvent.setup();
    render(<ToastProvider><RequestForm mode="new" initial={full} defaults={defaults} onDone={vi.fn()} /></ToastProvider>);
    expect(screen.getByText("BWP")).toBeInTheDocument();
    expect(screen.queryByLabelText("kg per bag")).not.toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Per"), "bag");
    expect(screen.getByLabelText("kg per bag")).toBeInTheDocument();
  });

  it("reviews a summary, then submits", async () => {
    const calls = mockApi((u, init) => reference(u) ?? (init.method === "POST" ? { status: 201, body: { id: "r1" } } : undefined));
    const onDone = vi.fn();
    const user = userEvent.setup();
    render(<ToastProvider><RequestForm mode="new" initial={full} defaults={defaults} onDone={onDone} /></ToastProvider>);
    await waitFor(() => expect(screen.getByRole("option", { name: "Any" })).toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: "Review" }));
    expect(screen.getByRole("heading", { name: "Check your buying request" })).toBeInTheDocument();
    expect(screen.getByText(/P9.80–P10.50 per kg/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Submit for review" }));
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    const post = calls.find((c) => c.method === "POST")!;
    expect(post.path).toBe("/api/buyer/buying-requests");
    expect(post.body).toMatchObject({ submit: true, crop_id: "maize", variety_any: true, locations: ["Nakuru"], kg_per_pack: null, start_date: null });
  });

  it("warns that editing an active request sends it back to review, and handles a conflict", async () => {
    const calls = mockApi((u, init) => reference(u) ?? (init.method === "PUT" ? { status: 409, body: { detail: { code: "conflict", message: "stale" } } } : undefined));
    const user = userEvent.setup();
    const source = { id: "r1", status: "active", version: 4 } as BuyingRequest;
    render(<ToastProvider><RequestForm mode="edit" initial={full} source={source} defaults={defaults} onDone={vi.fn()} /></ToastProvider>);
    expect(screen.getByText(/sends it back to Ezina for review/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save draft" })).not.toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("option", { name: "Any" })).toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: "Review" }));
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText(/Reload to see the latest/)).toBeInTheDocument();
    expect(calls.find((c) => c.method === "PUT")?.body).toMatchObject({ expected_version: 4, submit: false });
  });
});

describe("BuyerActions", () => {
  const r = { id: "r1", version: 3, crop_name: "Maize", status: "active", actions: ["edit", "pause", "cancel", "renew"], expiring_soon: true } as unknown as BuyingRequest;

  it("shows only the actions the server allows, and Renew links to a prefilled form", () => {
    mockApi(() => undefined);
    render(<ToastProvider><BuyerActions r={r} onChanged={vi.fn()} /></ToastProvider>);
    expect(screen.queryByRole("button", { name: "Resume" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Renew" })).toHaveAttribute("href", "/buyer/requests/new?renew=r1");
    expect(screen.getByRole("link", { name: "Edit" })).toHaveAttribute("href", "/buyer/requests/r1/edit");
  });

  it("confirms before cancelling and sends the reason with the version", async () => {
    const calls = mockApi(() => ({ body: { ...r, status: "cancelled", actions: [] } }));
    const onChanged = vi.fn();
    const user = userEvent.setup();
    render(<ToastProvider><BuyerActions r={r} onChanged={onChanged} /></ToastProvider>);
    await user.click(screen.getByRole("button", { name: "Cancel request" }));
    const dialog = screen.getByRole("dialog", { name: "Cancel the Maize request?" });
    expect(calls).toHaveLength(0);
    await user.type(within(dialog).getByLabelText(/Reason/), "Bought elsewhere");
    await user.click(within(dialog).getByRole("button", { name: "Cancel request" }));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
    expect(calls[0]).toMatchObject({ path: "/api/buyer/buying-requests/r1/cancel", method: "POST", body: { expected_version: 3, reason: "Bought elsewhere" } });
  });
});

describe("ReviewActions for buying requests", () => {
  it("requests info with a note only (no field groups) and sends the version", async () => {
    const calls = mockApi(() => ({ body: { status: "needs_info", version: 3 } }));
    const onDone = vi.fn();
    const user = userEvent.setup();
    render(
      <ToastProvider>
        <ReviewActions kind="buying_request" id="r1" name="Maize" updatedAt={null} expectedVersion={2} canReview canApprove fields={{}} onDone={onDone} onConflict={vi.fn()} />
      </ToastProvider>,
    );
    await user.click(screen.getByRole("button", { name: "Request info" }));
    await user.type(screen.getByLabelText(/Note \(sent to the buyer\)/), "Price range unclear");
    await user.click(screen.getByRole("button", { name: "Send request" }));
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    expect(calls[0]).toMatchObject({ path: "/api/admin/buying-requests/r1/review", body: { action: "request_info", note: "Price range unclear", expected_version: 2 } });
    expect(await screen.findByRole("status")).toHaveTextContent("The buyer gets an email.");
  });
});
