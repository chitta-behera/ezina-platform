"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import type { ReactNode } from "react";
import { ToastProvider } from "@/components/ops/Toast";
import { Logo } from "@/components/ui";
import { api, type Me } from "@/lib/api";

export function AppShell({ me, children }: { me: Me; children: ReactNode }) {
  const router = useRouter();
  const path = usePathname();
  const nav =
    me.role === "buyer"
      ? [{ href: "/buyer", label: "Dashboard" }]
      : [
          { href: "/ops/farmers", label: "Farmers" },
          { href: "/ops/crops", label: "Crops" },
          { href: "/ops/buying-requests", label: "Buying requests" },
          { href: "/ops/matches", label: "Matches" },
          { href: "/ops/prices", label: "Prices" },
          { href: "/ops/settings/matching", label: "Settings" },
          { href: "/staff/buyers", label: "Buyers" },
          ...(me.role === "admin" ? [{ href: "/staff/users", label: "Users" }] : []),
        ];

  async function signOut() {
    try {
      await api("/auth/signout", { method: "POST" });
    } finally {
      router.replace("/signin");
    }
  }

  return (
    <div className="min-h-dvh">
      <header className="border-b border-line bg-paper">
        <div className="mx-auto flex max-w-6xl items-center gap-6 px-4 py-3">
          <Logo className="h-9 w-auto" />
          <nav className="flex gap-1" aria-label="Main">
            {nav.map((n) => (
              <Link
                key={n.href}
                href={n.href}
                aria-current={path.startsWith(n.href) ? "page" : undefined}
                className={`rounded-md px-3 py-1.5 text-sm font-medium ${path.startsWith(n.href) ? "bg-orange-wash text-orange-ink" : "text-muted hover:text-ink"}`}
              >
                {n.label}
              </Link>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-3 text-sm">
            <span className="hidden text-muted sm:inline">
              {me.first_name} {me.last_name} · <span className="capitalize">{me.role === "operation" ? "Operations" : me.role}</span>
            </span>
            <button onClick={signOut} className="rounded-md px-3 py-1.5 font-medium text-orange-ink hover:bg-orange-wash">
              Sign out
            </button>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-4 py-8">
        <ToastProvider>{children}</ToastProvider>
      </main>
    </div>
  );
}
