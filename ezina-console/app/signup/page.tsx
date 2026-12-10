"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState, type FormEvent } from "react";
import { AuthShell } from "@/components/AuthShell";
import { Alert, Button, Divider, Field, GoogleButton, PasswordField } from "@/components/ui";
import { api, ApiError, PRIVACY_URL, TERMS_URL } from "@/lib/api";
import { useAuthConfig } from "@/lib/useAuthConfig";

type Errors = Partial<Record<"first_name" | "last_name" | "email" | "password" | "confirm_password" | "accept_terms" | "form", string>>;

function SignUpForm() {
  const router = useRouter();
  const params = useSearchParams();
  const cfg = useAuthConfig();
  const [f, setF] = useState({ first_name: "", last_name: "", email: "", password: "", confirm_password: "" });
  const [terms, setTerms] = useState(false);
  const [errors, setErrors] = useState<Errors>(
    params.get("error") === "no_account" ? { form: "There is no Ezina account for that Google account yet. Create one below." } : {},
  );
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: e.target.value });

  function check(): Errors {
    const e: Errors = {};
    if (!f.first_name.trim()) e.first_name = "Please enter your first name.";
    if (!f.last_name.trim()) e.last_name = "Please enter your last name.";
    if (!/^\S+@\S+\.\S+$/.test(f.email.trim())) e.email = "Please enter a valid email address.";
    if (f.password.length < 10) e.password = "Use at least 10 characters.";
    else if (!/[A-Za-z]/.test(f.password) || !/\d/.test(f.password)) e.password = "Use both letters and numbers.";
    if (f.confirm_password !== f.password) e.confirm_password = "The passwords don't match.";
    if (!terms) e.accept_terms = "Please agree to the Terms of Use and Privacy Policy.";
    return e;
  }

  async function submit(ev: FormEvent) {
    ev.preventDefault();
    const e = check();
    setErrors(e);
    if (Object.keys(e).length) return;
    setBusy(true);
    try {
      await api("/auth/signup", { json: { ...f, email: f.email.trim(), accept_terms: terms } });
      router.push(`/check-email?email=${encodeURIComponent(f.email.trim())}`);
    } catch (err) {
      const a = err instanceof ApiError ? err : new ApiError(0, "Something went wrong.");
      setErrors({ [a.field && a.field in f || a.field === "accept_terms" ? a.field : "form"]: a.message });
    } finally {
      setBusy(false);
    }
  }

  const googleHref = `/api/auth/google/start?intent=signup&terms=true`;

  return (
    <AuthShell
      title="Create your account"
      subtitle="Source verified produce from farmers on Ezina."
      footer={
        <>
          Already have an account?{" "}
          <Link href="/signin" className="font-semibold text-orange-ink hover:underline">
            Sign in
          </Link>
        </>
      }
    >
      <form onSubmit={submit} noValidate className="space-y-4">
        {errors.form && <Alert tone="bad">{errors.form}</Alert>}
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="First name" autoComplete="given-name" value={f.first_name} onChange={set("first_name")} error={errors.first_name} maxLength={100} />
          <Field label="Last name" autoComplete="family-name" value={f.last_name} onChange={set("last_name")} error={errors.last_name} maxLength={100} />
        </div>
        <Field label="Email" type="email" autoComplete="email" value={f.email} onChange={set("email")} error={errors.email} />
        <PasswordField label="Password" autoComplete="new-password" value={f.password} onChange={set("password")} error={errors.password} hint="At least 10 characters, with letters and numbers." />
        <PasswordField label="Confirm password" autoComplete="new-password" value={f.confirm_password} onChange={set("confirm_password")} error={errors.confirm_password} />
        <div>
          <label className="flex items-start gap-2 text-sm text-ink">
            <input type="checkbox" checked={terms} onChange={(e) => setTerms(e.target.checked)} className="mt-0.5 size-4 accent-[var(--color-orange-strong)]" aria-invalid={!!errors.accept_terms} />
            <span>
              I agree to the{" "}
              <a href={TERMS_URL} target="_blank" rel="noopener noreferrer" className="font-medium text-orange-ink underline">
                Terms of Use
              </a>{" "}
              and{" "}
              <a href={PRIVACY_URL} target="_blank" rel="noopener noreferrer" className="font-medium text-orange-ink underline">
                Privacy Policy
              </a>
            </span>
          </label>
          {errors.accept_terms && <p className="mt-1 text-xs text-bad">{errors.accept_terms}</p>}
        </div>
        <Button type="submit" loading={busy} className="w-full">
          Create account
        </Button>
        {cfg?.google_enabled && (
          <>
            <Divider>or</Divider>
            <div
              onClickCapture={(e) => {
                if (!terms) {
                  e.preventDefault();
                  setErrors({ ...errors, accept_terms: "Please agree to the Terms of Use and Privacy Policy first." });
                }
              }}
            >
              <GoogleButton href={googleHref}>Continue with Google</GoogleButton>
            </div>
          </>
        )}
      </form>
    </AuthShell>
  );
}

export default function SignUpPage() {
  return (
    <Suspense>
      <SignUpForm />
    </Suspense>
  );
}
