"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { Spinner } from "@/components/ui";
import { api, ApiError, type Me } from "@/lib/api";

// Home: send the user where they belong (onboarding, buyer status, or the staff pages).
export default function Home() {
  const router = useRouter();
  useEffect(() => {
    api<Me>("/me")
      .then((m) => router.replace(m.next))
      .catch((e) => router.replace(e instanceof ApiError && e.status === 401 ? "/signin" : "/signin?error=unreachable"));
  }, [router]);
  return <Spinner />;
}
