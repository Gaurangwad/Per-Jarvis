/**
 * "Maw" orb: a sandworm's mouth seen head-on. A segmented lip, a fibrous iris
 * and rings of inward-pointing teeth around a dark throat.
 *
 * Motion carries state:
 *   idle       teeth rings drift very slowly, alternating directions; the throat breathes
 *   listening  the throat opens with the mic level; a faint light from inside
 *   thinking   the rings churn (fast, counter-rotating); the inner light pulses
 *   speaking   the throat opens and closes with Jarvis's voice
 *
 * Every static layer is drawn once to an offscreen canvas; a frame is only a
 * few rotated drawImage calls, so the orb costs almost nothing per frame.
 */

import type { OrbState } from "../lib/protocol";
import { WORMSIGN } from "./wormRise";

type Layer = HTMLCanvasElement;

function mulberry32(seed: number) {
  return () => {
    seed |= 0;
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// Sand and flesh. Fixed, so the maw reads as a creature in every theme;
// the theme accent only colours the glow and the light inside the throat.
// Stops run from the throat out: a dark tunnel, a lit band of flesh, then a shadowed ring under the lip.
const FLESH: [number, string][] = [
  [0, "rgb(6,3,2)"], [0.2, "rgb(34,18,9)"], [0.42, "rgb(132,86,46)"], [0.62, "rgb(146,98,56)"],
  [0.8, "rgb(92,58,32)"], [0.9, "rgb(42,25,13)"], [1, "rgb(70,46,27)"],
];
const LIP_LIGHT = "rgb(196,150,100)";
const LIP_DARK = "rgb(70,44,26)";

/** Ring speeds in rad/s by state (inner rings turn a little faster). */
const SPEED: Record<OrbState, number> = { idle: 0.05, listening: 0.12, speaking: 0.16, thinking: 0.95 };

export interface MawRenderer {
  /** `since`: seconds since a clap summon began (undefined when there isn't one). */
  /** `yawn`: 0..1, how wide a bedtime yawn holds the mouth open. */
  draw(ctx: CanvasRenderingContext2D, o: { t: number; dt: number; state: OrbState; level: number; accent: string; reduced: boolean; since?: number; yawn?: number }): void;
}

/** `frost`: snow lies on the upper lip (winter worlds). */
export function createMaw(size: number, dpr: number, frost = false): MawRenderer {
  const c = size / 2;
  const R = size / 2 - 4; // outer edge of the lip; leaves room for the glow
  const px = Math.round(size * dpr);

  const layer = (paint: (x: CanvasRenderingContext2D) => void): Layer => {
    const cv = document.createElement("canvas");
    cv.width = cv.height = px;
    const x = cv.getContext("2d")!;
    x.scale(dpr, dpr);
    paint(x);
    return cv;
  };

  // ---- Lip + flesh: an 11-sided, slightly uneven mouth --------------------------------
  const rnd = mulberry32(42);
  const sides = 11;
  const corners = Array.from({ length: sides }, (_, i) => {
    const a = (i / sides) * Math.PI * 2 - Math.PI / 2;
    const r = R * (0.95 + rnd() * 0.05);
    return [c + Math.cos(a) * r, c + Math.sin(a) * r] as const;
  });
  // Each side is broken into a few slightly uneven steps so the lip reads as hide, not a polygon.
  const lipPts: (readonly [number, number])[] = [];
  corners.forEach(([x0, y0], i) => {
    const [x1, y1] = corners[(i + 1) % sides];
    for (let k = 0; k < 4; k++) {
      const f = k / 4;
      const j = k === 0 ? 0 : (rnd() - 0.5) * R * 0.025;
      const X = x0 + (x1 - x0) * f, Y = y0 + (y1 - y0) * f;
      const d = Math.hypot(X - c, Y - c);
      lipPts.push([X + ((X - c) / d) * j, Y + ((Y - c) / d) * j]);
    }
  });
  const lipPath = (x: CanvasRenderingContext2D, inset = 0) => {
    x.beginPath();
    lipPts.forEach(([X, Y], i) => {
      const k = (R - inset) / R;
      const px_ = c + (X - c) * k;
      const py = c + (Y - c) * k;
      if (i === 0) x.moveTo(px_, py);
      else x.lineTo(px_, py);
    });
    x.closePath();
  };

  const base = layer((x) => {
    const g = x.createRadialGradient(c, c, 0, c, c, R);
    FLESH.forEach(([at, col]) => g.addColorStop(at, col));
    lipPath(x);
    x.fillStyle = g;
    x.fill();
    // The lip: a thick lit rim with a dark crease inside it.
    x.lineJoin = "round";
    x.lineWidth = 3.2;
    const lg = x.createLinearGradient(0, 0, 0, size);
    lg.addColorStop(0, LIP_LIGHT);
    lg.addColorStop(1, LIP_DARK);
    x.strokeStyle = lg;
    lipPath(x, 1.4);
    x.stroke();
    x.lineWidth = 1.1;
    x.strokeStyle = "rgba(20,10,4,0.75)";
    lipPath(x, 3.6);
    x.stroke();
    // Grit on the lip.
    for (let i = 0; i < 140; i++) {
      const a = rnd() * Math.PI * 2;
      const r = R * (0.9 + rnd() * 0.09);
      x.fillStyle = rnd() < 0.5 ? "rgba(235,200,150,0.35)" : "rgba(30,16,8,0.45)";
      x.fillRect(c + Math.cos(a) * r, c + Math.sin(a) * r, 0.6, 0.6);
    }
    if (frost) {
      // Snow settles on the upper rim, thickest at the top, gone by the sides.
      const fg = x.createLinearGradient(0, c - R, 0, c - R * 0.15);
      fg.addColorStop(0, "rgba(250,252,255,0.98)");
      fg.addColorStop(0.55, "rgba(225,235,250,0.75)");
      fg.addColorStop(1, "rgba(225,235,250,0)");
      x.strokeStyle = fg;
      x.lineWidth = R * 0.075;
      lipPath(x, R * 0.03);
      x.stroke();
      // Lumps of it on the upper corners, with a cool shadow under each.
      lipPts.forEach(([X, Y], i) => {
        if (Y > c - R * 0.45 || i % 2) return;
        const s = R * (0.035 + rnd() * 0.04) * (1 - (Y - (c - R)) / (R * 0.6));
        x.fillStyle = "rgba(120,140,185,0.45)";
        x.beginPath();
        x.ellipse(X, Y + s * 0.5, s * 1.5, s * 0.8, 0, 0, Math.PI * 2);
        x.fill();
        x.fillStyle = "#f7faff";
        x.beginPath();
        x.ellipse(X, Y, s * 1.4, s * 0.8, 0, 0, Math.PI * 2);
        x.fill();
      });
    }
  });

  // ---- Iris: fine radial fibres with a slight swirl ----------------------------------
  const fibres = layer((x) => {
    for (let i = 0; i < 560; i++) {
      const a = rnd() * Math.PI * 2;
      const r0 = R * (0.2 + rnd() * 0.06);
      const r1 = R * (0.42 + rnd() * 0.46);
      const swirl = (rnd() - 0.5) * 0.18;
      const dark = rnd() < 0.32;
      x.strokeStyle = dark ? `rgba(36,18,8,${0.25 + rnd() * 0.35})` : `rgba(238,200,148,${0.08 + rnd() * 0.3})`;
      x.lineWidth = 0.3 + rnd() * 0.45;
      x.beginPath();
      x.moveTo(c + Math.cos(a) * r0, c + Math.sin(a) * r0);
      const am = a + swirl;
      const rm = (r0 + r1) / 2;
      x.quadraticCurveTo(c + Math.cos(am) * rm, c + Math.sin(am) * rm, c + Math.cos(a + swirl * 1.6) * r1, c + Math.sin(a + swirl * 1.6) * r1);
      x.stroke();
    }
  });

  // ---- Teeth: four rings of slim, inward-pointing teeth -------------------------------
  const RINGS = [
    { r: 0.84, n: 66, len: 0.14, w: 1.5 },
    { r: 0.68, n: 52, len: 0.12, w: 1.35 },
    { r: 0.53, n: 40, len: 0.1, w: 1.2 },
    { r: 0.4, n: 28, len: 0.085, w: 1.05 },
  ];
  const rings = RINGS.map((ring, ri) =>
    layer((x) => {
      const offset = rnd() * Math.PI * 2;
      for (let i = 0; i < ring.n; i++) {
        const a = offset + (i / ring.n) * Math.PI * 2 + (rnd() - 0.5) * 0.04;
        const rb = R * ring.r;
        const len = R * ring.len * (0.75 + rnd() * 0.5);
        const tip = rb - len;
        const lean = (rnd() - 0.5) * 0.06 + (ri % 2 ? 0.05 : -0.05); // teeth rake with their ring's turn
        const half = (ring.w / rb) * 1.0;
        const bx1 = c + Math.cos(a - half) * rb, by1 = c + Math.sin(a - half) * rb;
        const bx2 = c + Math.cos(a + half) * rb, by2 = c + Math.sin(a + half) * rb;
        const tx = c + Math.cos(a + lean) * tip, ty = c + Math.sin(a + lean) * tip;
        const g = x.createLinearGradient((bx1 + bx2) / 2, (by1 + by2) / 2, tx, ty);
        const alpha = 0.55 + rnd() * 0.4;
        g.addColorStop(0, `rgba(70,44,24,${alpha})`);
        g.addColorStop(0.55, `rgba(206,176,136,${alpha})`);
        g.addColorStop(1, `rgba(250,240,220,${alpha})`);
        // A shadow just behind each tooth gives the rings depth.
        x.strokeStyle = "rgba(16,8,3,0.45)";
        x.lineWidth = 0.6;
        x.beginPath();
        x.moveTo(bx2, by2);
        x.lineTo(tx, ty);
        x.stroke();
        x.fillStyle = g;
        x.beginPath();
        x.moveTo(bx1, by1);
        x.lineTo(tx, ty);
        x.lineTo(bx2, by2);
        x.closePath();
        x.fill();
      }
    }),
  );

  // ---- Per-frame state ---------------------------------------------------------------
  const angles = [0, 0, 0, 0];
  let fibreAngle = 0;
  let speed = SPEED.idle;
  let glowPhase = 0;
  let kicked = false;

  /** The surfacing roar: shut while buried, gapes as it clears the sand, then settles. */
  const roar = (s: number) => {
    const start = WORMSIGN + 0.25, peak = WORMSIGN + 0.5, end = WORMSIGN + 1.2;
    if (s < start || s > end) return 0;
    if (s < peak) {
      const u = (s - start) / (peak - start);
      return 0.9 * (1 - (1 - u) ** 3);
    }
    const u = (s - peak) / (end - peak);
    return 0.9 * (1 - u) ** 2;
  };

  const blit = (ctx: CanvasRenderingContext2D, img: Layer, angle: number, scale: number) => {
    ctx.save();
    ctx.translate(c, c);
    ctx.rotate(angle);
    ctx.scale(scale, scale);
    ctx.drawImage(img, -c, -c, size, size);
    ctx.restore();
  };

  return {
    draw(ctx, { dt, state, level, accent, reduced, since, yawn = 0 }) {
      // Ease the ring speed toward the state's target so a state change never jumps.
      const target = reduced ? 0 : SPEED[state];
      // Breaking the surface: the teeth churn hard, then ease back to the state's pace.
      if (since === undefined || since < WORMSIGN) kicked = false;
      else if (!kicked && !reduced) {
        kicked = true;
        speed = 2.4;
      }
      speed += (target - speed) * (1 - Math.exp(-dt * 3.5));
      glowPhase += dt * (state === "thinking" ? 3.2 : 1.2);

      const open = reduced ? 0.12 : Math.max(level, yawn, since === undefined ? 0 : roar(since)); // 0 closed .. 1 wide open
      ctx.clearRect(0, 0, size, size);

      // Halo in the theme accent.
      const halo = ctx.createRadialGradient(c, c, R * 0.6, c, c, c);
      halo.addColorStop(0, accent);
      halo.addColorStop(1, "transparent");
      ctx.globalAlpha = 0.14 + open * 0.3 + (state === "thinking" ? 0.08 * (1 + Math.sin(glowPhase)) : 0);
      ctx.fillStyle = halo;
      ctx.fillRect(0, 0, size, size);
      ctx.globalAlpha = 1;

      ctx.drawImage(base, 0, 0, size, size);

      // Clip everything inside the lip so opening rings never spill over it.
      ctx.save();
      const k = 0.9;
      ctx.beginPath();
      ctx.arc(c, c, R * k, 0, Math.PI * 2);
      ctx.clip();

      fibreAngle += speed * 0.25 * dt;
      blit(ctx, fibres, fibreAngle, 1 + open * 0.12);

      RINGS.forEach((_, i) => {
        const dir = i % 2 ? -1 : 1;
        angles[i] += dir * speed * (1 + i * 0.35) * dt;
        // Inner rings open more: the throat widens from the centre out.
        const scale = 1 + open * (0.05 + 0.3 * (i / (RINGS.length - 1)));
        blit(ctx, rings[i], angles[i], scale);
      });

      // The throat.
      const rt = R * (0.2 + open * 0.2);
      const throat = ctx.createRadialGradient(c, c, 0, c, c, rt * 1.6);
      throat.addColorStop(0, "rgba(0,0,0,1)");
      throat.addColorStop(0.55, "rgba(4,2,1,0.97)");
      throat.addColorStop(1, "rgba(10,5,2,0)");
      ctx.fillStyle = throat;
      ctx.beginPath();
      ctx.arc(c, c, rt * 1.6, 0, Math.PI * 2);
      ctx.fill();

      // Light from inside: the accent, only when Jarvis is engaged.
      const inner =
        state === "idle" ? 0 :
        state === "thinking" ? 0.25 + 0.25 * (1 + Math.sin(glowPhase)) / 2 :
        0.2 + open * 0.6;
      if (inner > 0.01) {
        const ig = ctx.createRadialGradient(c, c, rt * 0.2, c, c, rt * 1.05);
        ig.addColorStop(0, "transparent");
        ig.addColorStop(0.75, accent);
        ig.addColorStop(1, "transparent");
        ctx.globalAlpha = inner;
        ctx.fillStyle = ig;
        ctx.beginPath();
        ctx.arc(c, c, rt * 1.05, 0, Math.PI * 2);
        ctx.fill();
        ctx.globalAlpha = 1;
      }
      ctx.restore();
    },
  };
}
