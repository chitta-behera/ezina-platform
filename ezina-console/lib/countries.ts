"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";

/** An open country (ezina-core /api/reference/countries, from ezina_domain/config/countries.yaml). */
export interface CountryInfo {
  code: string;
  name: string;
  currency: string;
  currency_symbol: string;
  timezone: string;
  default: boolean;
  pilot: boolean;
  phone_example: string | null;
  admin_levels: string[];
  tax_id_label: string;
  tax_id_hint: string | null;
  registration_label: string;
}

let loaded: Promise<CountryInfo[]> | null = null;

/** The countries in display order (Zambia, the default, first); fetched once per page load. */
export function loadCountries(): Promise<CountryInfo[]> {
  loaded ??= api<{ items: CountryInfo[] }>("/reference/countries")
    .then((r) => r.items)
    .catch((e) => {
      loaded = null; // try again next time
      throw e;
    });
  return loaded;
}

/** The country list, or [] while loading (or when it can't be loaded). */
export function useCountries(): CountryInfo[] {
  const [items, setItems] = useState<CountryInfo[]>([]);
  useEffect(() => {
    let live = true;
    loadCountries()
      .then((r) => live && setItems(r))
      .catch(() => live && setItems([]));
    return () => {
      live = false;
    };
  }, []);
  return items;
}

/** The symbol of a currency code from the list ("ZMW" → "K"), else the code itself. */
export function symbolFor(countries: CountryInfo[], currency: string | null | undefined): string {
  return countries.find((c) => c.currency === currency)?.currency_symbol ?? currency ?? "";
}

/** "K10.50" / "KSh 10.50" / "₹10.50" (as ezina-core writes it), with "/kg" when `per` is given. */
export function money(v: number | null | undefined, symbol: string, per?: string): string {
  if (v === null || v === undefined) return "—";
  const sep = symbol.length > 1 && /[A-Za-z]$/.test(symbol) ? " " : "";
  const n = Number(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return `${symbol}${sep}${n}${per ? `/${per}` : ""}`;
}

/** A date (and time) shown in a country's time zone, e.g. a Zambian request's expiry in Africa/Lusaka. */
export function fmtInZone(v: string | null | undefined, timeZone: string | null | undefined, withTime = false): string {
  if (!v) return "—";
  const d = new Date(v);
  const tz = timeZone ?? undefined;
  return withTime
    ? `${d.toLocaleString(undefined, { timeZone: tz })}${tz ? ` (${tz.split("/").pop()?.replace(/_/g, " ")} time)` : ""}`
    : d.toLocaleDateString(undefined, { timeZone: tz });
}
