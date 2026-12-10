"use client";

import { useParams } from "next/navigation";
import { AppShell } from "@/components/AppShell";
import { BuyingDetailView } from "@/components/ops/BuyingDetailView";
import { Spinner } from "@/components/ui";
import { OPS_ROLES } from "@/lib/ops";
import { useMe } from "@/lib/useMe";

export default function BuyingRequestPage() {
  const { id } = useParams<{ id: string }>();
  const { me } = useMe(OPS_ROLES);
  if (!me) return <Spinner />;
  return (
    <AppShell me={me}>
      <BuyingDetailView id={id} />
    </AppShell>
  );
}
