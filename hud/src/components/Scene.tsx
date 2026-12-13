import { useEffect, useMemo, useRef, useState, type MutableRefObject } from "react";
import type { World } from "../themes/seasons";
import {
  drawClouds, drawFlier, drawStorm, drawWalkers, drawWormsign, makeClouds, shadeMoon, spawnFlier, spawnWalkers,
  type Cloud, type Flier, type Storm, type Walker, type Wormsign,
} from "./sceneFx";

/** What the rest of the HUD can ask of the scene. */
export interface SceneApi {
  /** A click on the world at (x, y): walkers on the sand, a flier in the sky. */
  poke(x: number, y: number): void;
}

/**
 * The world behind Jarvis: sky, sun or moon, three dune ridges and the season's
 * weather, on one full-window canvas. The foreground dune the maw sits in is a
 * separate SVG (<ForeDune>) so it can sit in front of the worm.
 *
 * Cost: sky and dunes are painted once to an offscreen canvas (again only on
 * resize or a season change); a frame is one blit plus the particles, capped at
 * 30 fps and paused while the window is hidden. Reduced motion paints a single
 * still frame.
 */

/** Height of the foreground dune band, and where its crest sits above the bottom. */
export const CREST = 96;

function ridge(x: number, w: number, seed: number, base: number, amp: number) {
  const t = (x / w) * Math.PI * 2;
  return base - amp * (0.55 * Math.sin(t * 0.9 + seed) + 0.3 * Math.sin(t * 2.1 + seed * 1.7) + 0.15 * Math.sin(t * 4.3 + seed * 2.3));
}

/** The same colour at zero alpha. Canvas gradients interpolate unpremultiplied, so
 *  fading to "transparent" (transparent black) leaves a dark fringe. */
function clear(c: string) {
  if (c.startsWith("#")) {
    const h = c.length === 4 ? c.slice(1).replace(/./g, "$&$&") : c.slice(1, 7);
    const n = parseInt(h, 16);
    return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},0)`;
  }
  return c.replace(/rgba?\(([^,]+),([^,]+),([^,)]+)(,[^)]+)?\)/, "rgba($1,$2,$3,0)");
}

function rng(seed: number) {
  return () => {
    seed = (seed * 16807) % 2147483647;
    return (seed - 1) / 2147483646;
  };
}

interface P {
  x: number; y: number; vx: number; vy: number; s: number; a: number; t: number; c: string; life: number;
}

const FIREWORK = ["#ffd36b", "#ff8fa3", "#8fe3ff", "#c9a7ff", "#fff1c4"];
const KITES = ["#ff5a3c", "#ffc21f", "#2fb67c", "#1f8fff", "#e8368f"];
const GULAL = ["#ff4fa3", "#ffd23f", "#3ddc84", "#3fa9ff", "#b05cff", "#ff7a3d"];

export function Scene({ world: given, busy, api, paused = false, clearSky = false }: {
  world: World;
  /** The sky is drawn behind this canvas (ProceduralSky): leave it clear. */
  clearSky?: boolean;
  busy: boolean;
  api?: MutableRefObject<SceneApi | null>;
  /** Docked: the scene isn't shown, so it doesn't run. */
  paused?: boolean;
}) {
  const ref = useRef<HTMLCanvasElement>(null);
  // Redraw from scratch only when the look changes: a new name or tagline (the
  // focus countdown, a match score) must not reset the sand mid-flight.
  const lookKey = JSON.stringify({ ...given, name: "", tagline: "" });
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const world = useMemo(() => given, [lookKey]);
  const busyRef = useRef(busy);
  busyRef.current = busy;

  useEffect(() => {
    const canvas = ref.current!;
    const ctx = canvas.getContext("2d")!;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let W = 0, H = 0, dpr = 1;
    let bg: HTMLCanvasElement | null = null;
    let parts: P[] = [];
    let stars: { x: number; y: number; s: number; p: number }[] = [];
    let lights: { x: number; y: number; p: number }[] = [];
    let raf = 0, last = 0, nextBurst = 0;
    let layers: { base: number; amp: number; seed: number }[] = [];
    const ridgeOf = (i: number) => (x: number) => ridge(x, W, layers[i].seed, layers[i].base, layers[i].amp);
    let clouds: Cloud[] = [];
    let rain: P[] = []; // real rain laid over a world whose own weather isn't rain
    const storm: Storm = { next: 2, flash: 0, bolt: null };
    const wormsign: Wormsign = { amount: 0, x: -60, dir: 1, trail: [] };
    let walkers: Walker[] = [];
    let fliers: Flier[] = [];
    const overlay = world.overlay ?? { rain: false, storm: false, cloud: 0, fog: false };
    const R = rng(7);

    const paintStatic = () => {
      bg = document.createElement("canvas");
      bg.width = W * dpr;
      bg.height = H * dpr;
      const g = bg.getContext("2d")!;
      g.scale(dpr, dpr);
      const horizon = H * 0.66;

      if (!clearSky) {
        const sky = g.createLinearGradient(0, 0, 0, horizon + 40);
        sky.addColorStop(0, world.sky[0]);
        sky.addColorStop(0.55, world.sky[1]);
        sky.addColorStop(1, world.sky[2]);
        g.fillStyle = sky;
        g.fillRect(0, 0, W, H);
      }

      // Sun or moon, with a wide soft halo.
      const L = world.light;
      const lx = L.x * W, ly = L.y * H;
      const halo = g.createRadialGradient(lx, ly, 0, lx, ly, Math.max(W, H) * 0.55);
      halo.addColorStop(0, L.halo);
      halo.addColorStop(1, clear(L.halo));
      g.fillStyle = halo;
      g.fillRect(0, 0, W, H);
      if (L.r > 0) {
        const disc = g.createRadialGradient(lx, ly, L.r * 0.2, lx, ly, L.r);
        disc.addColorStop(0, L.color);
        disc.addColorStop(0.85, L.color);
        disc.addColorStop(1, clear(L.color));
        g.fillStyle = disc;
        g.beginPath();
        g.arc(lx, ly, L.r, 0, Math.PI * 2);
        g.fill();
        if (world.moon !== undefined) shadeMoon(g, lx, ly, L.r, world.moon, world.sky[0]);
      }

      // Horizon haze, then three ridges back to front, each a little lower and darker.
      const haze = g.createLinearGradient(0, horizon - 80, 0, horizon + 30);
      haze.addColorStop(0, clear(world.haze));
      haze.addColorStop(1, world.haze);
      g.fillStyle = haze;
      g.fillRect(0, horizon - 80, W, 110);

      // The near ridge is anchored to the bottom so it always shows between the
      // composer and the foreground dune (walkers and wormsign live on it).
      const near = Math.max(horizon + 70, H - 150);
      layers = [
        { base: horizon + 10, amp: 26, seed: 1.3 },
        { base: (horizon + 10 + near) / 2, amp: 22, seed: 4.1 },
        { base: near, amp: 18, seed: 2.2 },
      ];
      layers.forEach((l, i) => {
        g.beginPath();
        g.moveTo(0, H);
        for (let x = 0; x <= W; x += 4) g.lineTo(x, ridge(x, W, l.seed, l.base, l.amp));
        g.lineTo(W, H);
        g.closePath();
        const fill = g.createLinearGradient(0, l.base - l.amp, 0, H);
        fill.addColorStop(0, world.dunes[i]);
        fill.addColorStop(1, world.front[1]);
        g.fillStyle = fill;
        g.fill();
        // A faint lit edge on each crest, strongest on the far ridge (it faces the light).
        g.strokeStyle = world.crest;
        g.globalAlpha = 0.35 - i * 0.1;
        g.lineWidth = 1;
        g.stroke();
        g.globalAlpha = 1;
      });

      // Fog lies in the hollows between the ridges.
      if (overlay.fog) {
        const fog = g.createLinearGradient(0, horizon - 140, 0, H);
        fog.addColorStop(0, clear(world.haze));
        fog.addColorStop(0.35, world.haze.replace(/[\d.]+\)$/, "0.55)"));
        fog.addColorStop(1, world.haze.replace(/[\d.]+\)$/, "0.35)"));
        g.fillStyle = fog;
        g.fillRect(0, horizon - 140, W, H);
      }

      // Where the warm lights sit: along the far ridge, right of centre.
      lights = [];
      if (world.lights) {
        for (let i = 0; i < 11; i++) {
          const x = W * (0.58 + R() * 0.3);
          lights.push({ x, y: ridge(x, W, layers[0].seed, layers[0].base, layers[0].amp) + 3 + R() * 5, p: R() * 6 });
        }
      }
    };

    const seed = () => {
      parts = [];
      stars = Array.from({ length: world.stars }, () => ({ x: R() * W, y: R() * H * 0.55, s: R() < 0.1 ? 1.4 : 0.8, p: R() * 6 }));
      const n = { sand: Math.round(70 + 150 * (world.storm ?? 0)), snow: 120, rain: 150, lanterns: 16, kites: 5, colour: 14, fireworks: 0, none: 0,
        floodlights: 0, confetti: 90, launch: 0 }[world.weather];
      for (let i = 0; i < n; i++) parts.push(spawn(true));
      clouds = makeClouds(W, H, overlay.cloud, overlay.rain, world.stars === 0, R);
      rain = [];
      if (overlay.rain && world.weather !== "rain" && world.weather !== "snow") {
        for (let i = 0; i < 150; i++) rain.push(spawn(true, "rain"));
      }
    };

    const spawn = (anywhere: boolean, kind: World["weather"] = world.weather): P => {
      const w = kind;
      const z = 0.35 + R() * 0.65; // depth: nearer is bigger and faster
      if (w === "snow")
        return { x: R() * W, y: anywhere ? R() * H : -10, vx: 0, vy: 14 + 30 * z, s: 0.7 + 2.1 * z * z, a: 0.45 + 0.5 * z, t: R() * 6, c: "#fff", life: 0 };
      if (w === "rain")
        return { x: R() * (W + 200) - 100, y: anywhere ? R() * H : -20, vx: -90, vy: 620 + 300 * z, s: 9 + 10 * z, a: 0.12 + 0.2 * z, t: 0, c: "#cfe3ea", life: 0 };
      if (w === "lanterns")
        return { x: W * (0.1 + R() * 0.8), y: anywhere ? H * (0.25 + R() * 0.6) : H * 0.72, vx: 0, vy: -(6 + 10 * z), s: 2.2 + 3.2 * z, a: 0.85, t: R() * 6, c: world.lights ?? "#ffb347", life: 0 };
      if (w === "kites")
        // Kites fly at the sides, clear of the words in the middle.
        return { x: W * (R() < 0.5 ? 0.05 + R() * 0.15 : 0.8 + R() * 0.15), y: H * (0.09 + R() * 0.16), vx: 0, vy: 0, s: 7 + 9 * z, a: 1, t: R() * 6, c: KITES[Math.floor(R() * KITES.length)], life: 0 };
      if (w === "colour") {
        const cloud = R() < 0.55;
        return { x: R() * W, y: H * (0.35 + R() * 0.45), vx: (R() - 0.5) * 8, vy: -(2 + R() * 5), s: cloud ? 50 + R() * 90 : 0.8 + R() * 1.6, a: cloud ? 0.1 : 0.7, t: cloud ? 1 : 0, c: GULAL[Math.floor(R() * GULAL.length)], life: 0 };
      }
      if (w === "confetti")
        return { x: R() * W, y: anywhere ? R() * H : -10, vx: (R() - 0.5) * 20, vy: 28 + 40 * z, s: 3 + 4 * z, a: 0.9, t: R() * 6, c: GULAL[Math.floor(R() * GULAL.length)], life: 0 };
      // sand: fine grains drifting across the dunes on the wind (the whole sky in a storm)
      return { x: anywhere ? R() * W : -10, y: H * (world.storm ? 0.05 + R() * 0.95 : 0.6 + R() * 0.4), vx: 18 + 40 * z, vy: 0, s: 0.5 + 1.1 * z, a: 0.25 + 0.4 * z, t: R() * 6, c: "#f0c890", life: 0 };
    };

    const burst = () => {
      const x = W * (0.15 + R() * 0.7), y = H * (0.1 + R() * 0.3);
      const c = FIREWORK[Math.floor(R() * FIREWORK.length)];
      for (let i = 0; i < 46; i++) {
        const a = (i / 46) * Math.PI * 2 + R() * 0.1;
        const v = 80 + R() * 90;
        parts.push({ x, y, vx: Math.cos(a) * v, vy: Math.sin(a) * v, s: 1.8, a: 1, t: 0, c, life: 1.8 + R() * 0.7 });
      }
    };

    const frame = (now: number) => {
      raf = requestAnimationFrame(frame);
      if (now - last < 33) return; // 30 fps is plenty for weather
      const dt = Math.min((now - last) / 1000, 0.1);
      last = now;
      draw(now / 1000, dt);
    };

    const draw = (t: number, dt: number) => {
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      if (clearSky) ctx.clearRect(0, 0, W, H);
      if (bg) ctx.drawImage(bg, 0, 0, W, H);

      for (const s of stars) {
        ctx.globalAlpha = 0.35 + 0.45 * (0.5 + 0.5 * Math.sin(t * 1.3 + s.p));
        ctx.fillStyle = "#fff";
        ctx.fillRect(s.x, s.y, s.s, s.s);
      }
      drawClouds(ctx, clouds, W, dt);
      if (world.storm) {
        // The dust veil: broad soft bands rolling slowly across the whole scene.
        for (let k = 0; k < 3; k++) {
          const span = W * 1.6;
          const x = ((t * (9 + k * 4) + k * span * 0.37) % (span + W)) - span * 0.6;
          const y = H * (0.25 + k * 0.22);
          const g = ctx.createRadialGradient(x, y, 0, x, y, W * 0.7);
          g.addColorStop(0, world.haze.replace(/[\d.]+\)$/, `${0.22 * world.storm})`));
          g.addColorStop(1, clear(world.haze));
          ctx.fillStyle = g;
          ctx.fillRect(0, 0, W, H);
        }
      }
      for (const l of lights) {
        const a = 0.55 + 0.45 * Math.sin(t * 2.2 + l.p) * Math.sin(t * 0.7 + l.p * 2);
        const g = ctx.createRadialGradient(l.x, l.y, 0, l.x, l.y, 7);
        g.addColorStop(0, world.lights!);
        g.addColorStop(1, clear(world.lights!));
        ctx.globalAlpha = Math.max(0.15, a);
        ctx.fillStyle = g;
        ctx.fillRect(l.x - 7, l.y - 7, 14, 14);
      }

      const w = world.weather;
      if (w === "fireworks" && t > nextBurst && !reduced) {
        burst();
        nextBurst = t + 1.1 + R() * 2;
      }
      const gust = 0.7 + 0.5 * Math.sin(t * 0.35) + 0.25 * Math.sin(t * 1.7);

      if (w === "floodlights" && layers.length) {
        // Four stadium towers on the far ridge, beams sweeping slowly across the sky.
        ctx.globalCompositeOperation = "lighter";
        [0.1, 0.3, 0.7, 0.9].forEach((fx, i) => {
          const x = W * fx;
          const y = ridgeOf(0)(x) - 16;
          const ang = -Math.PI / 2 + (fx < 0.5 ? 0.35 : -0.35) + Math.sin(t * 0.25 + i * 1.7) * 0.28;
          const len = H * 0.8;
          const spread = 0.09;
          const g = ctx.createLinearGradient(x, y, x + Math.cos(ang) * len, y + Math.sin(ang) * len);
          g.addColorStop(0, "rgba(190,220,255,0.22)");
          g.addColorStop(1, "rgba(190,220,255,0)");
          ctx.fillStyle = g;
          ctx.beginPath();
          ctx.moveTo(x, y);
          ctx.lineTo(x + Math.cos(ang - spread) * len, y + Math.sin(ang - spread) * len);
          ctx.lineTo(x + Math.cos(ang + spread) * len, y + Math.sin(ang + spread) * len);
          ctx.closePath();
          ctx.fill();
          ctx.fillStyle = "rgba(235,245,255,0.9)";
          ctx.fillRect(x - 3, y - 1, 6, 2);
        });
        ctx.globalCompositeOperation = "source-over";
      }
      if (w === "launch" && layers.length && !reduced && t > nextBurst) {
        // A rocket leaves the far ridge every so often.
        const x = W * (0.2 + R() * 0.6);
        parts.push({ x, y: ridgeOf(0)(x) - 2, vx: (R() - 0.5) * 12, vy: -20, s: 0, a: 1, t: 0, c: "#ffcf8a", life: 6 });
        nextBurst = t + 7 + R() * 5;
      }

      for (let i = parts.length - 1; i >= 0; i--) {
        const p = parts[i];
        if (w === "snow") {
          p.x += Math.sin(t * 0.8 + p.t) * 12 * dt;
          p.y += p.vy * dt;
          if (p.y > H + 5) parts[i] = spawn(false);
          ctx.globalAlpha = p.a;
          ctx.fillStyle = p.c;
          ctx.beginPath();
          ctx.arc(p.x, p.y, p.s, 0, Math.PI * 2);
          ctx.fill();
        } else if (w === "rain") {
          p.x += p.vx * dt;
          p.y += p.vy * dt;
          if (p.y > H) parts[i] = spawn(false);
          ctx.globalAlpha = p.a;
          ctx.strokeStyle = p.c;
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.moveTo(p.x, p.y);
          ctx.lineTo(p.x + p.vx * 0.02, p.y - p.s);
          ctx.stroke();
        } else if (w === "lanterns") {
          p.y += p.vy * dt;
          p.x += Math.sin(t * 0.5 + p.t) * 4 * dt;
          if (p.y < -20) parts[i] = spawn(false);
          const flicker = 0.75 + 0.25 * Math.sin(t * 7 + p.t * 3);
          const g = ctx.createRadialGradient(p.x, p.y, 0, p.x, p.y, p.s * 5);
          g.addColorStop(0, p.c);
          g.addColorStop(1, clear(p.c));
          ctx.globalAlpha = 0.45 * flicker;
          ctx.fillStyle = g;
          ctx.fillRect(p.x - p.s * 5, p.y - p.s * 5, p.s * 10, p.s * 10);
          ctx.globalAlpha = flicker;
          ctx.fillStyle = "#fff1c9";
          ctx.fillRect(p.x - p.s * 0.45, p.y - p.s * 0.7, p.s * 0.9, p.s * 1.4);
        } else if (w === "kites") {
          const bx = p.x + Math.sin(t * 0.6 + p.t) * 14;
          const by = p.y + Math.sin(t * 0.9 + p.t * 2) * 8;
          const tilt = Math.sin(t * 0.7 + p.t) * 0.25;
          // The string runs down and away to someone on the dunes.
          ctx.globalAlpha = 0.35;
          ctx.strokeStyle = "#ffffff";
          ctx.lineWidth = 0.6;
          ctx.beginPath();
          ctx.moveTo(bx, by + p.s);
          ctx.quadraticCurveTo(bx - 30, by + 160, bx - 60 + p.t * 10, H * 0.72);
          ctx.stroke();
          ctx.save();
          ctx.translate(bx, by);
          ctx.rotate(tilt);
          ctx.globalAlpha = 0.95;
          ctx.fillStyle = p.c;
          ctx.beginPath();
          ctx.moveTo(0, -p.s);
          ctx.lineTo(p.s * 0.75, 0);
          ctx.lineTo(0, p.s);
          ctx.lineTo(-p.s * 0.75, 0);
          ctx.closePath();
          ctx.fill();
          ctx.globalAlpha = 0.5;
          ctx.strokeStyle = "#fff";
          ctx.beginPath();
          ctx.moveTo(0, -p.s);
          ctx.lineTo(0, p.s);
          ctx.moveTo(-p.s * 0.75, 0);
          ctx.lineTo(p.s * 0.75, 0);
          ctx.stroke();
          ctx.restore();
        } else if (w === "colour") {
          p.x += p.vx * dt;
          p.y += p.vy * dt;
          if (p.y < H * 0.15 || p.x < -150 || p.x > W + 150) parts[i] = spawn(false);
          if (p.t) {
            const g = ctx.createRadialGradient(p.x, p.y, 0, p.x, p.y, p.s);
            g.addColorStop(0, p.c);
            g.addColorStop(1, clear(p.c));
            ctx.globalAlpha = p.a;
            ctx.fillStyle = g;
            ctx.fillRect(p.x - p.s, p.y - p.s, p.s * 2, p.s * 2);
          } else {
            ctx.globalAlpha = p.a;
            ctx.fillStyle = p.c;
            ctx.fillRect(p.x, p.y, p.s, p.s);
          }
        } else if (w === "confetti") {
          p.x += (p.vx + Math.sin(t * 1.3 + p.t) * 14) * dt;
          p.y += p.vy * dt;
          if (p.y > H + 10) parts[i] = spawn(false);
          ctx.save();
          ctx.translate(p.x, p.y);
          ctx.rotate(t * 2 + p.t);
          ctx.scale(Math.cos(t * 4 + p.t), 1); // the flutter of a flipping paper
          ctx.globalAlpha = p.a;
          ctx.fillStyle = p.c;
          ctx.fillRect(-p.s / 2, -p.s * 0.3, p.s, p.s * 0.6);
          ctx.restore();
        } else if (w === "launch") {
          p.life -= dt;
          p.t += dt;
          if (p.life <= 0 || p.y < -60) {
            parts.splice(i, 1);
            continue;
          }
          const px = p.x, py = p.y;
          p.vy -= 26 * dt; // accelerating away
          p.x += p.vx * dt;
          p.y += p.vy * dt;
          // Exhaust trail: a fading line from the pad to the rocket.
          const g = ctx.createLinearGradient(p.x, p.y, p.x, Math.min(H, p.y + 160));
          g.addColorStop(0, "rgba(255,210,150,0.7)");
          g.addColorStop(1, "rgba(255,210,150,0)");
          ctx.strokeStyle = g;
          ctx.lineWidth = 2;
          ctx.beginPath();
          ctx.moveTo(p.x, p.y);
          ctx.lineTo(px - p.vx * 0.2, Math.min(H, p.y + 160));
          ctx.stroke();
          const glow = ctx.createRadialGradient(p.x, p.y, 0, p.x, p.y, 10);
          glow.addColorStop(0, "rgba(255,240,210,1)");
          glow.addColorStop(1, "rgba(255,200,120,0)");
          ctx.globalAlpha = Math.min(1, p.life);
          ctx.fillStyle = glow;
          ctx.fillRect(p.x - 10, p.y - 10, 20, 20);
          void py;
        } else if (w === "fireworks") {
          p.life -= dt;
          if (p.life <= 0) {
            parts.splice(i, 1);
            continue;
          }
          p.vx *= 1 - 1.2 * dt;
          p.vy = p.vy * (1 - 1.2 * dt) + 40 * dt;
          p.x += p.vx * dt;
          p.y += p.vy * dt;
          ctx.globalAlpha = Math.min(1, p.life / 0.8);
          ctx.fillStyle = p.c;
          ctx.fillRect(p.x, p.y, p.s, p.s);
        } else if (w === "sand") {
          p.x += p.vx * gust * dt * (world.storm ? 0.55 : 1); // a slow storm: it settles you, not startles you
          p.y += Math.sin(t * 1.5 + p.t) * 6 * dt;
          if (p.x > W + 10) parts[i] = spawn(false);
          ctx.globalAlpha = p.a * Math.min(1, gust);
          ctx.fillStyle = p.c;
          ctx.fillRect(p.x, p.y, p.s * 2.4, p.s * 0.7);
        }
      }
      for (let i = 0; i < rain.length; i++) {
        const p = rain[i];
        p.x += p.vx * dt;
        p.y += p.vy * dt;
        if (p.y > H) rain[i] = spawn(false, "rain");
        ctx.globalAlpha = p.a;
        ctx.strokeStyle = p.c;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(p.x, p.y);
        ctx.lineTo(p.x + p.vx * 0.02, p.y - p.s);
        ctx.stroke();
      }
      ctx.globalAlpha = 1;

      if (layers.length) {
        drawWormsign(ctx, wormsign, busyRef.current, ridgeOf(2), W, dt, world.dunes[2], world.crest, world.light.x * W);
      }
      if (walkers.length && !drawWalkers(ctx, walkers, dt, world.light.x * W, R)) walkers = [];
      fliers = fliers.filter((f) => drawFlier(ctx, f, dt, t));
      if (overlay.storm) drawStorm(ctx, storm, t, dt, W, H, R);
      ctx.globalAlpha = 1;
    };

    if (api) {
      api.current = {
        poke(x, y) {
          if (reduced || !layers.length) return;
          const ridges = layers.map((_, i) => ridgeOf(i)(x));
          if (y < ridges[0] - 3) {
            if (fliers.length < 3) fliers.push(spawnFlier(x, y, W, H));
            return;
          }
          // Walk on a ridge you can see: the far one above the composer, the near one below it.
          const i = y < H - 250 ? 0 : 2;
          if (walkers.length >= 6) walkers = walkers.slice(2);
          walkers.push(...spawnWalkers(ridgeOf(i), x, [0.6, 0.85, 1.25][i], W, R));
        },
      };
    }

    const resize = () => {
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      W = window.innerWidth;
      H = window.innerHeight;
      canvas.width = W * dpr;
      canvas.height = H * dpr;
      paintStatic();
      seed();
      draw(performance.now() / 1000, 0);
    };

    resize();
    window.addEventListener("resize", resize);
    const start = () => {
      cancelAnimationFrame(raf);
      if (!reduced && !document.hidden && !paused) {
        last = performance.now();
        raf = requestAnimationFrame(frame);
      }
    };
    document.addEventListener("visibilitychange", start);
    start();
    return () => {
      if (api) api.current = null;
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", resize);
      document.removeEventListener("visibilitychange", start);
    };
  }, [world, api, paused, clearSky]);

  return <canvas className="scene" ref={ref} aria-hidden />;
}

/** The dune in front of the worm: the maw sits sunk into its crest. */
export function ForeDune({ world }: { world: World }) {
  const [w, setW] = useState(() => window.innerWidth);
  useEffect(() => {
    const on = () => setW(window.innerWidth);
    window.addEventListener("resize", on);
    return () => window.removeEventListener("resize", on);
  }, []);
  const h = CREST + 40;
  const { fill, crest } = useMemo(() => {
    // A broad hump whose top, at the centre, is exactly CREST px above the bottom:
    // the maw breaks through there. The sides fall away unevenly, like real dunes.
    const pts: string[] = [];
    for (let x = 0; x <= w; x += 8) {
      const u = (x / w) * 2 - 1; // -1..1
      const y = h - CREST + 30 * u * u + 9 * Math.sin(u * 2.6 + 0.8) * Math.abs(u);
      pts.push(`${x},${y.toFixed(1)}`);
    }
    const line = `M${pts.join(" L")}`;
    return { crest: line, fill: `${line} L${w},${h} L0,${h} Z` };
  }, [w, h]);
  return (
    <svg className="foredune" width={w} height={h} viewBox={`0 0 ${w} ${h}`} aria-hidden>
      <defs>
        <linearGradient id="fd-fill" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor={world.front[0]} />
          <stop offset="1" stopColor={world.front[1]} />
        </linearGradient>
        <linearGradient id="fd-crest" x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor={world.crest} stopOpacity="0.2" />
          <stop offset="0.5" stopColor={world.crest} stopOpacity="1" />
          <stop offset="1" stopColor={world.crest} stopOpacity="0.2" />
        </linearGradient>
      </defs>
      <path d={fill} fill="url(#fd-fill)" />
      <path d={crest} fill="none" stroke="url(#fd-crest)" strokeWidth="1.5" />
    </svg>
  );
}
