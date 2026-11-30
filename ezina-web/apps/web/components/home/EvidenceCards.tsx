"use client";

import { useEffect, useRef, useState, type CSSProperties, type ReactNode, type Ref } from "react";
import { cn } from "@ezina/ui";
import { verification as v, type Status, type StatusRow } from "@/content/site";
import { AlertIcon } from "../icons";

/**
 * The two example cards (opportunity → verification report) and the connector between them.
 * Static content, all in the HTML. JS only measures the desktop connector and starts the entrance when the cards
 * scroll into view (rows fade in ~70 ms apart, check marks draw, the connector draws left to right). Without JS or
 * under reduced motion everything shows in its final state; nothing is hidden unless the cards start below the fold.
 */
export function EvidenceCards() {
  const root = useRef<HTMLDivElement>(null);
  const fromRow = useRef<HTMLDivElement>(null);
  const toHead = useRef<HTMLDivElement>(null);
  const [armed, setArmed] = useState(false);
  const [running, setRunning] = useState(false);
  const [line, setLine] = useState<{
    d: string; w: number; h: number; lx: number; ly: number; x1: number; y1: number; x2: number; y2: number;
  } | null>(null);

  // Entrance on scroll into view.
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
      { threshold: 0.25 },
    );
    io.observe(el);
    return () => io.disconnect();
  }, []);

  // Desktop connector: from the right edge of the "Buyer identity" row to the left edge of the report header.
  useEffect(() => {
    const el = root.current;
    if (!el) return;
    const measure = () => {
      const a = fromRow.current;
      const b = toHead.current;
      if (!a || !b || window.innerWidth < 1024) return setLine(null);
      const box = el.getBoundingClientRect();
      const ra = a.getBoundingClientRect();
      const rb = b.getBoundingClientRect();
      const card = (b.closest("article") ?? b).getBoundingClientRect();
      const x1 = ra.right - box.left + 6;
      const y1 = ra.top + ra.height / 2 - box.top;
      const x2 = card.left - box.left - 3;
      const y2 = rb.top + rb.height / 2 - box.top;
      const mx = (x1 + x2) / 2;
      setLine({
        d: `M ${x1} ${y1} C ${mx} ${y1}, ${mx} ${y2}, ${x2} ${y2}`,
        w: box.width,
        h: box.height,
        lx: mx,
        ly: (y1 + y2) / 2,
        x1,
        y1,
        x2,
        y2,
      });
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  let n = 0; // running index for the staggered entrance
  const row = (): CSSProperties => ({ "--i": n++ }) as CSSProperties;
  const o = v.opportunity;
  const r = v.report;

  return (
    <div className={cn(armed && "ev-armed", running && "ev-run")}>
      <div
        ref={root}
        className="relative mt-6 grid items-start gap-3 sm:mt-8 lg:mt-7 lg:grid-cols-2 lg:gap-x-20 lg:gap-y-0"
      >
        {/* Card 1: example opportunity */}
        <Card label={o.label} badge={o.badge}>
          <div style={row()} className="ev-row">
            <h3 className="flex items-center gap-2 font-display text-[19px] font-bold leading-snug text-navy-deep">
              <span aria-hidden="true">{o.emoji}</span>
              {o.name}
            </h3>
            <p className="mt-0.5 text-[14px] text-muted">
              {o.facts.map((f, i) => (
                <span key={f.label}>
                  {i > 0 && <span aria-hidden="true"> · </span>}
                  <span className="sr-only">{f.label}: </span>
                  {f.value}
                </span>
              ))}
            </p>
          </div>
          <dl className="mt-3 lg:mt-2.5 divide-y divide-line border-y border-line">
            {o.rows.map((s, i) => (
              <div
                key={s.label}
                ref={i === 0 ? fromRow : undefined}
                style={row()}
                className="ev-row flex items-center justify-between gap-3 py-2 lg:py-1.5"
              >
                <dt className="text-[14.5px] text-ink">{s.label}</dt>
                <dd>
                  <Chip row={s} />
                </dd>
              </div>
            ))}
          </dl>
          <div className="mt-3 grid gap-3 sm:grid-cols-[1.12fr_1fr] sm:gap-5">
            <div>
              <h4 style={row()} className="ev-row text-[12.5px] font-bold uppercase tracking-[0.08em] text-ok">
                {o.checkedTitle}
              </h4>
              <ul className="mt-1.5 space-y-1">
                {o.checked.map((c) => (
                  <li key={c} style={row()} className="ev-row flex gap-2 text-[14px] leading-snug text-ink">
                    <Check className="mt-[3px] text-ok" />
                    {c}
                  </li>
                ))}
              </ul>
            </div>
            <div>
              <h4 style={row()} className="ev-row text-[12.5px] font-bold uppercase tracking-[0.08em] text-warn">
                {o.uncertainTitle}
              </h4>
              <ul className="mt-1.5 space-y-1">
                {o.uncertain.map((c) => (
                  <li key={c} style={row()} className="ev-row flex gap-2 text-[14px] leading-snug text-ink">
                    <AlertIcon size={15} className="mt-[2px] shrink-0 text-warn" />
                    {c}
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </Card>

        {/* Phones and tablets: a link between the stacked cards instead of the connector */}
        <p className="flex justify-center lg:hidden">
          <a
            href="#verification-report"
            className="inline-flex items-center gap-1.5 text-[14px] font-semibold text-orange-ink underline underline-offset-4"
          >
            <span aria-hidden="true">↓</span>
            {v.connector.mobile}
          </a>
        </p>

        {/* Card 2: example verification report */}
        <Card id="verification-report" label={r.label} badge={r.badge} headRef={toHead}>
          <div style={row()} className="ev-row">
            <h3 className="font-display text-[19px] font-bold leading-snug text-navy-deep">{r.name}</h3>
            <p className="mt-0.5 text-[14px] text-muted">{r.meta}</p>
          </div>
          <dl className="mt-3 lg:mt-2.5 divide-y divide-line border-y border-line">
            {r.rows.map((s) => (
              <div key={s.label} style={row()} className="ev-row flex items-center justify-between gap-3 py-2 lg:py-1.5">
                <dt className="text-[14.5px] text-ink">{s.label}</dt>
                <dd>
                  <Chip row={s} />
                </dd>
              </div>
            ))}
          </dl>
          <div style={row()} className="ev-row mt-3 flex gap-2 text-[13px] leading-snug text-muted">
            <svg aria-hidden="true" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="mt-px shrink-0">
              <circle cx="12" cy="12" r="9" />
              <path d="M12 11v5M12 8h.01" strokeLinecap="round" />
            </svg>
            <div>
              {r.notes.map((t) => (
                <p key={t}>{t}</p>
              ))}
            </div>
          </div>
        </Card>

        {/* Desktop connector (decorative: the mobile link above carries the same meaning in text) */}
        {line && (
          <div aria-hidden="true" className="pointer-events-none absolute inset-0 hidden lg:block">
            <svg width={line.w} height={line.h} className="absolute inset-0 overflow-visible">
              <path d={line.d} pathLength={1} className="ev-line" fill="none" stroke="var(--color-orange)" strokeWidth="1.75" strokeLinecap="round" />
              <circle cx={line.x1} cy={line.y1} r="3.5" fill="var(--color-orange)" className="ev-dot" />
              {/* Arrowhead: the curve always ends horizontally, so a fixed right-pointing chevron fits */}
              <path
                d={`M ${line.x2 - 6} ${line.y2 - 4.5} L ${line.x2} ${line.y2} L ${line.x2 - 6} ${line.y2 + 4.5}`}
                className="ev-head"
                fill="none"
                stroke="var(--color-orange)"
                strokeWidth="1.75"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
            <span
              className="ev-label absolute -translate-x-1/2 -translate-y-1/2 whitespace-nowrap rounded-full border border-orange/30 bg-[#f7f3ea] px-2 py-0.5 text-[11.5px] font-bold text-orange-ink"
              style={{ left: line.lx, top: line.ly }}
            >
              {v.connector.label}
            </span>
          </div>
        )}
      </div>

      <p className="mt-5 text-[14px] text-muted sm:mt-6 lg:mt-5">{v.disclaimer}</p>
    </div>
  );
}

function Card({
  id,
  label,
  badge,
  headRef,
  children,
}: {
  id?: string;
  label: string;
  badge: string;
  headRef?: Ref<HTMLDivElement>;
  children: ReactNode;
}) {
  return (
    <article
      id={id}
      className="relative scroll-mt-24 overflow-hidden rounded-2xl border border-line bg-white shadow-[0_1px_2px_rgb(12_30_52/0.06),0_8px_24px_-12px_rgb(12_30_52/0.18),0_24px_48px_-28px_rgb(12_30_52/0.22)]"
    >
      <div aria-hidden="true" className="h-1 bg-orange" />
      <div className="p-5 sm:p-6 lg:px-6 lg:py-5">
        <div ref={headRef} className="mb-3 flex lg:mb-2 items-center justify-between gap-3">
          <p className="text-[12px] font-bold uppercase tracking-[0.14em] text-orange-ink">{label}</p>
          <span className="whitespace-nowrap rounded-full border border-dashed border-[#cfc6b3] bg-cream px-2.5 py-0.5 text-[12px] font-semibold text-muted">
            {badge}
          </span>
        </div>
        {children}
      </div>
    </article>
  );
}

const chipStyles: Record<Status, string> = {
  confirmed: "bg-ok-wash text-ok",
  checked: "bg-ok-wash text-ok",
  limited: "bg-warn-wash text-warn",
  review: "bg-warn-wash text-warn",
  "not-confirmed": "bg-[#eef0f2] text-[#4a5561]",
};

/** Status chip: the word is always shown; the icon and colour only reinforce it. */
function Chip({ row }: { row: StatusRow }) {
  const s = row.status;
  return (
    <span className={cn("inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 py-1 text-[13px] font-semibold leading-none", chipStyles[s])}>
      {s === "confirmed" || s === "checked" ? (
        <Check />
      ) : s === "not-confirmed" ? (
        <svg aria-hidden="true" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round">
          <path d="M6 12h12" />
        </svg>
      ) : (
        <AlertIcon size={13} strokeWidth={2.4} />
      )}
      {row.value}
    </span>
  );
}

/** Check mark that draws itself during the entrance (stroke-dashoffset on a pathLength=1 path). */
function Check({ className }: { className?: string }) {
  return (
    <svg aria-hidden="true" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" className={cn("ev-check shrink-0", className)}>
      <path d="M5 12.5l4.5 4.5L19 7.5" pathLength={1} />
    </svg>
  );
}
