"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState, type FormEvent } from "react";
import { AuthShell } from "@/components/AuthShell";
import { Alert, Button, PasswordField } from "@/components/ui";
import { api, ApiError, type Me } from "@/lib/api";

/** Reset password, and the first password of an operation user invited by an admin (same endpoint). */
export function NewPasswordForm({ title, subtitle, cta }: { title: string; subtitle: string; cta: string }) {
  const router = useRouter();
  const token = useSearchParams().get("token") ?? "";
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [errors, setErrors] = useState<{ password?: string; confirm_password?: string; form?: string }>(token ? {} : { form: "This link is incomplete." });
  const [busy, setBusy] = useState(false);

  async function submit(ev: FormEvent) {
    ev.preventDefault();
    if (password.length < 10) return setErrors({ password: "Use at least 10 characters." });
    if (confirm !== password) return setErrors({ confirm_password: "The passwords don't match." });
    setBusy(true);
    setErrors({});
    try {
      await api<Me>("/auth/reset-password", { json: { token, password, confirm_password: confirm } });
      const me = await api<Me>("/me");
      router.replace(me.next);
    } catch (e) {
      const a = e instanceof ApiError ? e : new ApiError(0, "Something went wrong.");
      setErrors(a.field === "password" || a.field === "confirm_password" ? { [a.field]: a.message } : { form: a.message });
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthShell title={title} subtitle={subtitle} footer={<Link href="/signin" className="font-semibold text-orange-ink hover:underline">Back to sign in</Link>}>
      <form onSubmit={submit} noValidate className="space-y-4">
        {errors.form && (
          <Alert tone="bad">
            {errors.form}{" "}
            <Link href="/forgot-password" className="font-semibold underline">
              Get a new link
            </Link>
          </Alert>
        )}
        <PasswordField label="New password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} error={errors.password} hint="At least 10 characters, with letters and numbers." />
        <PasswordField label="Confirm password" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} error={errors.confirm_password} />
        <Button type="submit" loading={busy} disabled={!token} className="w-full">
          {cta}
        </Button>
      </form>
    </AuthShell>
  );
}
