// Price intelligence (ezina-core /api/admin/price-stats, market imports, /api/buyer/price-insights).
import { api } from "@/lib/api";
import { qs } from "@/lib/buying";

export type PriceSource = "offers" | "deals" | "market" | "combined";

export interface PriceStat {
  country: string;
  crop_id: string;
  crop_name?: string;
  grade: string;
  area_key: string;
  area_name: string | null;
  area_level: number;
  period_type: "week" | "month";
  period_start: string;
  source: PriceSource;
  currency: string;
  currency_symbol?: string;
  median: number | null;
  p25: number | null;
  p75: number | null;
  min: number | null;
  max: number | null;
  n_obs: number;
  n_buyers: number;
  source_counts: Record<string, number>;
  change_pct: number | null;
  published: boolean;
  median_text: string | null;
}

export type PriceInsight =
  | ({ available: true; text: string; grade: string; area_name: string | null; offers: PriceStat | null; market: PriceStat | null } & PriceStat)
  | { available: false; text: string; message: string };

export interface MarketImport {
  id: string;
  filename: string;
  rows_total: number;
  rows_imported: number;
  errors: { row: number; field: string; message: string }[];
  status: string;
  uploaded_by: string | null;
  created_at: string | null;
}

export interface StatFilters {
  country?: string;
  crop?: string;
  grade?: string;
  area?: string;
  period_type?: "week" | "month";
  source?: PriceSource | "";
  date_from?: string;
  date_to?: string;
}

export const priceApi = {
  stats: (f: StatFilters) => api<{ items: PriceStat[] }>(`/admin/price-stats${qs(f as Record<string, string>)}`),
  areas: (country: string) => api<{ items: { id: string; name: string; level: number; parent_id: string | null }[] }>(`/admin/price-areas${qs({ country })}`),
  imports: () => api<{ items: MarketImport[] }>("/admin/market-data/imports"),
  upload: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return api<MarketImport>("/admin/market-data/imports", { form });
  },
  removeImport: (id: string) => api<MarketImport & { observations_removed: number }>(`/admin/market-data/imports/${id}`, { method: "DELETE" }),
  insight: (p: { crop_id: string; area_id?: string; location?: string; grade?: string }) =>
    api<PriceInsight>(`/buyer/price-insights${qs(p)}`),
};

export const SOURCE_LABEL: Record<PriceSource, string> = {
  offers: "Buyer offers",
  deals: "Deals",
  market: "Market data",
  combined: "Combined",
};
