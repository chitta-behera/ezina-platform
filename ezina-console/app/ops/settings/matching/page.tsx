"use client";

import { AppShell } from "@/components/AppShell";
import { MatchingSettings } from "@/components/ops/MatchingSettings";
import { Spinner } from "@/components/ui";
import { OPS_ROLES } from "@/lib/ops";
import { useMe } from "@/lib/useMe";

export default function MatchingSettingsPage() {
  const { me } = useMe(OPS_ROLES);
  if (!me) return <Spinner />;
  return (
    <AppShell me={me}>
      <MatchingSettings isAdmin={me.role === "admin"} />
    </AppShell>
  );
}
