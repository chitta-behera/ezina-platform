"use client";

import { useCallback, useEffect, useRef, useState, type CSSProperties, type KeyboardEvent } from "react";
import { cn } from "@ezina/ui";
import type { Journey } from "@/content/site";
import { journeyIcons } from "../icons";
import { ExternalLink } from "../ExternalLink";

type Id = Journey["id"];

/** Reads a tab from `#how-it-works?tab=farmers` or `?tab=farmers#how-it-works`. */
function tabFromUrl(ids: Id[]): Id | null {
  const { hash, search } = window.location;
  if (!hash.startsWith("#how-it-works")) return null;
  const query = hash.includes("?") ? hash.slice(hash.indexOf("?")) : search;
  const tab = new URLSearchParams(query).get("tab");
  return ids.find((id) => id === tab) ?? null;
}

/**
 * Segmented toggle + 4-step timeline for each journey. Both journeys are in the static HTML (the inactive panel is
 * `hidden`), so no-JS visitors and search engines see everything.
 * Animation (CSS in globals.css, `hw-*`): when the section scrolls into view, and again on every tab change, the steps
 * fade up ~80 ms apart and the connector line fills step by step. Under reduced motion nothing animates and the final
 * state shows. Steps are only hidden before their entrance when JS runs and the section starts below the fold.
 */
export function JourneyTabs({ journeys, label }: { journeys: Journey[]; label: string }) {
  const [active, setActive] = useState<Id>(journeys[0]!.id);
  const [runKey, setRunKey] = useState(0);
  const [armed, setArmed] = useState(false);
  const [running, setRunning] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const tabs = useRef<Array<HTMLButtonElement | null>>([]);

  const select = useCallback((id: Id) => {
    setActive((cur) => {
      if (cur !== id) setRunKey((k) => k + 1);
      return id;
    });
  }, []);

  // Entrance when the section scrolls into view.
  useEffect(() => {
    const el = root.current;
    if (!el || !("IntersectionObserver" in window)) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    if (el.getBoundingClientRect().top > window.innerHeight * 0.85) setArmed(true);
    const io = new IntersectionObserver(
      ([entry]) => {
        if (!entry?.isIntersecting) return;
        setRunning(true);
        io.disconnect();
      },
      { threshold: 0.3 },
    );
    io.observe(el);
    return () => io.disconnect();
  }, []);

  // Deep links: /#how-it-works?tab=farmers opens that tab and scrolls to the section (the browser can't, because
  // that hash isn't a plain id).
  useEffect(() => {
    const ids = journeys.map((j) => j.id);
    const apply = () => {
      const tab = tabFromUrl(ids);
      if (!tab) return;
      select(tab);
      if (window.location.hash.includes("?")) {
        requestAnimationFrame(() => document.getElementById("how-it-works")?.scrollIntoView());
      }
    };
    apply();
    window.addEventListener("hashchange", apply);
    return () => window.removeEventListener("hashchange", apply);
  }, [journeys, select]);

  const activeIndex = journeys.findIndex((j) => j.id === active);

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const last = journeys.length - 1;
    const map: Record<string, number> = { ArrowRight: activeIndex + 1, ArrowLeft: activeIndex - 1, Home: 0, End: last };
    if (!(e.key in map)) return;
    e.preventDefault();
    const next = (map[e.key]! + journeys.length) % journeys.length;
    select(journeys[next]!.id);
    tabs.current[next]?.focus();
  };

  return (
    <div ref={root} className={cn("mt-6 sm:mt-7", armed && "hw-armed", running && "hw-run")}>
      {/* Segmented toggle with a sliding indicator */}
      <div className="flex">
        <div
          role="tablist"
          aria-label={label}
          onKeyDown={onKeyDown}
          className="relative grid grid-cols-2 rounded-full border border-line bg-cream p-1"
        >
          <span
            aria-hidden="true"
            className="absolute inset-y-1 left-1 w-[calc(50%-4px)] rounded-full bg-orange-strong shadow-[0_6px_16px_-8px_rgb(212_55_12/0.7)] transition-transform duration-300 ease-[cubic-bezier(0.3,0.8,0.3,1)]"
            style={{ transform: `translateX(${activeIndex * 100}%)` }}
          />
          {journeys.map((j, i) => {
            const on = j.id === active;
            return (
              <button
                key={j.id}
                ref={(el) => {
                  tabs.current[i] = el;
                }}
                id={`hw-tab-${j.id}`}
                type="button"
                role="tab"
                aria-selected={on}
                aria-controls={`hw-panel-${j.id}`}
                tabIndex={on ? 0 : -1}
                onClick={() => select(j.id)}
                className={cn(
                  "relative z-10 min-h-11 whitespace-nowrap rounded-full px-5 text-[15px] font-semibold transition-colors duration-300 sm:px-7",
                  on ? "text-white" : "text-navy hover:text-orange-ink",
                )}
              >
                {j.label}
              </button>
            );
          })}
        </div>
      </div>

      {journeys.map((j) => {
        const on = j.id === active;
        return (
          <div
            key={j.id}
            id={`hw-panel-${j.id}`}
            role="tabpanel"
            aria-labelledby={`hw-tab-${j.id}`}
            hidden={!on}
            className="mt-9 sm:mt-10"
          >
            {/* key: remount on every tab change so the CSS entrance replays */}
            <ol
              key={on ? runKey : "idle"}
              className="grid gap-6 sm:grid-cols-2 sm:gap-x-8 sm:gap-y-9 lg:grid-cols-4 lg:gap-x-6"
            >
              {j.steps.map((s, i) => {
                const Icon = journeyIcons[s.icon];
                const last = i === j.steps.length - 1;
                return (
                  <li key={s.title} style={{ "--i": i } as CSSProperties} className="hw-step group relative flex gap-4 sm:block">
                    {/* Connector to the next step: vertical on phones, horizontal from sm (none across the 2×2 wrap) */}
                    {!last && (
                      <span
                        aria-hidden="true"
                        className={cn(
                          "absolute bottom-[-18px] left-[23px] top-[54px] w-0.5 overflow-hidden rounded-full bg-line",
                          "sm:bottom-auto sm:left-[68px] sm:right-[-20px] sm:top-[27px] sm:h-0.5 sm:w-auto lg:right-[-12px]",
                          i === 1 && "sm:hidden lg:block",
                        )}
                      >
                        <span className="hw-fill block h-full w-full rounded-full bg-orange" />
                      </span>
                    )}
                    <span className="hw-dot relative grid h-12 w-12 shrink-0 place-items-center rounded-full border-2 border-orange/30 bg-orange-wash text-orange-ink transition-colors duration-200 group-hover:border-orange-strong group-hover:bg-orange-strong group-hover:text-white sm:h-14 sm:w-14">
                      <Icon size={22} />
                      <span className="absolute -right-1 -top-1 grid h-5 w-5 place-items-center rounded-full bg-navy text-[11px] font-bold leading-none text-white ring-2 ring-paper">
                        <span className="sr-only">Step </span>
                        {i + 1}
                      </span>
                    </span>
                    <span className="block pt-1 sm:pt-0">
                      <span className="block font-display text-[17px] font-bold leading-snug text-navy-deep sm:mt-4">
                        {s.title}
                      </span>
                      <span className="mt-1 block text-[15px] leading-snug text-muted">{s.body}</span>
                    </span>
                  </li>
                );
              })}
            </ol>

            <p className="hw-note mt-8 text-[15px] text-muted sm:mt-9">
              {j.note.text && <>{j.note.text} </>}
              <ExternalLink
                external={j.note.link.external ?? false}
                href={j.note.link.href}
                className="font-semibold text-orange-ink underline underline-offset-4 hover:text-orange-stronger"
              >
                {j.note.link.label}
              </ExternalLink>
            </p>
          </div>
        );
      })}
    </div>
  );
}
