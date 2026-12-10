"use client";

import { AppShell } from "@/components/AppShell";
import { FarmerQueue } from "@/components/ops/FarmerQueue";
import { Spinner } from "@/components/ui";
import { OPS_ROLES } from "@/lib/ops";
import { useMe } from "@/lib/useMe";

export default function FarmersPage() {
  const { me } = useMe(OPS_ROLES);
  if (!me) return <Spinner />;
  return (
    <AppShell me={me}>
      <FarmerQueue />
    </AppShell>
  );
}
