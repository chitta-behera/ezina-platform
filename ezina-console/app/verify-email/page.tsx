"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { AuthShell } from "@/components/AuthShell";
import { Alert, Spinner } from "@/components/ui";
import { api, type Me } from "@/lib/api";

function Verify() {
  const router = useRouter();
  const token = useSearchParams().get("token");
  const [error, setError] = useState<string | null>(token ? null : "This link is incomplete.");
  const started = useRef(false); // the token works once: don't send it twice (React strict mode)

  useEffect(() => {
    if (!token || started.current) return;
    started.current = true;
    api<Me>("/auth/verify-email", { json: { token } })
      .then(() => api<Me>("/me"))
      .then((me) => router.replace(me.next))
      .catch((e) => setError(e instanceof Error ? e.message : "This link has expired or was already used."));
  }, [token, router]);

  return (
    <AuthShell title="Verifying your email">
      {error ? (
        <div className="space-y-4 text-sm">
          <Alert tone="bad">{error}</Alert>
          <p>
            If your email is already verified, <Link href="/signin" className="font-semibold text-orange-ink underline">sign in</Link>. Otherwise sign in and choose
            &ldquo;Send a new link&rdquo;.
          </p>
        </div>
      ) : (
        <Spinner label="Verifying…" />
      )}
    </AuthShell>
  );
}

export default function VerifyEmailPage() {
  return (
    <Suspense>
      <Verify />
    </Suspense>
  );
}
