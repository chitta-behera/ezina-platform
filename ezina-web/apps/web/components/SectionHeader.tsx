import type { ReactNode } from "react";
import { cn } from "@ezina/ui";

type Props = {
  eyebrow?: string;
  title: string;
  subtitle?: string;
  /** id of the <h2>, for the section's aria-labelledby. */
  id?: string;
  /** Left by default. Centre only for sections designed that way. */
  align?: "left" | "center";
  /**
   * "compact": for the one-screen stepper sections (WhatsApp demo; also the unused StoryShowcase): a larger
   * heading on desktop, tighter spacing on phones, and the subtitle hidden on phones so everything fits one screen.
   */
  size?: "default" | "compact";
  onDark?: boolean;
  /** Small element shown next to the eyebrow (e.g. the "Illustrative example" badge). */
  badge?: ReactNode;
  className?: string;
};

/** Shared header for every home-page section: eyebrow → H2 → optional subtitle. Same typography everywhere. */
export function SectionHeader({
  eyebrow,
  title,
  subtitle,
  id,
  align = "left",
  size = "default",
  onDark,
  badge,
  className,
}: Props) {
  const compact = size === "compact";
  const eyebrowEl = eyebrow && (
    <p className={cn("text-[13px] font-bold uppercase tracking-[0.16em]", onDark ? "text-orange-soft" : "text-orange-ink")}>
      {eyebrow}
    </p>
  );

  return (
    <div className={cn(compact ? "max-w-xl" : "max-w-3xl", align === "center" && "mx-auto text-center", className)}>
      {eyebrowEl && (
        <div
          className={cn(
            "flex flex-wrap items-center gap-x-3 gap-y-1.5",
            align === "center" && "justify-center",
            compact ? "mb-1.5 sm:mb-2.5" : "mb-3",
          )}
        >
          {eyebrowEl}
          {badge}
        </div>
      )}
      <h2
        id={id}
        className={cn(
          "font-display font-bold tracking-[-0.02em]",
          compact ? "text-[24px] leading-[1.12] sm:text-[32px] lg:text-[38px]" : "text-[28px] leading-[1.15] sm:text-4xl",
          onDark ? "text-white" : "text-navy-deep",
        )}
      >
        {title}
      </h2>
      {subtitle && (
        <p
          className={cn(
            onDark ? "text-[#c3cedb]" : "text-muted",
            compact ? "mt-3 hidden text-[15px] leading-relaxed sm:block lg:text-[16.5px]" : "mt-4 text-[17px] sm:text-lg",
          )}
        >
          {subtitle}
        </p>
      )}
    </div>
  );
}
