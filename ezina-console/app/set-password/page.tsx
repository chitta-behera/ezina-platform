import { Suspense } from "react";
import { NewPasswordForm } from "@/components/NewPasswordForm";

export default function SetPasswordPage() {
  return (
    <Suspense>
      <NewPasswordForm title="Set your password" subtitle="Welcome to the Ezina operations team." cta="Set password and sign in" />
    </Suspense>
  );
}
