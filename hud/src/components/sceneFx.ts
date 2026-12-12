/**
 * Effects painted into the scene canvas (components/Scene.tsx):
 *   - moon phase and drifting clouds (the live sky, themes/live.ts)
 *   - lightning in a real storm
 *   - wormsign: a ripple running under the dunes while Jarvis works
 *   - walkers: two cloaked figures crossing a dune in an irregular, rhythm-breaking
 *     sand-walk, when you click the sand
 *   - a winged flier that lifts off and away when you click the sky
 *
 * All are drawn as silhouettes in the world's own colours. Reduced motion skips them.
 */

export type Ridge = (x: number) => number;

// ---------------------------------------------------------------- moon

/** Darken the unlit part of a moon disc already painted at (x, y). `phase`: 0 new, 0.5 full. */
export function shadeMoon(g: CanvasRenderingContext2D, x: number, y: number, r: number, phase: number, skyColor: string) {
  const lit = (1 - Math.cos(phase * Math.PI * 2)) / 2; // 0 new .. 1 full
  if (lit > 0.97) return;
  const side = phase < 0.5 ? -1 : 1; // waxing: lit on the right, so the shadow sits left
  g.save();
  g.beginPath();
  g.arc(x, y, r + 0.5, 0, Math.PI * 2);
  g.clip();
  g.globalAlpha = 0.9;
  g.fillStyle = skyColor;
  g.beginPath();
  g.arc(x + side * r * 2 * lit, y, r * 1.02, 0, Math.PI * 2);
  g.fill();
  g.restore();
}

// ---------------------------------------------------------------- clouds

export interface Cloud {
  sprite: HTMLCanvasElement;
  x: number;
  y: number;
  w: number;
  speed: number;
}

/** Soft clouds as cached sprites; `amount` 0..1. Dark and heavy when it rains. */
export function makeClouds(W: number, H: number, amount: number, rain: boolean, light: boolean, rnd: () => number): Cloud[] {
  const n = Math.round(amount * 9);
  const out: Cloud[] = [];
  const tint = rain ? "120,128,140" : light ? "255,255,255" : "150,160,190";
  const alpha = rain ? 0.55 : light ? 0.6 : 0.28;
  for (let i = 0; i < n; i++) {
    const w = W * (0.35 + rnd() * 0.4);
    const h = w * 0.32;
    const c = document.createElement("canvas");
    c.width = Math.ceil(w);
    c.height = Math.ceil(h);
    const g = c.getContext("2d")!;
    for (let k = 0; k < 7; k++) {
      const cx = w * (0.15 + rnd() * 0.7);
      const cy = h * (0.45 + rnd() * 0.25);
      const r = h * (0.25 + rnd() * 0.3);
      const grad = g.createRadialGradient(cx, cy, 0, cx, cy, r);
      grad.addColorStop(0, `rgba(${tint},${alpha})`);
      grad.addColorStop(1, `rgba(${tint},0)`);
      g.fillStyle = grad;
      g.fillRect(0, 0, w, h);
    }
    out.push({ sprite: c, x: rnd() * (W + w) - w, y: H * (0.02 + rnd() * 0.45) - h / 2, w, speed: 4 + rnd() * 8 });
  }
  return out;
}

export function drawClouds(ctx: CanvasRenderingContext2D, clouds: Cloud[], W: number, dt: number) {
  for (const c of clouds) {
    c.x += c.speed * dt;
    if (c.x > W) c.x = -c.w;
    ctx.drawImage(c.sprite, c.x, c.y);
  }
}

// ---------------------------------------------------------------- lightning

export interface Storm {
  next: number;
  flash: number; // seconds left on the current flash
  bolt: [number, number][] | null;
}

/** At most one strike every few seconds; a soft flash, never a strobe. */
export function drawStorm(ctx: CanvasRenderingContext2D, s: Storm, t: number, dt: number, W: number, H: number, rnd: () => number) {
  if (t > s.next) {
    s.next = t + 5 + rnd() * 7;
    s.flash = 0.28;
    let x = W * (0.1 + rnd() * 0.8);
    let y = 0;
    const pts: [number, number][] = [[x, y]];
    while (y < H * 0.5) {
      x += (rnd() - 0.5) * 40;
      y += 18 + rnd() * 26;
      pts.push([x, y]);
    }
    s.bolt = pts;
  }
  if (s.flash <= 0) return;
  s.flash -= dt;
  const a = Math.max(0, s.flash / 0.28);
  ctx.globalAlpha = 0.22 * a;
  ctx.fillStyle = "#dfe8ff";
  ctx.fillRect(0, 0, W, H);
  if (s.bolt) {
    ctx.globalAlpha = 0.85 * a;
    ctx.strokeStyle = "#f4f7ff";
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    s.bolt.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
    ctx.stroke();
  }
  ctx.globalAlpha = 1;
}

// ---------------------------------------------------------------- wormsign

export interface Wormsign {
  amount: number; // eased 0..1 with the busy state
  x: number;
  dir: 1 | -1;
  trail: { x: number; age: number }[];
}

/**
 * Something big moving under the near dune: a travelling swell in the crest with
 * a wake of ripples behind it, running in toward the maw and starting over.
 */
export function drawWormsign(
  ctx: CanvasRenderingContext2D, ws: Wormsign, busy: boolean, ridge: Ridge, W: number, dt: number,
  fill: string, crest: string, lightX = W * 0.8,
) {
  ws.amount += ((busy ? 1 : 0) - ws.amount) * (1 - Math.exp(-dt * 3));
  if (ws.amount < 0.01) {
    ws.trail.length = 0;
    return;
  }
  const speed = W * 0.11;
  ws.x += ws.dir * speed * dt;
  const target = W * 0.5;
  if ((ws.dir === -1 && ws.x < target + 40) || (ws.dir === 1 && ws.x > target - 40)) {
    // Dives under the maw; the next one comes from the other side.
    ws.dir = ws.dir === 1 ? -1 : 1;
    ws.x = ws.dir === -1 ? W + 60 : -60;
    ws.trail.length = 0;
  }
  if (!ws.trail.length || Math.abs(ws.trail[ws.trail.length - 1].x - ws.x) > 14) ws.trail.push({ x: ws.x, age: 0 });
  // The wake: short crescents on the crest, fading as they age.
  for (const r of ws.trail) r.age += dt;
  while (ws.trail.length && ws.trail[0].age > 1.6) ws.trail.shift();
  ctx.strokeStyle = crest;
  ctx.lineWidth = 1;
  for (const r of ws.trail) {
    const a = (1 - r.age / 1.6) * 0.6 * ws.amount;
    if (a <= 0) continue;
    ctx.globalAlpha = a;
    const y = ridge(r.x) + 3 + r.age * 3;
    ctx.beginPath();
    ctx.ellipse(r.x, y, 10 + r.age * 16, 2 + r.age * 1.5, 0, Math.PI * 1.05, Math.PI * 1.95);
    ctx.stroke();
  }
  // The swell itself: the crest bulges up over the moving body.
  const amp = 13 * ws.amount;
  const width = 30;
  const x0 = ws.x - width * 2.6;
  const x1 = ws.x + width * 2.6;
  const body = new Path2D();
  body.moveTo(x0, ridge(x0) + 2);
  for (let x = x0; x <= x1; x += 3) {
    const u = (x - ws.x) / width;
    body.lineTo(x, ridge(x) - amp * Math.exp(-u * u));
  }
  body.lineTo(x1, ridge(x1) + 2);
  body.closePath();
  ctx.globalAlpha = 1;
  ctx.fillStyle = fill;
  ctx.fill(body);
  // Light from the sun's side, shadow on the far flank: it reads as a hump.
  const sunLeft = lightX < ws.x;
  const shade = ctx.createLinearGradient(ws.x - width, 0, ws.x + width, 0);
  shade.addColorStop(0, sunLeft ? "rgba(255,240,215,0.32)" : "rgba(0,0,0,0.3)");
  shade.addColorStop(0.5, "rgba(0,0,0,0)");
  shade.addColorStop(1, sunLeft ? "rgba(0,0,0,0.3)" : "rgba(255,240,215,0.32)");
  ctx.globalAlpha = ws.amount;
  ctx.fillStyle = shade;
  ctx.fill(body);
  ctx.strokeStyle = crest;
  ctx.globalAlpha = 0.8 * ws.amount;
  ctx.lineWidth = 1.2;
  ctx.beginPath();
  for (let x = x0; x <= x1; x += 3) {
    const u = (x - ws.x) / width;
    const y = ridge(x) - amp * Math.exp(-u * u);
    if (x === x0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  }
  ctx.stroke();
  // Sand thrown off the leading edge of the swell.
  ctx.fillStyle = crest;
  const lead = ws.x + ws.dir * width * 0.9;
  for (let i = 0; i < 7; i++) {
    const k = (ws.x * 0.37 + i * 13.7) % 1;
    const px = lead + ws.dir * k * 18;
    const py = ridge(px) - amp * 0.6 - k * 10 - i;
    ctx.globalAlpha = (1 - k) * 0.8 * ws.amount;
    ctx.fillRect(px, py, 1.4, 1.4);
  }
  ctx.globalAlpha = 1;
}

// ---------------------------------------------------------------- walkers

export interface Walker {
  ridge: Ridge;
  x: number;
  dir: 1 | -1;
  h: number; // figure height
  age: number;
  life: number;
  step: number; // 0..1 progress through the current step
  stepLen: number; // seconds this step takes
  pause: number; // seconds left standing still (breaks the rhythm)
  lean: number;
}

/** Two cloaked figures, one a little ahead, walking off toward the nearer edge. */
export function spawnWalkers(ridge: Ridge, x: number, scale: number, W: number, rnd: () => number): Walker[] {
  const dir: 1 | -1 = x < W / 2 ? -1 : 1;
  const base = 22 * scale;
  const make = (dx: number, h: number): Walker => ({
    ridge, x: x + dx, dir, h, age: 0, life: 9, step: rnd(), stepLen: 0.45, pause: 0, lean: 0,
  });
  return [make(0, base), make(-dir * base * 0.9, base * 0.9)];
}

function silhouette(ctx: CanvasRenderingContext2D, x: number, y: number, h: number, dir: number, stride: number, lean: number) {
  const w = h * 0.34;
  ctx.save();
  ctx.translate(x, y);
  ctx.rotate(lean * dir);
  // Legs, under the hem.
  ctx.lineWidth = Math.max(1, h * 0.07);
  ctx.lineCap = "round";
  ctx.beginPath();
  ctx.moveTo(-w * 0.12, -h * 0.26);
  ctx.lineTo(-w * 0.12 + stride * h * 0.16 * dir, 0);
  ctx.moveTo(w * 0.12, -h * 0.26);
  ctx.lineTo(w * 0.12 - stride * h * 0.16 * dir, 0);
  ctx.stroke();
  // Cloak: narrow shoulders, wide hem that trails behind.
  ctx.beginPath();
  ctx.moveTo(-w * 0.42, -h * 0.78);
  ctx.quadraticCurveTo(-w * 0.62, -h * 0.4, -w * 0.62 - dir * h * 0.06, -h * 0.2);
  ctx.lineTo(w * 0.62 - dir * h * 0.06, -h * 0.22);
  ctx.quadraticCurveTo(w * 0.6, -h * 0.4, w * 0.42, -h * 0.78);
  ctx.closePath();
  ctx.fill();
  // Hood, peaked and tipped forward.
  ctx.beginPath();
  ctx.ellipse(dir * h * 0.02, -h * 0.86, w * 0.36, h * 0.13, 0, 0, Math.PI * 2);
  ctx.fill();
  ctx.beginPath();
  ctx.moveTo(-w * 0.3, -h * 0.9);
  ctx.quadraticCurveTo(-dir * w * 0.1, -h * 1.08, -dir * w * 0.42, -h * 1.02);
  ctx.lineTo(w * 0.3, -h * 0.86);
  ctx.closePath();
  ctx.fill();
  ctx.restore();
}

/** Returns false once every walker has gone. */
export function drawWalkers(ctx: CanvasRenderingContext2D, ws: Walker[], dt: number, lightX: number, rnd: () => number): boolean {
  let alive = false;
  for (const w of ws) {
    w.age += dt;
    if (w.age > w.life) continue;
    alive = true;
    if (w.pause > 0) {
      w.pause -= dt;
    } else {
      w.step += dt / w.stepLen;
      if (w.step >= 1) {
        // Sand-walk: no two steps alike, and now and then a stop, so nothing
        // under the sand hears a rhythm.
        w.step = 0;
        w.stepLen = 0.3 + rnd() * 0.55;
        if (rnd() < 0.18) w.pause = 0.3 + rnd() * 0.8;
      }
      // Weight moves mostly in the middle of a step.
      const push = Math.sin(w.step * Math.PI);
      w.x += w.dir * w.h * 0.9 * push * (dt / w.stepLen) * 0.5;
    }
    const y = w.ridge(w.x);
    const fade = Math.min(1, w.age / 0.4, (w.life - w.age) / 1);
    const stride = w.pause > 0 ? 0 : Math.sin(w.step * Math.PI * 2);
    // Long shadow on the sand, thrown away from the sun or moon.
    const away = w.x < lightX ? -1 : 1;
    ctx.globalAlpha = 0.35 * fade;
    ctx.fillStyle = "#000";
    ctx.beginPath();
    ctx.ellipse(w.x + away * w.h * 0.7, y + 1, w.h * 0.75, w.h * 0.07, 0, 0, Math.PI * 2);
    ctx.fill();
    ctx.globalAlpha = 0.92 * fade;
    ctx.fillStyle = "#0a0604";
    ctx.strokeStyle = "#0a0604";
    silhouette(ctx, w.x, y - Math.abs(stride) * w.h * 0.03, w.h, w.dir, stride, w.pause > 0 ? 0 : 0.08);
  }
  ctx.globalAlpha = 1;
  return alive;
}

// ---------------------------------------------------------------- flier

export interface Flier {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
  age: number;
  life: number;
  dir: 1 | -1;
}

export function spawnFlier(x: number, y: number, W: number, H: number): Flier {
  const dir: 1 | -1 = x < W / 2 ? -1 : 1;
  return { x0: x, y0: y, x1: x + dir * W * 0.55, y1: Math.max(-40, y - H * 0.35), age: 0, life: 3.2, dir };
}

/** A small winged craft: lifts in place, banks, then dwindles into the distance. */
export function drawFlier(ctx: CanvasRenderingContext2D, f: Flier, dt: number, t: number): boolean {
  f.age += dt;
  if (f.age > f.life) return false;
  const p = f.age / f.life;
  const e = p * p * (3 - 2 * p); // smoothstep: eases out of the hover, then away
  const x = f.x0 + (f.x1 - f.x0) * e;
  const y = f.y0 + (f.y1 - f.y0) * e - Math.sin(p * Math.PI) * 18;
  const s = 1 - 0.85 * e; // shrinking with distance
  const fade = Math.min(1, f.age / 0.25, (1 - p) / 0.3);
  ctx.save();
  ctx.translate(x, y);
  ctx.scale(s * f.dir, s);
  ctx.rotate(-0.12 * e);
  ctx.globalAlpha = fade;
  ctx.fillStyle = "#0b0807";
  // Two pairs of long wings, beating fast enough to blur.
  const beat = Math.sin(t * 55);
  for (const [ox, len] of [[-6, 34], [8, 30]] as const) {
    for (const up of [1, -1]) {
      ctx.save();
      ctx.translate(ox, -3);
      ctx.rotate(up * (0.18 + 0.32 * beat));
      ctx.globalAlpha = fade * 0.55;
      ctx.beginPath();
      ctx.ellipse(0, -up * len * 0.45, 3.2, len * 0.5, 0, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
    }
  }
  // Body: a long hull with a rounded cockpit and a tapering tail.
  ctx.globalAlpha = fade;
  ctx.beginPath();
  ctx.moveTo(26, 0);
  ctx.quadraticCurveTo(24, -7, 12, -7);
  ctx.lineTo(-20, -3);
  ctx.lineTo(-34, -1);
  ctx.lineTo(-34, 1);
  ctx.lineTo(-20, 3);
  ctx.lineTo(12, 6);
  ctx.quadraticCurveTo(24, 6, 26, 0);
  ctx.fill();
  // Engine glow at the tail.
  ctx.globalAlpha = fade * 0.8;
  ctx.fillStyle = "#ffb36b";
  ctx.beginPath();
  ctx.arc(-34, 0, 1.8, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();
  return true;
}
