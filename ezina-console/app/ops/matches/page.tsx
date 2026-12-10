"use client";

import { AppShell } from "@/components/AppShell";
import { MatchQueue } from "@/components/ops/MatchQueue";
import { Spinner } from "@/components/ui";
import { OPS_ROLES } from "@/lib/ops";
import { useMe } from "@/lib/useMe";

export default function MatchesPage() {
  const { me } = useMe(OPS_ROLES);
  if (!me) return <Spinner />;
  return (
    <AppShell me={me}>
      <MatchQueue />
    </AppShell>
  );
}
