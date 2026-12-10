"use client";

import Link from "next/link";
import { useId, useState, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode } from "react";
import { STATUS_LABEL, type BuyerStatus } from "@/lib/api";

export function Logo({ className = "h-10 w-auto" }: { className?: string }) {
  return (
    <Link href="/" aria-label="Ezina home" className="inline-flex">
      <img src="/logo.webp" alt="Ezina" width={159} height={128} className={className} />
    </Link>
  );
}

type Variant = "primary" | "secondary" | "ghost" | "danger";
const VARIANTS: Record<Variant, string> = {
  primary: "bg-orange-strong text-white hover:bg-orange-stronger",
  secondary: "border border-line bg-paper text-ink hover:bg-cream",
  ghost: "text-orange-ink hover:underline",
  danger: "bg-bad text-white hover:opacity-90",
};

export function Button({
  variant = "primary",
  loading,
  className = "",
  children,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; loading?: boolean }) {
  return (
    <button
      {...rest}
      disabled={rest.disabled || loading}
      className={`inline-flex items-center justify-center gap-2 rounded-[var(--radius-btn)] px-4 py-2.5 text-sm font-semibold transition disabled:cursor-not-allowed disabled:opacity-60 ${VARIANTS[variant]} ${className}`}
    >
      {loading && <span className="size-4 animate-spin rounded-full border-2 border-current border-t-transparent" aria-hidden />}
      {children}
    </button>
  );
}

export function Field({
  label,
  error,
  hint,
  optional,
  ...input
}: InputHTMLAttributes<HTMLInputElement> & { label: string; error?: string; hint?: string; optional?: boolean }) {
  const id = useId();
  return (
    <div className="space-y-1">
      <label htmlFor={id} className="block text-sm font-medium text-ink">
        {label} {optional && <span className="font-normal text-muted">(optional)</span>}
      </label>
      <input
        id={id}
        {...input}
        aria-invalid={!!error}
        aria-describedby={error || hint ? `${id}-msg` : undefined}
        className={`w-full rounded-[var(--radius-btn)] border bg-paper px-3 py-2.5 text-sm text-ink placeholder:text-muted/70 ${error ? "border-bad" : "border-line"}`}
      />
      {(error || hint) && (
        <p id={`${id}-msg`} className={`text-xs ${error ? "text-bad" : "text-muted"}`}>
          {error || hint}
        </p>
      )}
    </div>
  );
}

export function PasswordField(props: InputHTMLAttributes<HTMLInputElement> & { label: string; error?: string; hint?: string }) {
  const [show, setShow] = useState(false);
  return (
    <div className="relative">
      <Field {...props} type={show ? "text" : "password"} />
      <button
        type="button"
        onClick={() => setShow((s) => !s)}
        className="absolute top-7 right-2 rounded px-2 py-1.5 text-xs font-medium text-muted hover:text-ink"
        aria-label={show ? "Hide password" : "Show password"}
      >
        {show ? "Hide" : "Show"}
      </button>
    </div>
  );
}

export function TextArea({ label, error, optional, ...rest }: React.TextareaHTMLAttributes<HTMLTextAreaElement> & { label: string; error?: string; optional?: boolean }) {
  const id = useId();
  return (
    <div className="space-y-1">
      <label htmlFor={id} className="block text-sm font-medium text-ink">
        {label} {optional && <span className="font-normal text-muted">(optional)</span>}
      </label>
      <textarea id={id} {...rest} aria-invalid={!!error} className={`w-full rounded-[var(--radius-btn)] border bg-paper px-3 py-2.5 text-sm ${error ? "border-bad" : "border-line"}`} />
      {error && <p className="text-xs text-bad">{error}</p>}
    </div>
  );
}

export function Alert({ tone = "info", children }: { tone?: "info" | "ok" | "warn" | "bad"; children: ReactNode }) {
  const cls = { info: "bg-orange-wash text-ink border-orange/30", ok: "bg-ok-wash text-ok border-ok/30", warn: "bg-warn-wash text-warn border-warn/30", bad: "bg-bad-wash text-bad border-bad/30" }[tone];
  return (
    <div role={tone === "bad" ? "alert" : "status"} className={`rounded-[var(--radius-btn)] border px-3 py-2.5 text-sm ${cls}`}>
      {children}
    </div>
  );
}

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <div className={`rounded-[var(--radius-card)] border border-line bg-paper p-6 shadow-sm ${className}`}>{children}</div>;
}

const BADGE: Record<BuyerStatus, string> = {
  profile: "bg-cream text-muted border-line",
  business: "bg-cream text-muted border-line",
  submitted: "bg-orange-wash text-orange-ink border-orange/30",
  verification_pending: "bg-warn-wash text-warn border-warn/30",
  needs_information: "bg-warn-wash text-warn border-warn/30",
  verified: "bg-ok-wash text-ok border-ok/30",
  rejected: "bg-bad-wash text-bad border-bad/30",
  suspended: "bg-bad-wash text-bad border-bad/30",
};

export function StatusBadge({ status }: { status: BuyerStatus }) {
  return <span className={`inline-flex rounded-full border px-2.5 py-0.5 text-xs font-semibold ${BADGE[status]}`}>{STATUS_LABEL[status]}</span>;
}

export function Spinner({ label = "Loading…" }: { label?: string }) {
  return (
    <div className="flex items-center justify-center gap-2 py-16 text-sm text-muted" role="status">
      <span className="size-4 animate-spin rounded-full border-2 border-muted border-t-transparent" aria-hidden />
      {label}
    </div>
  );
}

export function GoogleButton({ href, disabled, children }: { href: string; disabled?: boolean; children: ReactNode }) {
  const cls = "flex w-full items-center justify-center gap-3 rounded-[var(--radius-btn)] border border-line bg-paper px-4 py-2.5 text-sm font-semibold text-ink transition hover:bg-cream";
  const icon = (
    <svg width="18" height="18" viewBox="0 0 48 48" aria-hidden>
      <path fill="#FFC107" d="M43.6 20.5H42V20H24v8h11.3C33.7 32.7 29.2 36 24 36c-6.6 0-12-5.4-12-12s5.4-12 12-12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 12.9 4 4 12.9 4 24s8.9 20 20 20 20-8.9 20-20c0-1.3-.1-2.4-.4-3.5z" />
      <path fill="#FF3D00" d="m6.3 14.7 6.6 4.8C14.7 15.1 19 12 24 12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 16.3 4 9.7 8.3 6.3 14.7z" />
      <path fill="#4CAF50" d="M24 44c5.2 0 9.9-2 13.4-5.2l-6.2-5.2C29.2 35.1 26.7 36 24 36c-5.2 0-9.6-3.3-11.3-8l-6.5 5C9.5 39.6 16.2 44 24 44z" />
      <path fill="#1976D2" d="M43.6 20.5H42V20H24v8h11.3c-.8 2.2-2.2 4.2-4.1 5.6l6.2 5.2C37 39.2 44 34 44 24c0-1.3-.1-2.4-.4-3.5z" />
    </svg>
  );
  if (disabled) {
    return (
      <button type="button" disabled className={`${cls} cursor-not-allowed opacity-60`}>
        {icon}
        {children}
      </button>
    );
  }
  // a full page navigation: ezina-core redirects to Google and back
  return (
    <a href={href} className={cls}>
      {icon}
      {children}
    </a>
  );
}

export function Divider({ children }: { children: ReactNode }) {
  return (
    <div className="flex items-center gap-3 text-xs text-muted">
      <span className="h-px flex-1 bg-line" />
      {children}
      <span className="h-px flex-1 bg-line" />
    </div>
  );
}
