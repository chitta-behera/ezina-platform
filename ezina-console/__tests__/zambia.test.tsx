import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { PriceDashboard } from "@/components/ops/PriceDashboard";
import { PriceTrend } from "@/components/ops/PriceTrend";
import { fmtInZone, money, symbolFor, type CountryInfo } from "@/lib/countries";
import type { PriceStat } from "@/lib/prices";
import { mockApi } from "./mockApi";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }), useSearchParams: () => new URLSearchParams() }));

const country = (code: string, name: string, currency: string, symbol: string, timezone: string, dflt = false): CountryInfo => ({
  code, name, currency, currency_symbol: symbol, timezone, default: dflt, pilot: dflt, phone_example: null, admin_levels: [],
  tax_id_label: code === "ZM" ? "TPIN" : "Tax ID", tax_id_hint: null, registration_label: "Company registration number",
});
const COUNTRIES = [
  country("ZM", "Zambia", "ZMW", "K", "Africa/Lusaka", true),
  country("KE", "Kenya", "KES", "KSh", "Africa/Nairobi"),
  country("IN", "India", "INR", "₹", "Asia/Kolkata"),
  country("BW", "Botswana", "BWP", "P", "Africa/Gaborone"),
];

describe("Zambian money and times", () => {
  it("writes kwacha as K10.50/kg, like ezina-core", () => {
    expect(money(10.5, "K", "kg")).toBe("K10.50/kg");
    expect(money(1234.5, "K")).toBe("K1,234.50");
    expect(money(9.8, "KSh", "kg")).toBe("KSh 9.80/kg");
    expect(money(null, "K")).toBe("—");
    expect(symbolFor(COUNTRIES, "ZMW")).toBe("K");
    expect(symbolFor(COUNTRIES, "XYZ")).toBe("XYZ");
  });
  it("shows a Zambian expiry in Lusaka time", () => {
    // midnight in Lusaka (UTC+2) is 22:00 UTC the day before
    expect(fmtInZone("2027-03-12T22:00:00Z", "Africa/Lusaka", true)).toMatch(/3\/13\/2027.*12:00:00.*AM \(Lusaka time\)|13.*03.*2027.*00:00.*\(Lusaka time\)/);
    expect(fmtInZone("2027-03-12T22:00:00Z", "Africa/Lusaka")).toMatch(/13/);
  });
});

describe("Price dashboard", () => {
  it("lists Zambia first, starts on it and shows kwacha", async () => {
    const calls = mockApi((u) => {
      if (u.pathname === "/api/reference/countries") return { body: { items: COUNTRIES, default: "ZM" } };
      if (u.pathname === "/api/reference/crops") return { body: { items: [{ id: "maize", name: "Maize" }] } };
      if (u.pathname === "/api/reference/grades") return { body: { items: [{ code: "any", label: "Any" }] } };
      if (u.pathname === "/api/admin/price-areas") return { body: { items: [] } };
      if (u.pathname === "/api/admin/price-stats") return { body: { items: [] } };
      if (u.pathname === "/api/admin/market-data/imports") return { body: { items: [] } };
      return undefined;
    });
    render(<PriceDashboard />);
    const select = await screen.findByRole("combobox", { name: "Country" });
    await waitFor(() => expect(within(select).getAllByRole("option").map((o) => o.textContent)).toEqual(["Zambia", "Kenya", "India", "Botswana"]));
    expect(select).toHaveValue("ZM");
    await waitFor(() => expect(calls.some((c) => c.path === "/api/admin/price-stats" && c.query.get("country") === "ZM")).toBe(true));
    expect(calls.some((c) => c.query.get("country") === "KE")).toBe(false);
    expect(await screen.findByText("Median price per kg (ZMW)")).toBeInTheDocument();
    await userEvent.setup().selectOptions(select, "KE");
    await waitFor(() => expect(calls.some((c) => c.path === "/api/admin/price-stats" && c.query.get("country") === "KE")).toBe(true));
  });

  it("labels the chart in kwacha", () => {
    const st = (period: string, median: number): PriceStat => ({
      country: "ZM", crop_id: "maize", grade: "any", area_key: "*", area_name: null, area_level: 0, period_type: "month", period_start: period, source: "combined",
      currency: "ZMW", median, p25: median, p75: median, min: median, max: median, n_obs: 3, n_buyers: 3, source_counts: {}, change_pct: null, published: true, median_text: null,
    });
    render(<PriceTrend periodType="month" currency="ZMW" symbol="K" stats={[st("2026-10-01", 5), st("2026-11-01", 5.5)]} />);
    expect(screen.getByRole("img", { name: "Median price per kg in ZMW, by month" })).toBeInTheDocument();
    expect(screen.getByText("Combined 5.50")).toBeInTheDocument(); // the hover tooltip shows K5.50/kg (money(), above)
  });
});
