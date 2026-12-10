"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { RequestForm } from "@/components/buying/RequestForm";
import { Alert, Spinner } from "@/components/ui";
import { buyingApi, EMPTY_FIELDS, fieldsOf, type BuyingRequestDetail, type FormDefaults } from "@/lib/buying";
import { useMe } from "@/lib/useMe";

const ROLES = ["buyer" as const];

function NewRequest() {
  const { me } = useMe(ROLES);
  const router = useRouter();
  const renewId = useSearchParams().get("renew");
  const [defaults, setDefaults] = useState<FormDefaults | null>(null);
  const [source, setSource] = useState<BuyingRequestDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!me) return;
    buyingApi.defaults().then(setDefaults).catch((e: Error) => setError(e.message));
    if (renewId) buyingApi.get(renewId).then(setSource).catch((e: Error) => setError(e.message));
  }, [me, renewId]);

  if (!me) return <Spinner />;
  const ready = defaults && (!renewId || source);
  return (
    <AppShell me={me}>
      <div className="mx-auto max-w-3xl space-y-6">
        <div>
          <Link href="/buyer" className="text-sm text-orange-ink hover:underline">
            ← Dashboard
          </Link>
          <h1 className="mt-2 font-display text-2xl font-bold text-navy">{renewId ? "Renew buying request" : "New buying request"}</h1>
        </div>
        {error && <Alert tone="bad">{error}</Alert>}
        {!ready ? (
          !error && <Spinner />
        ) : !defaults.can_create ? (
          <Alert tone="warn">{defaults.reason}</Alert>
        ) : renewId && source && !source.actions.includes("renew") ? (
          <Alert tone="warn">This request can&apos;t be renewed.</Alert>
        ) : (
          <RequestForm
            mode={renewId ? "renew" : "new"}
            initial={source ? fieldsOf(source, false) : EMPTY_FIELDS}
            source={source ?? undefined}
            defaults={defaults}
            onDone={(r) => router.push(`/buyer/requests/${r.id}`)}
          />
        )}
      </div>
    </AppShell>
  );
}

export default function NewRequestPage() {
  return (
    <Suspense fallback={<Spinner />}>
      <NewRequest />
    </Suspense>
  );
}
