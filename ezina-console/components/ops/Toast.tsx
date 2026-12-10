"use client";

import { createContext, useCallback, useContext, useRef, useState, type ReactNode } from "react";

type Tone = "ok" | "bad";
interface Toast {
  id: number;
  tone: Tone;
  text: string;
}

const Ctx = createContext<{ show: (tone: Tone, text: string) => void } | null>(null);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const next = useRef(1);
  const show = useCallback((tone: Tone, text: string) => {
    const id = next.current++;
    setToasts((t) => [...t, { id, tone, text }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), tone === "bad" ? 8000 : 4000);
  }, []);
  return (
    <Ctx.Provider value={{ show }}>
      {children}
      <div className="pointer-events-none fixed right-4 bottom-4 z-50 flex w-80 flex-col gap-2" aria-live="polite">
        {toasts.map((t) => (
          <div
            key={t.id}
            role={t.tone === "bad" ? "alert" : "status"}
            className={`pointer-events-auto rounded-[var(--radius-btn)] border px-4 py-3 text-sm shadow-lg ${t.tone === "ok" ? "border-ok/30 bg-ok-wash text-ok" : "border-bad/30 bg-bad-wash text-bad"}`}
          >
            {t.text}
          </div>
        ))}
      </div>
    </Ctx.Provider>
  );
}

export function useToast() {
  const ctx = useContext(Ctx);
  // outside a provider (e.g. a test rendering one component) toasts are dropped
  return ctx ?? { show: () => undefined };
}
