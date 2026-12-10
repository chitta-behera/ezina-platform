"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState, type FormEvent } from "react";
import { AuthShell } from "@/components/AuthShell";
import { Alert, Button, Divider, Field, GoogleButton, PasswordField } from "@/components/ui";
import { api, ApiError, type Me } from "@/lib/api";
import { useAuthConfig } from "@/lib/useAuthConfig";

const URL_ERRORS: Record<string, string> = {
  google: "Google sign-in didn't work. Please try again.",
  inactive: "This account has been deactivated. Contact Ezina for help.",
  unreachable: "Ezina is not reachable right now. Please try again.",
};

function SignInForm() {
  const router = useRouter();
  const params = useSearchParams();
  const cfg = useAuthConfig();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(URL_ERRORS[params.get("error") ?? ""] ?? null);
  const [unverified, setUnverified] = useState(false);
  const [resent, setResent] = useState(false);
  const [busy, setBusy] = useState(false);

  async function submit(ev: FormEvent) {
    ev.preventDefault();
    setError(null);
    setUnverified(false);
    if (!email.trim() || !password) {
      setError("Please enter your email and password.");
      return;
    }
    setBusy(true);
    try {
      const me = await api<Me>("/auth/signin", { json: { email: email.trim(), password } });
      const full = await api<Me>("/me").catch(() => me);
      router.replace(full.next ?? "/");
    } catch (e) {
      if (e instanceof ApiError && e.code === "email_not_verified") setUnverified(true);
      else setError(e instanceof Error ? e.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  async function resend() {
    await api("/auth/resend-verification", { json: { email: email.trim() } }).catch(() => null);
    setResent(true);
  }

  return (
    <AuthShell
      title="Sign in"
      subtitle="Welcome back to Ezina."
      footer={
        <>
          New to Ezina?{" "}
          <Link href="/signup" className="font-semibold text-orange-ink hover:underline">
            Create an account
          </Link>
        </>
      }
    >
      <form onSubmit={submit} noValidate className="space-y-4">
        {error && <Alert tone="bad">{error}</Alert>}
        {unverified && (
          <Alert tone="warn">
            Please verify your email first. We sent a link to {email.trim()}.{" "}
            {resent ? (
              <strong>A new link is on its way.</strong>
            ) : (
              <button type="button" onClick={resend} className="font-semibold underline">
                Send a new link
              </button>
            )}
          </Alert>
        )}
        <Field label="Email" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} />
        <PasswordField label="Password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
        <div className="text-right">
          <Link href="/forgot-password" className="text-sm font-medium text-orange-ink hover:underline">
            Forgot password?
          </Link>
        </div>
        <Button type="submit" loading={busy} className="w-full">
          Sign in
        </Button>
        {cfg?.google_enabled && (
          <>
            <Divider>or</Divider>
            <GoogleButton href="/api/auth/google/start?intent=signin">Continue with Google</GoogleButton>
          </>
        )}
      </form>
    </AuthShell>
  );
}

export default function SignInPage() {
  return (
    <Suspense>
      <SignInForm />
    </Suspense>
  );
}
