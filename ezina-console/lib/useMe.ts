"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { api, ApiError, type Me, type Role } from "@/lib/api";

/** The signed-in user (pass `roles` as a module-level constant). Sends to /signin when signed out, and home when the role is not allowed here. */
export function useMe(roles?: Role[]) {
  const router = useRouter();
  const [me, setMe] = useState<Me | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const m = await api<Me>("/me");
      if (roles && !roles.includes(m.role)) {
        router.replace(m.next);
        return;
      }
      setMe(m);
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) router.replace("/signin");
      else setError(e instanceof Error ? e.message : "Something went wrong.");
    }
  }, [router, roles]); // callers pass a module-level constant, so `roles` is stable

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  return { me, error, reload: load };
}
