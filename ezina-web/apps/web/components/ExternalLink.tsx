import type { AnchorHTMLAttributes, ReactNode } from "react";
import { a11y } from "@/content/site";

type Props = AnchorHTMLAttributes<HTMLAnchorElement> & {
  href: string;
  /** false renders a plain same-tab link (for content-driven links that may be internal). Default true. */
  external?: boolean;
  children: ReactNode;
};

/**
 * Every link that leaves the site (WhatsApp, LinkedIn, X): opens in a new tab with rel="noopener noreferrer" and
 * tells screen-reader users so ("(opens in a new tab)", added to aria-label when the link has one).
 */
export function ExternalLink({ external = true, children, "aria-label": ariaLabel, ...rest }: Props) {
  if (!external) {
    return (
      <a aria-label={ariaLabel} {...rest}>
        {children}
      </a>
    );
  }
  return (
    <a
      {...rest}
      target="_blank"
      rel="noopener noreferrer"
      aria-label={ariaLabel ? `${ariaLabel} ${a11y.newTab}` : undefined}
    >
      {children}
      {!ariaLabel && <span className="sr-only"> {a11y.newTab}</span>}
    </a>
  );
}
