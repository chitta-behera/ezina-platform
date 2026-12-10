"use client";

import { useParams } from "next/navigation";
import { AppShell } from "@/components/AppShell";
import { FarmerDetailView } from "@/components/ops/FarmerDetailView";
import { Spinner } from "@/components/ui";
import { OPS_ROLES } from "@/lib/ops";
import { useMe } from "@/lib/useMe";

export default function FarmerPage() {
  const { id } = useParams<{ id: string }>();
  const { me } = useMe(OPS_ROLES);
  if (!me) return <Spinner />;
  return (
    <AppShell me={me}>
      <FarmerDetailView id={id} />
    </AppShell>
  );
}
