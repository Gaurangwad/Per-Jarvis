import { useCallback, useEffect, useRef, useState } from "react";

export interface ToastItem {
  id: number;
  message: string;
  level: "info" | "success" | "error";
  leaving?: boolean;
}

export function useToasts() {
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const next = useRef(1);

  const dismiss = useCallback((id: number) => {
    setToasts((ts) => ts.map((t) => (t.id === id ? { ...t, leaving: true } : t)));
    window.setTimeout(() => setToasts((ts) => ts.filter((t) => t.id !== id)), 400);
  }, []);

  const push = useCallback(
    (message: string, level: ToastItem["level"] = "info") => {
      const id = next.current++;
      setToasts((ts) => [...ts.slice(-3), { id, message, level }]);
      window.setTimeout(() => dismiss(id), 4000);
    },
    [dismiss],
  );

  return { toasts, push, dismiss };
}

/** Swipe right to dismiss; a quick flick counts even if it's short. */
function Toast({ t, onDismiss }: { t: ToastItem; onDismiss: () => void }) {
  const ref = useRef<HTMLDivElement>(null);
  const drag = useRef<{ x: number; time: number; id: number } | null>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const down = (e: PointerEvent) => {
      if (drag.current) return; // a second finger mid-drag would make it jump
      drag.current = { x: e.clientX, time: performance.now(), id: e.pointerId };
      el.setPointerCapture(e.pointerId);
      el.style.transition = "none";
    };
    const move = (e: PointerEvent) => {
      if (!drag.current || e.pointerId !== drag.current.id) return;
      const raw = e.clientX - drag.current.x;
      // Dismissing goes right; dragging left meets rising resistance, not a wall.
      const dx = raw >= 0 ? raw : -8 * (1 - Math.exp(raw / 40));
      el.style.transform = `translateX(${dx}px)`;
    };
    const up = (e: PointerEvent) => {
      if (!drag.current || e.pointerId !== drag.current.id) return;
      const dx = e.clientX - drag.current.x;
      const velocity = dx / (performance.now() - drag.current.time); // px/ms
      drag.current = null;
      el.style.transition = "";
      el.style.transform = "";
      if (dx > 60 || velocity > 0.11) onDismiss();
    };
    el.addEventListener("pointerdown", down);
    el.addEventListener("pointermove", move);
    el.addEventListener("pointerup", up);
    el.addEventListener("pointercancel", up);
    return () => {
      el.removeEventListener("pointerdown", down);
      el.removeEventListener("pointermove", move);
      el.removeEventListener("pointerup", up);
      el.removeEventListener("pointercancel", up);
    };
  }, [onDismiss]);

  return (
    <div ref={ref} className="toast" data-level={t.level} data-leaving={t.leaving ? "true" : "false"} role="status">
      <span className="toast-dot" />
      {t.message}
    </div>
  );
}

export function Toasts({ toasts, dismiss }: { toasts: ToastItem[]; dismiss: (id: number) => void }) {
  return (
    <div className="toasts" aria-live="polite">
      {toasts.map((t) => (
        <Toast key={t.id} t={t} onDismiss={() => dismiss(t.id)} />
      ))}
    </div>
  );
}
