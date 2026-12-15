"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { DocumentUpload } from "@/components/DocumentUpload";
import { OnboardingShell } from "@/components/OnboardingShell";
import { Alert, Button, Field, Spinner, TextArea } from "@/components/ui";
import { api, ApiError, type Buyer, type BuyerDocument } from "@/lib/api";
import { useMe } from "@/lib/useMe";
import { useCountries } from "@/lib/countries";

const ROLES = ["buyer" as const];
type BizKey = keyof Buyer["business"];
const EMPTY: Record<BizKey, string> = {
  registration_number: "",
  legal_name: "",
  tax_id: "",
  business_address: "",
  website: "",
  years_in_operation: "",
  contact_person: "",
  contact_designation: "",
};

export default function BusinessPage() {
  const router = useRouter();
  const { me } = useMe(ROLES);
  const countries = useCountries();
  const [buyer, setBuyer] = useState<Buyer | null>(null);
  const [f, setF] = useState(EMPTY);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<"save" | "submit" | null>(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    if (!me) return;
    api<Buyer>("/buyer").then((b) => {
      if (!b.editable) return router.replace("/buyer");
      if (b.status === "profile") return router.replace("/onboarding/profile");
      setBuyer(b);
      setF(Object.fromEntries(Object.entries(b.business).map(([k, v]) => [k, v == null ? "" : String(v)])) as typeof EMPTY);
    });
  }, [me, router]);

  if (!me || !buyer) return <Spinner />;
  const individual = buyer.profile.buyer_type === "individual_trader";
  const rules = countries.find((c) => c.code === buyer.profile.country); // Zambia: TPIN, PACRA
  const doc = (kind: BuyerDocument["kind"]) => buyer.documents.find((d) => d.kind === kind);
  const set = (k: BizKey) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => setF({ ...f, [k]: e.target.value });
  const uploaded = (d: BuyerDocument) => {
    setBuyer({ ...buyer, documents: [...buyer.documents.filter((x) => x.kind !== d.kind), d] });
    setErrors((e) => ({ ...e, [d.kind]: "" }));
  };

  async function send(submit: boolean) {
    setBusy(submit ? "submit" : "save");
    setErrors({});
    setSaved(false);
    const years = f.years_in_operation.trim();
    if (years && !/^\d{1,3}$/.test(years)) {
      setErrors({ years_in_operation: "Please enter a whole number of years." });
      setBusy(null);
      return;
    }
    try {
      const b = await api<Buyer>("/buyer/business", {
        method: "PUT",
        json: { ...Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v.trim() || null])), years_in_operation: years ? Number(years) : null, submit },
      });
      if (submit) router.replace("/buyer");
      else {
        setBuyer(b);
        setSaved(true);
      }
    } catch (e) {
      const a = e instanceof ApiError ? e : new ApiError(0, "Something went wrong.");
      setErrors({ [a.field ?? "form"]: a.message });
      if (a.field === "profile") router.push("/onboarding/profile");
    } finally {
      setBusy(null);
    }
  }

  return (
    <OnboardingShell
      step={2}
      title={individual ? "Identity evidence" : "Business details"}
      subtitle={individual ? "As an individual trader, we only need a document that shows who you are." : "These details let the Ezina team verify your business."}
    >
      <div className="space-y-5">
        {buyer.status === "needs_information" && buyer.status_note && (
          <Alert tone="warn">
            <strong>The Ezina team needs more information:</strong> {buyer.status_note}
          </Alert>
        )}
        {errors.form && <Alert tone="bad">{errors.form}</Alert>}
        {saved && <Alert tone="ok">Saved. You can come back and finish later.</Alert>}

        {individual ? (
          <DocumentUpload
            kind="identity_evidence"
            label="Identity document (national ID, passport or driving licence)"
            current={doc("identity_evidence")}
            error={errors.identity_evidence}
            onUploaded={uploaded}
          />
        ) : (
          <>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label={rules?.registration_label ?? "Company registration number"} value={f.registration_number} onChange={set("registration_number")} error={errors.registration_number} maxLength={100} />
              <Field label={rules?.tax_id_label ?? "Tax ID"} hint={rules?.tax_id_hint ?? undefined} value={f.tax_id} onChange={set("tax_id")} error={errors.tax_id} maxLength={100} />
            </div>
            <Field label="Registered legal name" value={f.legal_name} onChange={set("legal_name")} error={errors.legal_name} maxLength={200} />
            <DocumentUpload kind="registration_certificate" label="Registration certificate" current={doc("registration_certificate")} error={errors.registration_certificate} onUploaded={uploaded} />
            <TextArea label="Business address" rows={3} value={f.business_address} onChange={set("business_address")} error={errors.business_address} maxLength={1000} />
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Website" optional placeholder="www.example.com" value={f.website} onChange={set("website")} error={errors.website} maxLength={300} />
              <Field label="Years in operation" inputMode="numeric" value={f.years_in_operation} onChange={set("years_in_operation")} error={errors.years_in_operation} />
              <Field label="Contact person" autoComplete="name" value={f.contact_person} onChange={set("contact_person")} error={errors.contact_person} maxLength={200} />
              <Field label="Designation" autoComplete="organization-title" value={f.contact_designation} onChange={set("contact_designation")} error={errors.contact_designation} maxLength={200} />
            </div>
          </>
        )}

        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-5">
          <Link href="/onboarding/profile" className="text-sm font-medium text-orange-ink hover:underline">
            ← Buyer profile
          </Link>
          <div className="flex gap-2">
            {!individual && (
              <Button variant="secondary" loading={busy === "save"} disabled={!!busy} onClick={() => send(false)}>
                Save for later
              </Button>
            )}
            <Button loading={busy === "submit"} disabled={!!busy} onClick={() => send(true)}>
              Submit for verification
            </Button>
          </div>
        </div>
      </div>
    </OnboardingShell>
  );
}
