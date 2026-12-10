"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { AuthShell } from "@/components/AuthShell";
import { Alert, Button } from "@/components/ui";
import { api } from "@/lib/api";

function CheckEmail() {
  const email = useSearchParams().get("email") ?? "";
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);

  async function resend() {
    setBusy(true);
    await api("/auth/resend-verification", { json: { email } }).catch(() => null);
    setBusy(false);
    setSent(true);
  }

  return (
    <AuthShell title="Check your email" footer={<Link href="/signin" className="font-semibold text-orange-ink hover:underline">Back to sign in</Link>}>
      <div className="space-y-4 text-sm text-ink">
        <p>
          We sent a verification link to <strong>{email || "your email address"}</strong>. Open it to finish creating your account.
        </p>
        <p className="text-muted">The link works for 24 hours. If you can&apos;t find the email, check your spam folder.</p>
        {sent && <Alert tone="ok">A new link is on its way.</Alert>}
        {email && !sent && (
          <Button variant="secondary" onClick={resend} loading={busy} className="w-full">
            Send a new link
          </Button>
        )}
      </div>
    </AuthShell>
  );
}

export default function CheckEmailPage() {
  return (
    <Suspense>
      <CheckEmail />
    </Suspense>
  );
}
