"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { RequestForm } from "@/components/buying/RequestForm";
import { Alert, Spinner } from "@/components/ui";
import { buyingApi, fieldsOf, type BuyingRequestDetail, type FormDefaults } from "@/lib/buying";
import { useMe } from "@/lib/useMe";

const ROLES = ["buyer" as const];

export default function EditRequestPage() {
  const { me } = useMe(ROLES);
  const router = useRouter();
  const { id } = useParams<{ id: string }>();
  const [r, setR] = useState<BuyingRequestDetail | null>(null);
  const [defaults, setDefaults] = useState<FormDefaults | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!me) return;
    buyingApi.get(id).then(setR).catch((e: Error) => setError(e.message));
    buyingApi.defaults().then(setDefaults).catch((e: Error) => setError(e.message));
  }, [me, id]);

  if (!me) return <Spinner />;
  return (
    <AppShell me={me}>
      <div className="mx-auto max-w-3xl space-y-6">
        <div>
          <Link href={`/buyer/requests/${id}`} className="text-sm text-orange-ink hover:underline">
            ← Back to the request
          </Link>
          <h1 className="mt-2 font-display text-2xl font-bold text-navy">Edit buying request</h1>
        </div>
        {error && <Alert tone="bad">{error}</Alert>}
        {!r || !defaults ? (
          !error && <Spinner />
        ) : !r.actions.includes("edit") ? (
          <Alert tone="warn">This request can&apos;t be edited now.</Alert>
        ) : (
          <>
            {r.status === "needs_info" && r.review_note && (
              <Alert tone="warn">
                <strong>Ezina asks for changes:</strong> {r.review_note}
              </Alert>
            )}
            <RequestForm mode="edit" initial={fieldsOf(r)} source={r} defaults={defaults} onDone={(d) => router.push(`/buyer/requests/${d.id}`)} />
          </>
        )}
      </div>
    </AppShell>
  );
}
