"use client";

import { useEffect, useState } from "react";
import { cn } from "@ezina/ui";
import { nav } from "@/content/site";

/** "/#faq" → "faq" */
const idOf = (href: string) => href.split("#")[1] ?? "";

/**
 * Scroll-spy: the nav section that crosses a band just below the sticky header (72px bar + 1px border) is active.
 * Nothing is active while the hero (or a section that isn't in the nav) is in that band, or on other pages.
 */
function useActiveSection() {
  const [active, setActive] = useState<string | null>(null);

  useEffect(() => {
    if (!("IntersectionObserver" in window)) return;
    const ids = nav.map((n) => idOf(n.href));
    const sections = ids.map((id) => document.getElementById(id)).filter((el): el is HTMLElement => !!el);
    if (!sections.length) return;
    const inBand = new Set<string>();
    const io = new IntersectionObserver(
      (entries) => {
        for (const e of entries) {
          if (e.isIntersecting) inBand.add(e.target.id);
          else inBand.delete(e.target.id);
        }
        setActive(ids.find((id) => inBand.has(id)) ?? null);
      },
      // A band from just under the header to 35% down the screen.
      { rootMargin: "-74px 0px -65% 0px" },
    );
    sections.forEach((s) => io.observe(s));
    return () => io.disconnect();
  }, []);

  return active;
}

/** Header nav links (desktop row or mobile menu list) with the active section highlighted. */
export function NavLinks({ variant }: { variant: "desktop" | "mobile" }) {
  const active = useActiveSection();
  return (
    <>
      {nav.map((item) => {
        const on = active === idOf(item.href);
        return (
          <li key={item.href}>
            <a
              href={item.href}
              aria-current={on ? "location" : undefined}
              className={cn(
                "transition-colors",
                variant === "desktop"
                  ? "decoration-orange decoration-[1.5px] underline-offset-[6px] hover:underline"
                  : "block border-b border-line py-3 text-[17px] font-medium decoration-[1.5px] underline-offset-[6px]",
                on ? "text-orange-ink underline decoration-orange" : "text-navy no-underline",
              )}
            >
              {item.label}
            </a>
          </li>
        );
      })}
    </>
  );
}
