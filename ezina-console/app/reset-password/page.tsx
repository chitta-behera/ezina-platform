import { Suspense } from "react";
import { NewPasswordForm } from "@/components/NewPasswordForm";

export default function ResetPasswordPage() {
  return (
    <Suspense>
      <NewPasswordForm title="Choose a new password" subtitle="You'll be signed out on your other devices." cta="Save password" />
    </Suspense>
  );
}
