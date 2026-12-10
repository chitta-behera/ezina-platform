"use client";

import { useParams } from "next/navigation";
import { AppShell } from "@/components/AppShell";
import { CropDetailView } from "@/components/ops/CropDetailView";
import { Spinner } from "@/components/ui";
import { OPS_ROLES } from "@/lib/ops";
import { useMe } from "@/lib/useMe";

export default function CropPage() {
  const { id } = useParams<{ id: string }>();
  const { me } = useMe(OPS_ROLES);
  if (!me) return <Spinner />;
  return (
    <AppShell me={me}>
      <CropDetailView id={id} />
    </AppShell>
  );
}
