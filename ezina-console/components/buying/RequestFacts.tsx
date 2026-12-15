import { Facts } from "@/components/buying/RequestForm";
import type { BuyingRequest } from "@/lib/buying";
import { fmtInZone } from "@/lib/countries";

/** A saved request, in the buyer's own units; with `perKg`, the normalised per-kg values next to them (Ops). */
export function RequestFacts({ r, perKg = false }: { r: BuyingRequest; perKg?: boolean }) {
  const kg = (v: number | null) => (v === null ? "—" : v.toLocaleString(undefined, { maximumFractionDigits: 3 }));
  return (
    <Facts
      rows={[
        ["Crop", r.crop_name],
        ["Variety", r.variety_label],
        ["Grade", r.grade_label],
        ["Quality specifications", r.quality_spec_text],
        ["Quantity", perKg && r.qty_unit !== "kg" ? `${r.quantity_text ?? "—"} = ${kg(r.min_qty_kg)}–${kg(r.max_qty_kg)} kg` : r.quantity_text],
        ["Price", perKg && r.price_unit !== "kg" ? `${r.price_text ?? "—"} = ${r.price_per_kg_text ?? "—"}` : r.price_text],
        ["Frequency", r.frequency_label],
        ["Delivery", r.dates_text],
        ["Sourcing locations", r.locations.join(", ")],
        ["Collection or delivery", r.fulfilment_mode === "farmer_delivers" ? `Farmer delivers to: ${r.delivery_address ?? "—"}` : r.fulfilment_label ? `${r.fulfilment_label}${r.collection_notes ? ` (${r.collection_notes})` : ""}` : null],
        ["Packaging", r.packaging_text],
        ["Payment terms", r.payment_terms_label],
        ["Payment methods", r.payment_methods_label],
        ["Expires", r.expires_at ? fmtInZone(r.expires_at, r.timezone, true) : null],
      ]}
    />
  );
}
