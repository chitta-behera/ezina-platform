"use client";

import { AppShell } from "@/components/AppShell";
import { PriceDashboard } from "@/components/ops/PriceDashboard";
import { Spinner } from "@/components/ui";
import { OPS_ROLES } from "@/lib/ops";
import { useMe } from "@/lib/useMe";

export default function PricesPage() {
  const { me } = useMe(OPS_ROLES);
  if (!me) return <Spinner />;
  return (
    <AppShell me={me}>
      <PriceDashboard />
    </AppShell>
  );
}
