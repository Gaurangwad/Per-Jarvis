import type { World } from "../themes/seasons";

/**
 * Draws the dock: Jarvis at rest, a sand strip above the taskbar.
 *
 * The core shows it in a small native window (core/jarvis/dock.py), because
 * Edge's window can't be shaped into a clean strip. The page draws it here
 * with the same fonts and world colours, and sends the pixels over.
 *
 * The same world in miniature: its sky, its dunes, the maw half sunk in the
 * sand, one line of what matters now, and a cross that hides the dock.
 */

export const DOCK_W = 340;
export const DOCK_H = 44;
export const DOCK_PAD = 6; // room for the soft shadow (dock.py knows it too)

export interface DockInfo {
  line: string;
  sub?: string;
  tone?: "moment" | "live" | "focus" | "worm" | "night";
}

export interface DockMotion {
  /** The worm surfacing: 0..1 through the 2.6 s rise, or null. */
  surface: number | null;
  /** Listening or thinking: 0..1 through a breath, or null. */
  breathe: number | null;
  /** Wormsign: 0..1 through a burst of rumbling, or null. */
  rumble?: number | null;
  /** Bedtime: the strip dims. */
  night?: boolean;
}

/** The surfacing curve: up fast, a small twist, hold, sink back (px above rest). */
function riseAt(p: number): number {
  const ease = (x: number) => 1 - Math.pow(1 - x, 3);
  if (p < 0.16) return 14 * ease(p / 0.16);
  if (p < 0.24) return 14 - 2 * ease((p - 0.16) / 0.08);
  if (p < 0.78) return 12;
  return 12 * (1 - ease((p - 0.78) / 0.22));
}

function roundRect(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
}

function fit(ctx: CanvasRenderingContext2D, text: string, max: number): string {
  if (ctx.measureText(text).width <= max) return text;
  let s = text;
  while (s.length > 1 && ctx.measureText(s + "…").width > max) s = s.slice(0, -1);
  return s + "…";
}

export function drawDock(canvas: HTMLCanvasElement, world: World, info: DockInfo, motion: DockMotion, dpr: number) {
  const W = Math.round((DOCK_W + DOCK_PAD * 2) * dpr);
  const H = Math.round((DOCK_H + DOCK_PAD * 2) * dpr);
  if (canvas.width !== W || canvas.height !== H) {
    canvas.width = W;
    canvas.height = H;
  }
  const ctx = canvas.getContext("2d", { willReadFrequently: true })!;
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.clearRect(0, 0, W, H);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

  const css = getComputedStyle(document.documentElement);
  const text = css.getPropertyValue("--text").trim() || "#f5efe6";
  const dim = css.getPropertyValue("--text-dim").trim() || "#c9bfb2";
  const font = getComputedStyle(document.body).fontFamily || "system-ui, sans-serif";
  const x0 = DOCK_PAD;
  const y0 = DOCK_PAD;
  const R = 12;

  // The strip, with a soft shadow so it sits above whatever is behind it.
  const sky = ctx.createLinearGradient(0, y0, 0, y0 + DOCK_H);
  sky.addColorStop(0, world.sky[1]);
  sky.addColorStop(1, world.sky[2]);
  ctx.save();
  ctx.shadowColor = "rgba(0,0,0,0.45)";
  ctx.shadowBlur = 8;
  ctx.shadowOffsetY = 2;
  roundRect(ctx, x0, y0, DOCK_W, DOCK_H, R);
  ctx.fillStyle = sky;
  ctx.fill();
  ctx.restore();

  ctx.save();
  roundRect(ctx, x0, y0, DOCK_W, DOCK_H, R);
  ctx.clip();
  ctx.translate(x0, y0);
  // The far dune.
  ctx.fillStyle = world.dunes[2];
  ctx.beginPath();
  ctx.moveTo(0, 30);
  ctx.bezierCurveTo(40, 22, 70, 24, 110, 29);
  ctx.bezierCurveTo(150, 34, 200, 36, 250, 30);
  ctx.bezierCurveTo(290, 25, 320, 24, 340, 28);
  ctx.lineTo(340, 44);
  ctx.lineTo(0, 44);
  ctx.fill();

  // The maw, half sunk in the sand at the left end; it surfaces on a cricket moment.
  const lift = motion.surface !== null ? riseAt(motion.surface) : 0;
  const rum = motion.rumble ?? null;
  // Wormsign: the maw trembles, and ripples run out across the sand from it.
  const shake = rum !== null ? Math.sin(rum * Math.PI) : 0;
  const mx = 28 + shake * 1.4 * Math.sin(rum !== null ? rum * 70 : 0);
  const my = 40 - lift - shake * 1.5 * Math.abs(Math.sin(rum !== null ? rum * 53 : 0));
  if (rum !== null) {
    ctx.strokeStyle = world.crest;
    ctx.lineWidth = 1.2;
    for (const off of [0, 0.4]) {
      const q = (rum + off) % 1;
      ctx.globalAlpha = 0.75 * (1 - q);
      ctx.beginPath();
      ctx.ellipse(28, 40, 16 + 46 * q, 2.5 + 3 * q, 0, Math.PI, Math.PI * 2);
      ctx.stroke();
    }
    ctx.globalAlpha = 1;
  }
  const maw = ctx.createRadialGradient(mx, my, 0, mx, my, 14);
  maw.addColorStop(0, "#050302");
  maw.addColorStop(0.34, "#050302");
  maw.addColorStop(0.36, "#3b2414");
  maw.addColorStop(0.6, "#5a3a20");
  maw.addColorStop(1, "#1c120a");
  ctx.fillStyle = maw;
  ctx.beginPath();
  ctx.arc(mx, my, 14, 0, Math.PI * 2);
  ctx.fill();
  const breath = motion.breathe !== null ? 0.5 - 0.5 * Math.cos(motion.breathe * Math.PI * 2) : 0;
  ctx.globalAlpha = 0.6 + 0.4 * breath;
  ctx.strokeStyle = world.crest;
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.arc(mx, my, 15 + 2 * breath, 0, Math.PI * 2);
  ctx.stroke();
  ctx.globalAlpha = 1;

  // The near dune over the maw's lower half: it reads as sunk in the sand.
  ctx.fillStyle = world.front[0];
  ctx.beginPath();
  ctx.moveTo(0, 41);
  ctx.bezierCurveTo(30, 37, 60, 37, 90, 39);
  ctx.bezierCurveTo(140, 42, 220, 41, 340, 39);
  ctx.lineTo(340, 44);
  ctx.lineTo(0, 44);
  ctx.fill();

  // Bedtime: the little desert dims too.
  if (motion.night) {
    ctx.fillStyle = "rgba(6,8,22,0.42)";
    ctx.fillRect(0, 0, DOCK_W, DOCK_H);
  }

  // A glass scrim under the words, so they read on a bright noon sky too.
  const scrim = ctx.createLinearGradient(40, 0, DOCK_W, 0);
  scrim.addColorStop(0, "rgba(8,6,4,0)");
  scrim.addColorStop(0.12, "rgba(8,6,4,0.5)");
  scrim.addColorStop(1, "rgba(8,6,4,0.34)");
  ctx.fillStyle = scrim;
  ctx.fillRect(40, 0, DOCK_W - 40, DOCK_H);

  // Words.
  const left = 54;
  const maxW = DOCK_W - left - 36;
  ctx.textBaseline = "middle";
  ctx.shadowColor = "rgba(0,0,0,0.5)";
  ctx.shadowBlur = 6;
  const mono = info.tone === "live";
  ctx.font = `${mono ? 500 : 600} 12.5px ${mono ? css.getPropertyValue("--font-mono") || "monospace" : font}`;
  ctx.fillStyle =
    info.tone === "moment" ? "oklch(0.9 0.13 80)" : info.tone === "worm" ? "oklch(0.8 0.15 48)" : info.tone === "night" ? "oklch(0.86 0.05 260)" : text;
  ctx.fillText(fit(ctx, info.line, maxW), left, info.sub ? 16 : 22);
  if (info.sub) {
    ctx.font = `400 10.5px ${font}`;
    ctx.fillStyle = text;
    ctx.globalAlpha = 0.78;
    ctx.fillText(fit(ctx, info.sub, maxW), left, 30);
    ctx.globalAlpha = 1;
  }
  ctx.shadowBlur = 0;

  // The cross: hides the dock until the next summon.
  ctx.font = `400 15px ${font}`;
  ctx.fillStyle = dim;
  ctx.globalAlpha = 0.6;
  ctx.textAlign = "center";
  ctx.fillText("×", DOCK_W - 18, 21);
  ctx.textAlign = "start";
  ctx.globalAlpha = 1;
  ctx.restore();

  // A hairline edge, lighter on top like the HUD's glass.
  ctx.save();
  roundRect(ctx, x0 + 0.5, y0 + 0.5, DOCK_W - 1, DOCK_H - 1, R - 0.5);
  ctx.strokeStyle = "rgba(255,255,255,0.12)";
  ctx.lineWidth = 1;
  ctx.stroke();
  ctx.restore();
}

/** The canvas pixels as base64 RGBA, for the core. */
export function framePixels(canvas: HTMLCanvasElement): { w: number; h: number; rgba: string } {
  const ctx = canvas.getContext("2d", { willReadFrequently: true })!;
  const data = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
  let s = "";
  const CHUNK = 0x8000;
  for (let i = 0; i < data.length; i += CHUNK) {
    s += String.fromCharCode.apply(null, data.subarray(i, i + CHUNK) as unknown as number[]);
  }
  return { w: canvas.width, h: canvas.height, rgba: btoa(s) };
}
