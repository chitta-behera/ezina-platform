"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";

export function useAuthConfig() {
  const [cfg, setCfg] = useState<{ google_enabled: boolean } | null>(null);
  useEffect(() => {
    api<{ google_enabled: boolean }>("/auth/config")
      .then(setCfg)
      .catch(() => setCfg({ google_enabled: false }));
  }, []);
  return cfg;
}
