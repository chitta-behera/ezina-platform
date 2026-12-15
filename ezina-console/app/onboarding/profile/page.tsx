"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { OnboardingShell } from "@/components/OnboardingShell";
import { Alert, Button, Field, Spinner } from "@/components/ui";
import { api, ApiError, BUYER_TYPES, type Buyer, type BuyerType } from "@/lib/api";
import { useMe } from "@/lib/useMe";
import { useCountries } from "@/lib/countries";

const ROLES = ["buyer" as const];

export default function ProfilePage() {
  const router = useRouter();
  const { me } = useMe(ROLES);
  const countries = useCountries();
  const [buyer, setBuyer] = useState<Buyer | null>(null);
  const [phone, setPhone] = useState("");
  const [type, setType] = useState<BuyerType | "">("");
  const [other, setOther] = useState("");
  const [company, setCompany] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!me) return;
    api<Buyer>("/buyer").then((b) => {
      if (!b.editable) return router.replace("/buyer");
      setBuyer(b);
      setPhone(b.profile.phone ?? "");
      setType(b.profile.buyer_type ?? "");
      setOther(b.profile.buyer_type_other ?? "");
      setCompany(b.profile.company_name ?? "");
    });
  }, [me, router]);

  const individual = type === "individual_trader";

  async function submit(ev: FormEvent) {
    ev.preventDefault();
    const e: Record<string, string> = {};
    if (!phone.trim()) e.phone = "Please enter your phone number.";
    if (!type) e.buyer_type = "Please choose your buyer type.";
    if (type === "other" && !other.trim()) e.buyer_type_other = "Please describe your type of business.";
    if (type && !individual && !company.trim()) e.company_name = "Please enter your company or business name.";
    setErrors(e);
    if (Object.keys(e).length) return;
    setBusy(true);
    try {
      await api("/buyer/profile", { method: "PUT", json: { phone, buyer_type: type, buyer_type_other: other || null, company_name: company || null } });
      router.push("/onboarding/business");
    } catch (err) {
      const a = err instanceof ApiError ? err : new ApiError(0, "Something went wrong.");
      setErrors({ [a.field ?? "form"]: a.message });
    } finally {
      setBusy(false);
    }
  }

  if (!me || !buyer) return <Spinner />;

  return (
    <OnboardingShell step={1} title={`Welcome, ${me.first_name}`} subtitle="Tell us about you and your business. It takes about a minute.">
      <form onSubmit={submit} noValidate className="space-y-5">
        {errors.form && <Alert tone="bad">{errors.form}</Alert>}
        <Field
          label="Phone number"
          type="tel"
          autoComplete="tel"
          placeholder={countries.find((c) => c.default)?.phone_example ?? "+260 971 234 567"}
          value={phone}
          onChange={(e) => setPhone(e.target.value)}
          error={errors.phone}
          hint="Include the country code. We'll confirm this number with a code later."
        />
        <fieldset>
          <legend className="text-sm font-medium text-ink">Buyer type</legend>
          <div className="mt-2 grid gap-2 sm:grid-cols-2">
            {BUYER_TYPES.map((t) => (
              <label
                key={t.value}
                className={`flex cursor-pointer items-center gap-2 rounded-[var(--radius-btn)] border px-3 py-2.5 text-sm ${type === t.value ? "border-orange-strong bg-orange-wash" : "border-line hover:bg-cream"}`}
              >
                <input type="radio" name="buyer_type" value={t.value} checked={type === t.value} onChange={() => setType(t.value)} className="accent-[var(--color-orange-strong)]" />
                {t.label}
              </label>
            ))}
          </div>
          {errors.buyer_type && <p className="mt-1 text-xs text-bad">{errors.buyer_type}</p>}
        </fieldset>
        {type === "other" && <Field label="Describe your type of business" value={other} onChange={(e) => setOther(e.target.value)} error={errors.buyer_type_other} maxLength={200} />}
        <Field
          label="Company / business name"
          optional={individual}
          autoComplete="organization"
          value={company}
          onChange={(e) => setCompany(e.target.value)}
          error={errors.company_name}
          maxLength={200}
        />
        <div className="flex justify-end">
          <Button type="submit" loading={busy}>
            Continue
          </Button>
        </div>
      </form>
    </OnboardingShell>
  );
}
