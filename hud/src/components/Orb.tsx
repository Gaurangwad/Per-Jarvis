import { useEffect, useRef } from "react";
import type { OrbState } from "../lib/protocol";
import { createMaw } from "./orbMaw";

interface Props {
  state: OrbState;
  /** Live 0..1 level (mic while listening, voice while speaking). A ref, so
   *  30 Hz updates never re-render React; undefined = synthetic motion. */
  levelRef?: React.RefObject<number | undefined>;
  visible: boolean;
  dim?: boolean;
  onClick?: () => void;
  /** look.orb from settings: "maw" (sandworm mouth) or "rings". */
  variant?: string;
  /** Bumped on each clap summon: the maw times its surfacing roar from it. */
  emerge?: number;
  /** Canvas size in CSS px (the maw defaults to 84, rings to 72). */
  size?: number;
  /** Snow on the maw's lip (winter worlds). */
  frost?: boolean;
  /** Bedtime: the idle maw yawns now and then. */
  yawn?: boolean;
}

/** A yawn every 14 s: opens slow (1.2 s), holds, closes (1.1 s). 0..0.85 open. */
const YAWN_EVERY = 14;
function yawnAt(t: number): number {
  const s = t % YAWN_EVERY;
  const ease = (x: number) => (x < 0.5 ? 2 * x * x : 1 - (-2 * x + 2) ** 2 / 2);
  if (s < 1.2) return 0.85 * ease(s / 1.2);
  if (s < 1.8) return 0.85;
  if (s < 2.9) return 0.85 * (1 - ease((s - 1.8) / 1.1));
  return 0;
}

const SIZES: Record<string, number> = { rings: 72, maw: 84 };
// Spring from the motion spec: stiffness 180, damping 18.
const STIFFNESS = 180;
const DAMPING = 18;

/** The one always-visible element. Canvas runs only while the HUD is visible. */
export function Orb({ state, levelRef: externalLevel, visible, dim, onClick, variant = "maw", emerge = 0, size, frost = false, yawn = false }: Props) {
  const style = variant === "rings" ? "rings" : "maw";
  const SIZE = size ?? SIZES[style];
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const stateRef = useRef(state);
  const fallbackLevel = useRef<number | undefined>(undefined);
  const levelRef = externalLevel ?? fallbackLevel;
  stateRef.current = state;
  const yawnRef = useRef(yawn);
  yawnRef.current = yawn;
  const yawnFrom = useRef(0);
  useEffect(() => {
    if (yawn) yawnFrom.current = performance.now() / 1000 - (YAWN_EVERY - 2); // first yawn in 2 s
  }, [yawn]);
  const emergeAt = useRef<number | null>(null);
  useEffect(() => {
    if (emerge) emergeAt.current = performance.now();
  }, [emerge]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !visible) return;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = SIZE * dpr;
    canvas.height = SIZE * dpr;
    const ctx = canvas.getContext("2d")!;
    ctx.scale(dpr, dpr);
    const maw = style === "maw" ? createMaw(SIZE, dpr, frost) : null;

    let raf = 0;
    let last = performance.now();
    let x = 0; // spring position (smoothed level)
    let v = 0;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    const readAccent = () =>
      getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() || "cyan";
    // Re-read every few frames: enough to follow the 200 ms theme crossfade.
    let col = readAccent();
    let frames = 0;

    const frame = (now: number) => {
      const dt = Math.min((now - last) / 1000, 1 / 30);
      last = now;
      const t = now / 1000;
      const s = stateRef.current;

      // Target level: real level if we have one, otherwise a gentle synthetic one.
      const live = s === "listening" || s === "speaking" ? levelRef.current : undefined;
      let target = live ?? 0;
      if (live === undefined) {
        if (s === "idle") target = 0.08 + 0.04 * Math.sin(t * 1.6);
        else if (s === "listening") target = 0.3 + 0.2 * Math.abs(Math.sin(t * 5.3) * Math.sin(t * 2.1));
        else if (s === "speaking") target = 0.35 + 0.35 * Math.abs(Math.sin(t * 7.1) * Math.cos(t * 3.7));
        else target = 0.18;
      }
      if (reduced) target = 0.15;

      const a = -STIFFNESS * (x - target) - DAMPING * v;
      v += a * dt;
      x += v * dt;
      const lvl = Math.max(0, Math.min(1, x));

      if (++frames % 4 === 0) col = readAccent();
      if (maw) {
        const since = emergeAt.current === null ? undefined : (now - emergeAt.current) / 1000;
        if (since !== undefined && since > 3) emergeAt.current = null;
        const gape = yawnRef.current && s === "idle" && !reduced ? yawnAt(t - yawnFrom.current) : 0;
        maw.draw(ctx, { t, dt, state: s, level: lvl, accent: col, reduced, since, yawn: gape });
        raf = requestAnimationFrame(frame);
        return;
      }

      const c = SIZE / 2;
      ctx.clearRect(0, 0, SIZE, SIZE);

      // Glow
      const glow = ctx.createRadialGradient(c, c, 4, c, c, c);
      glow.addColorStop(0, col);
      glow.addColorStop(1, "transparent");
      ctx.globalAlpha = 0.25 + lvl * 0.35;
      ctx.fillStyle = glow;
      ctx.fillRect(0, 0, SIZE, SIZE);

      // Core
      ctx.globalAlpha = 0.95;
      ctx.beginPath();
      ctx.arc(c, c, 11 + lvl * 4, 0, Math.PI * 2);
      ctx.fillStyle = col;
      ctx.fill();

      // Rings follow the level
      ctx.lineWidth = 1.5;
      ctx.strokeStyle = col;
      for (let i = 0; i < 3; i++) {
        ctx.globalAlpha = (0.55 - i * 0.15) * (0.5 + lvl);
        ctx.beginPath();
        ctx.arc(c, c, 17 + i * 5 + lvl * (6 + i * 3), 0, Math.PI * 2);
        ctx.stroke();
      }
      ctx.globalAlpha = 1;
      raf = requestAnimationFrame(frame);
    };
    raf = requestAnimationFrame(frame);

    // Pause when the window is hidden to save battery.
    const onVis = () => {
      cancelAnimationFrame(raf);
      if (!document.hidden) {
        last = performance.now();
        raf = requestAnimationFrame(frame);
      }
    };
    document.addEventListener("visibilitychange", onVis);
    return () => {
      cancelAnimationFrame(raf);
      document.removeEventListener("visibilitychange", onVis);
    };
  }, [visible, style, SIZE, frost]);

  return (
    <button
      className={`orb${dim ? " dim" : ""}`}
      data-state={state}
      data-style={style}
      style={{ "--orb-size": `${SIZE}px` } as React.CSSProperties}
      onClick={onClick}
      aria-label={`Jarvis is ${state}. Click to toggle the panel.`}
    >
      <canvas ref={canvasRef} />
      <span className="orb-arc" />
    </button>
  );
}
