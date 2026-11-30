"use client";

import { useCallback, useEffect, useRef, useState, type FocusEvent, type TouchEvent } from "react";
import { cn } from "@ezina/ui";
import { chatTiming, demo, type ChatMessage, type DemoCard } from "@/content/site";
import { Bubble, PhoneFrame, TypingBubble } from "../ChatPhone";
import { StepTabs } from "../StepTabs";
import { SectionHeader } from "../SectionHeader";

const steps = demo.steps;
const LAST = steps.length - 1;
const ALL: ChatMessage[] = steps.flatMap((s) => s.messages);

type Timing = { typingMs: number; gapMs: number; buttonsMs: number; tapDelayMs: number; tapHoldMs: number; advanceMs: number };
const NORMAL: Timing = chatTiming;
const QUICK: Timing = chatTiming.click;

/**
 * One phone whose chat follows the active step, sized so the whole section fits one screen.
 * - Static HTML / no JS: the whole conversation (all steps) is in the chat.
 * - With motion: starts when the section scrolls into view. Each step plays its messages on a timeline (timings in
 *   `chatTiming`, content file). Every pending timer lives in one registry and is cleared on step change, click and
 *   scroll-out, so a previous step's timers can never fire late or out of order. Auto-advance counts down only after
 *   the step's last message has appeared, shown by the active step's progress bar; it pauses while off-screen, on
 *   hover and on keyboard focus. A step click plays faster and holds that step for `chatTiming.click.advanceMs`.
 * - Reduced motion: a selected step shows all its messages at once; no typing indicator, no auto-advance.
 */
export function DemoShowcase() {
  const uid = "demo";
  const [full, setFull] = useState(true); // whole conversation (before JS takes over)
  const [step, setStep] = useState(LAST); // step shown in the chat (switches after the fade)
  const [selected, setSelected] = useState<number | null>(null); // highlighted tab (switches at once)
  const [shown, setShown] = useState(steps[LAST]!.messages.length);
  const [typing, setTyping] = useState(false);
  const [faded, setFaded] = useState(false);
  const [btnHidden, setBtnHidden] = useState(false); // quick-reply buttons of the newest message not shown yet
  const [tapped, setTapped] = useState<string | null>(null); // quick-reply button showing a tap highlight
  const [countdown, setCountdown] = useState<{ key: number; ms: number } | null>(null);
  const [inView, setInView] = useState(false);
  const [hover, setHover] = useState(false);
  const [kbFocus, setKbFocus] = useState(false);
  const [animated, setAnimated] = useState(false); // motion allowed (mirrors `motion` for rendering)

  const root = useRef<HTMLDivElement>(null);
  const chat = useRef<HTMLDivElement>(null);
  const motion = useRef(false);
  const timers = useRef(new Set<number>());
  const current = useRef<{ step: number; complete: boolean; quick: boolean }>({ step: LAST, complete: true, quick: false });
  const countKey = useRef(0);
  const touchX = useRef<number | null>(null);
  const started = useRef(false); // set by the first scroll-in or by a user choice, whichever comes first

  const clearTimers = useCallback(() => {
    timers.current.forEach((id) => window.clearTimeout(id));
    timers.current.clear();
  }, []);

  const after = useCallback((ms: number, fn: () => void) => {
    const id = window.setTimeout(() => {
      timers.current.delete(id);
      fn();
    }, ms);
    timers.current.add(id);
  }, []);

  const startCountdown = useCallback((ms: number) => {
    countKey.current += 1;
    setCountdown({ key: countKey.current, ms });
  }, []);

  /** Show a step in its final state at once (reduced motion, or when the section leaves the screen mid-step). */
  const finish = useCallback(
    (s: number) => {
      clearTimers();
      setFull(false);
      setFaded(false);
      setStep(s);
      setSelected(s);
      setShown(steps[s]!.messages.length);
      setTyping(false);
      setBtnHidden(false);
      setTapped(null);
      current.current = { ...current.current, step: s, complete: true };
    },
    [clearTimers],
  );

  const play = useCallback(
    (s: number, quick: boolean) => {
      clearTimers();
      setCountdown(null);
      current.current = { step: s, complete: false, quick };
      setSelected(s);
      if (!motion.current) {
        finish(s);
        return;
      }
      const T = quick ? QUICK : NORMAL;
      const msgs: ChatMessage[] = steps[s]!.messages;
      setFaded(true);
      after(chatTiming.stepFadeMs, () => {
        setFull(false);
        setStep(s);
        setShown(0);
        setTyping(false);
        setBtnHidden(false);
        setTapped(null);
        setFaded(false);

        // Timeline: t = time since the step became visible.
        let t = chatTiming.firstMessageMs;
        let gap = 0;
        msgs.forEach((m, i) => {
          if (i > 0) {
            t += gap;
            if (m.from === "ezina") {
              after(t, () => setTyping(true));
              t += T.typingMs; // the first message of a step never waits for a typing indicator
            }
          }
          const hasButtons = !!m.buttons?.length;
          after(t, () => {
            setTyping(false);
            setTapped(null);
            setBtnHidden(hasButtons);
            setShown(i + 1);
          });
          gap = T.gapMs;
          if (hasButtons) {
            t += T.buttonsMs;
            after(t, () => setBtnHidden(false));
            if (m.tap) {
              t += T.tapDelayMs;
              const tap = m.tap;
              after(t, () => setTapped(tap));
              gap = T.tapHoldMs;
            }
          }
        });
        after(t, () => {
          current.current.complete = true;
          startCountdown(T.advanceMs);
        });
      });
    },
    [after, clearTimers, finish, startCountdown],
  );

  // Start when scrolled into view; clear timers and pause when it leaves. Also hides the floating mobile WhatsApp
  // shortcut while the demo fills the screen (it would cover the step tabs).
  useEffect(() => {
    const el = root.current;
    motion.current = !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    setAnimated(motion.current);
    if (!el || !("IntersectionObserver" in window)) return;
    const html = document.documentElement;

    const fab = new IntersectionObserver(
      ([entry]) => {
        if (entry?.isIntersecting) html.dataset.demoInView = "";
        else delete html.dataset.demoInView;
      },
      { threshold: 0.6 },
    );
    fab.observe(el);

    const io = new IntersectionObserver(
      ([entry]) => {
        const visible = !!entry?.isIntersecting;
        setInView(visible);
        if (!motion.current) return;
        if (visible && !started.current) {
          started.current = true;
          play(0, false);
        } else if (!visible && started.current && !current.current.complete) {
          // Leaving mid-step: drop the pending timers and show the step's final state. Its countdown starts but
          // stays paused (off-screen) until the section is back in view.
          const { step: s, quick } = current.current;
          finish(s);
          startCountdown((quick ? QUICK : NORMAL).advanceMs);
        }
      },
      { threshold: 0.35 },
    );
    io.observe(el);

    return () => {
      io.disconnect();
      fab.disconnect();
      delete html.dataset.demoInView;
      clearTimers();
    };
  }, [clearTimers, finish, play, startCountdown]);

  // New step: start its conversation at the top (scrolls the chat box only, never the page).
  useEffect(() => {
    if (chat.current) chat.current.scrollTop = 0;
  }, [step, full]);

  // While a step plays, keep the newest message in view with a smooth scroll of the chat box.
  useEffect(() => {
    const el = chat.current;
    if (!el || full || !motion.current || shown === 0) return;
    el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
  }, [shown, typing, btnHidden, full]);

  // A user's choice (click, arrow keys, swipe): play that step quickly and hold it before auto-advance resumes.
  const select = (s: number) => {
    started.current = true;
    if (!motion.current) return finish(s);
    if (!full && s === current.current.step && current.current.complete) {
      startCountdown(QUICK.advanceMs); // same step, already shown: just restart the hold
      return;
    }
    play(s, true);
  };

  const onTouchEnd = (e: TouchEvent) => {
    const start = touchX.current;
    touchX.current = null;
    if (start === null) return;
    const dx = (e.changedTouches[0]?.clientX ?? start) - start;
    if (Math.abs(dx) < 45) return;
    const at = selected ?? 0;
    select(dx < 0 ? Math.min(LAST, at + 1) : Math.max(0, at - 1));
  };

  // Pause on keyboard focus only (a mouse click also focuses the tab, and is handled by the click hold instead).
  const onFocus = (e: FocusEvent) => {
    if ((e.target as HTMLElement).matches?.(":focus-visible")) setKbFocus(true);
  };
  const onBlur = (e: FocusEvent) => {
    if (!root.current?.contains(e.relatedTarget as Node | null)) setKbFocus(false);
  };

  const visible: ChatMessage[] = full ? ALL : steps[step]!.messages.slice(0, shown);
  const cardOn = (c: DemoCard) => !full && !faded && c.step === step && shown >= 1;
  const progress =
    countdown && animated && !full
      ? {
          runKey: countdown.key,
          durationMs: countdown.ms,
          paused: !inView || hover || kbFocus,
          onDone: () => play(current.current.step === LAST ? 0 : current.current.step + 1, false),
        }
      : null;

  return (
    <div
      ref={root}
      onMouseEnter={() => setHover(true)}
      onMouseLeave={() => setHover(false)}
      onFocus={onFocus}
      onBlur={onBlur}
      className="grid w-full items-center gap-x-16 gap-y-3 [grid-template-areas:'head'_'phone'_'steps'] sm:gap-y-6 lg:grid-cols-[0.95fr_1.05fr] lg:grid-rows-[auto_auto] lg:gap-y-7 lg:[grid-template-areas:'head_phone'_'steps_phone']"
    >
      {/* Heading (compact: the intro is hidden on very small phones so everything fits one screen) */}
      <SectionHeader
        id={`${uid}-heading`}
        size="compact"
        eyebrow={demo.eyebrow}
        title={demo.heading}
        subtitle={demo.intro}
        className="[grid-area:head] lg:self-end"
      />

      {/* Steps (shared StepTabs): dots + active title on small phones, tabs from sm, a compact list from lg */}
      <StepTabs
        steps={steps}
        active={selected}
        onSelect={select}
        idPrefix={uid}
        panelId={`${uid}-chat`}
        label={demo.stepsLabel}
        className="[grid-area:steps] lg:self-start"
        progress={progress}
      />

      {/* Phone with backdrop and floating cards */}
      <div className="relative flex flex-col items-center [grid-area:phone]">
        <div aria-hidden="true" className="demo-dots pointer-events-none absolute -inset-x-16 -inset-y-6" />
        <div
          aria-hidden="true"
          className="pointer-events-none absolute left-1/2 top-1/2 h-[380px] w-[380px] -translate-x-1/2 -translate-y-1/2 rounded-full opacity-70 blur-3xl [background:radial-gradient(circle_at_35%_35%,rgb(252_74_26/0.55),transparent_60%),radial-gradient(circle_at_70%_70%,rgb(30_122_70/0.40),transparent_60%)] sm:h-[480px] sm:w-[480px]"
        />

        <div className="relative" onTouchStart={(e) => (touchX.current = e.touches[0]?.clientX ?? null)} onTouchEnd={onTouchEnd}>
          <PhoneFrame>
            <div
              ref={chat}
              id={`${uid}-chat`}
              role="tabpanel"
              tabIndex={0}
              aria-labelledby={full ? undefined : `${uid}-tab-${step}`}
              aria-label={full ? demo.label : undefined}
              className={cn(
                "chat-scroll absolute inset-0 overflow-y-auto overflow-x-hidden transition-opacity duration-150 focus-visible:outline-offset-[-3px]",
                faded && "opacity-0",
              )}
            >
              <ol aria-live="polite" aria-label={demo.label} className="flex flex-col px-2 pb-2 pt-2">
                {visible.map((m, i) => {
                  const prev = visible[i - 1];
                  const newest = i === visible.length - 1;
                  return (
                    <Bubble
                      key={`${full ? "all" : step}-${i}`}
                      m={m}
                      first={!prev || prev.from !== m.from}
                      hideButtons={newest && btnHidden}
                      tapped={newest ? tapped : null}
                      className={full ? undefined : "demo-pop"}
                    />
                  );
                })}
                {typing && <TypingBubble className="demo-pop" />}
              </ol>
            </div>
          </PhoneFrame>

          {/*
            Floating cards: only the active step's, stacked in two slots to the RIGHT of the phone (outside it, so they
            never cover the chat; the step list is on the left on desktop). Shown only where there is room beside the
            phone: tablets (md, phone centred) and wide desktops (xl). Hidden on phones and at lg widths below 1280px.
          */}
          <div aria-hidden="true" className="pointer-events-none absolute left-full top-[14%] ml-3 hidden w-[180px] md:block lg:hidden xl:block">
            {demo.cards.map((c) => (
              <FloatingCard key={c.title} card={c} on={cardOn(c)} />
            ))}
          </div>
        </div>

        <p className="relative mt-2 text-[12px] font-medium text-muted sm:mt-3 lg:text-[13px]">{demo.label}</p>
        <p className="relative mt-1 max-w-[40ch] text-center text-[12px] leading-snug text-muted lg:max-w-[46ch] lg:text-[13px]">
          {demo.buyersLine}
        </p>
      </div>
    </div>
  );
}

function FloatingCard({ card, on }: { card: DemoCard; on: boolean }) {
  const icon =
    card.icon === "check" ? (
      <span className="grid h-7 w-7 place-items-center rounded-full bg-ok-wash text-ok">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round">
          <path d="M5 12.5l4.5 4.5L19 7.5" />
        </svg>
      </span>
    ) : card.icon === "price" ? (
      <span className="grid h-7 w-7 place-items-center rounded-full bg-orange-wash text-orange-ink">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinejoin="round">
          <path d="M3 12V4h8l10 10-8 8z" />
          <circle cx="7.5" cy="8.5" r="1.5" fill="currentColor" />
        </svg>
      </span>
    ) : card.icon === "search" ? (
      <span className="grid h-7 w-7 place-items-center rounded-full bg-[#e3f1fb] text-[#1565c0]">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round">
          <circle cx="10.5" cy="10.5" r="6.5" />
          <path d="M15.5 15.5L21 21" />
        </svg>
      </span>
    ) : card.icon === "pin" ? (
      <span className="grid h-7 w-7 place-items-center rounded-full bg-[#fde8e4] text-[#c0392b]">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M12 21s-6.5-5.8-6.5-11a6.5 6.5 0 0 1 13 0c0 5.2-6.5 11-6.5 11z" />
          <circle cx="12" cy="10" r="2.3" />
        </svg>
      </span>
    ) : (
      <span className="grid h-7 w-7 place-items-center rounded-full bg-warn-wash text-warn">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M12 3.5L2.5 20h19z" />
          <path d="M12 10v4.5M12 17.5v.01" />
        </svg>
      </span>
    );

  return (
    <div
      className={cn(
        "absolute inset-x-0 transition-[opacity,transform] duration-300 ease-out",
        card.slot === 0 ? "top-0" : "top-[88px]",
        on ? "translate-y-0 opacity-100" : "translate-y-2 opacity-0",
      )}
    >
      <div
        className={cn(
          "demo-float flex items-start gap-2.5 rounded-[12px] border border-white/70 bg-white/90 p-2.5 shadow-[0_16px_36px_-16px_rgb(12_30_52/0.4)] backdrop-blur-md",
          card.slot === 1 && "[animation-delay:-3s]",
        )}
      >
        <span className="shrink-0">{icon}</span>
        <span className="min-w-0">
          <span className="block text-[13px] font-bold leading-tight text-navy-deep">{card.title}</span>
          <span className="mt-0.5 block text-[12px] leading-snug text-muted">{card.body}</span>
        </span>
      </div>
    </div>
  );
}
