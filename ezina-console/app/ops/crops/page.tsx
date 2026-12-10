"use client";

import { AppShell } from "@/components/AppShell";
import { CropQueue } from "@/components/ops/CropQueue";
import { Spinner } from "@/components/ui";
import { OPS_ROLES } from "@/lib/ops";
import { useMe } from "@/lib/useMe";

export default function CropsPage() {
  const { me } = useMe(OPS_ROLES);
  if (!me) return <Spinner />;
  return (
    <AppShell me={me}>
      <CropQueue />
    </AppShell>
  );
}
