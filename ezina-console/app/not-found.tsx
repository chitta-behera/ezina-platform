import Link from "next/link";
import { AuthShell } from "@/components/AuthShell";

export default function NotFound() {
  return (
    <AuthShell title="Page not found">
      <Link href="/" className="font-semibold text-orange-ink hover:underline">
        Go to the console
      </Link>
    </AuthShell>
  );
}
