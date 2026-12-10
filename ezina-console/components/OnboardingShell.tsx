import type { ReactNode } from "react";
import { Logo } from "@/components/ui";

export function OnboardingShell({ step, title, subtitle, children }: { step: 1 | 2; title: string; subtitle: string; children: ReactNode }) {
  return (
    <main className="mx-auto max-w-2xl px-4 py-10">
      <div className="mb-8 flex items-center justify-between">
        <Logo className="h-10 w-auto" />
        <ol className="flex gap-2 text-xs font-semibold" aria-label="Progress">
          {["Buyer profile", "Business details"].map((label, i) => (
            <li
              key={label}
              aria-current={step === i + 1 ? "step" : undefined}
              className={`rounded-full px-3 py-1 ${step === i + 1 ? "bg-orange-strong text-white" : step > i + 1 ? "bg-ok-wash text-ok" : "bg-paper text-muted ring-1 ring-line"}`}
            >
              {i + 1}. {label}
            </li>
          ))}
        </ol>
      </div>
      <div className="rounded-[var(--radius-card)] border border-line bg-paper p-6 shadow-sm sm:p-8">
        <p className="text-xs font-semibold tracking-wide text-orange-ink uppercase">Step {step} of 2</p>
        <h1 className="mt-1 font-display text-2xl font-bold text-navy">{title}</h1>
        <p className="mt-1 text-sm text-muted">{subtitle}</p>
        <div className="mt-6">{children}</div>
      </div>
    </main>
  );
}
