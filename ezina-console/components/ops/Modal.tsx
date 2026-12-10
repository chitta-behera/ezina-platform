"use client";

import { useEffect, useId, useRef, type ReactNode } from "react";

/** A modal dialog: Escape or the backdrop closes it, focus moves into it and back when it closes. */
export function Modal({ title, onClose, children, wide = false }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const id = useId();
  const box = useRef<HTMLDivElement>(null);
  const close = useRef(onClose);
  useEffect(() => {
    close.current = onClose;
  });
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    const first = box.current?.querySelector<HTMLElement>("textarea, input, button:not([data-close])");
    first?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && close.current();
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      before?.focus?.();
    };
  }, []); // once, when the dialog opens: re-renders must not move the focus
  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-navy/50 p-4" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div ref={box} role="dialog" aria-modal="true" aria-labelledby={id} className={`w-full ${wide ? "max-w-4xl" : "max-w-md"} rounded-[var(--radius-card)] bg-paper p-6 shadow-xl`}>
        <div className="mb-4 flex items-start justify-between gap-4">
          <h2 id={id} className="font-display text-lg font-bold text-navy">
            {title}
          </h2>
          <button data-close onClick={onClose} aria-label="Close" className="rounded px-2 text-xl leading-none text-muted hover:text-ink">
            ×
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}
