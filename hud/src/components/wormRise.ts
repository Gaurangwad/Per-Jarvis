/**
 * Clap summon with the maw orb: the worm surfaces the way sandworms do.
 *   1. Wormsign: ripples run out across the sand and a mound swells and trembles.
 *   2. Eruption: the maw bursts up through the mound, throwing sand.
 *   3. Sand pours off its lip, falling back to the dunes, as the maw opens.
 *
 * Only for the clap summon, a rare moment that can carry delight. Hotkey and
 * API summons stay instant (keyboard actions are never animated). The input
 * has focus from the first frame, so none of this blocks typing.
 *
 * Timeline (0 = clap heard)
 *   ripples  decoration    0 / 110 ms   520 ms  two rings run outward on the sand
 *   mound    support       0 ms        1000 ms  swells and trembles (0-300), bursts and fades (300-1000)
 *   worm     lead        300 ms         690 ms  rises on a spring (duration 0.6, bounce 0.3), -6 deg twist to 0
 *   thrown   decoration  380-460 ms             grains on ballistic arcs from the break
 *   dust     decoration  380 ms         800 ms  a dome of dust swells and fades
 *   pour     decoration  450-1350 ms            grains trickle off the lip and fall to the sand
 *   maw      support     550-1500 ms            opens wide, churns, settles (drawn in orbMaw)
 *   panel    support     520 ms         400 ms  grows out of the maw (CSS, see app.css)
 *
 * WAAPI keeps it on the compositor (transform and opacity only); grain arcs are
 * sampled from real gravity rather than an easing guess. The returned function
 * cancels everything, so a dismiss or a re-summon mid-flight never stacks.
 */

/** Seconds before the worm breaks the surface. orbMaw times the maw from this too. */
export const WORMSIGN = 0.3;

/** Apple-style spring (SwiftUI convention): offset from 1 to 0 over time. */
function springOffset(t: number, duration: number, bounce: number): number {
  const w0 = (2 * Math.PI) / duration;
  const zeta = 1 - bounce;
  const wd = w0 * Math.sqrt(1 - zeta * zeta);
  return Math.exp(-zeta * w0 * t) * (Math.cos(wd * t) + ((zeta * w0) / wd) * Math.sin(wd * t));
}

const RISE = { duration: 0.6, bounce: 0.3 };
const GRAVITY = 900; // px/s²
const EASE_OUT = "cubic-bezier(0.23, 1, 0.32, 1)"; // --ease-out
const SAND = ["rgb(226,190,138)", "rgb(196,152,100)", "rgb(150,108,66)"];
const SNOW = ["oklch(0.98 0.01 250)", "oklch(0.92 0.03 250)", "oklch(0.85 0.04 255)"];

/**
 * `sink`: how far the worm's bottom sits below the sand line once risen (the maw
 * rests half-buried in the dune). The sand element marks the sand line.
 */
export function rise(worm: HTMLElement, sand: HTMLElement, wormSize: number, sink = 0): () => void {
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const anims: Animation[] = [];
  const spawned: HTMLElement[] = [];
  const ms = (s: number) => s * 1000;

  if (reduced) {
    // Collapse to a fade: no movement, no sand.
    anims.push(worm.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 200, easing: EASE_OUT }));
    return () => anims.forEach((a) => a.cancel());
  }

  const add = (cls: string) => {
    const el = document.createElement("span");
    el.className = cls;
    sand.append(el);
    spawned.push(el);
    return el;
  };

  /** One grain on a ballistic arc from (x0, y0) px relative to the horizon centre. */
  const grain = (x0: number, y0: number, vx: number, vy: number, delay: number) => {
    const g = add("sand-grain");
    const size = 1.4 + Math.random() * 1.8;
    g.style.width = g.style.height = `${size}px`;
    // Winter worlds throw snow: the sand layer carries data-frost.
    const palette = sand.dataset.frost ? SNOW : SAND;
    g.style.background = palette[Math.floor(Math.random() * palette.length)];
    // Time to fall back to the sand (y = 0): solve y0 - vy t + g t²/2 = 0.
    const flight = (vy + Math.sqrt(vy * vy - 2 * GRAVITY * y0)) / GRAVITY;
    const n = 12;
    const keys: Keyframe[] = [];
    for (let k = 0; k <= n; k++) {
      const t = (k / n) * flight;
      const x = x0 + vx * t;
      const y = y0 - vy * t + 0.5 * GRAVITY * t * t;
      keys.push({ transform: `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px)`, opacity: k === n ? 0 : 1 });
    }
    // "forwards" only: before its delay a grain stays hidden (CSS opacity 0), not hanging in the air.
    anims.push(g.animate(keys, { duration: ms(flight), delay, easing: "linear", fill: "forwards" }));
  };

  // ---- 1. Wormsign ---------------------------------------------------------------------
  [0, 110].forEach((delay) => {
    const ring = add("sand-ripple");
    anims.push(
      ring.animate(
        [
          { transform: "scale(0.3)", opacity: 0 },
          { transform: "scale(0.7)", opacity: 0.7, offset: 0.35 },
          { transform: "scale(1.35)", opacity: 0 },
        ],
        { duration: 520, delay, easing: EASE_OUT, fill: "both" },
      ),
    );
  });

  const mound = add("sand-mound");
  anims.push(
    mound.animate(
      [
        { transform: "translateX(0) scale(0.4, 0.2)", opacity: 0 },
        { transform: "translateX(-1px) scale(0.75, 0.6)", opacity: 0.8, offset: 0.12 },
        { transform: "translateX(1px) scale(0.85, 0.72)", opacity: 0.9, offset: 0.18 },
        { transform: "translateX(-1px) scale(0.95, 0.85)", opacity: 0.9, offset: 0.24 },
        { transform: "translateX(0) scale(1, 1)", opacity: 0.95, offset: 0.3 }, // the worm breaks through here
        { transform: "translateX(0) scale(1.45, 0.7)", opacity: 0 },
      ],
      { duration: 1000, easing: "linear", fill: "both" },
    ),
  );

  // ---- 2. Eruption -----------------------------------------------------------------------
  const total = RISE.duration * 1.15; // the spring has settled to <0.5 px by here
  const steps = Math.round(total * 60);
  const frames: Keyframe[] = [];
  for (let i = 0; i <= steps; i++) {
    const p = i === steps ? 0 : springOffset((i / steps) * total, RISE.duration, RISE.bounce);
    frames.push({ transform: `translateY(${(p * 110).toFixed(2)}%) rotate(${(p * -6).toFixed(2)}deg)` });
  }
  anims.push(worm.animate(frames, { duration: ms(total), delay: ms(WORMSIGN), easing: "linear", fill: "backwards" }));

  const dust = add("sand-dome");
  anims.push(
    dust.animate(
      [
        { transform: "scale(0.3, 0.15)", opacity: 0 },
        { transform: "scale(0.8, 0.75)", opacity: 0.85, offset: 0.3 },
        { transform: "scale(1.2, 1)", opacity: 0 },
      ],
      { duration: 800, delay: 380, easing: EASE_OUT, fill: "both" },
    ),
  );

  for (let i = 0; i < 18; i++) {
    const angle = ((Math.random() - 0.5) * 2 * 65 * Math.PI) / 180; // within 65° of straight up
    const speed = 160 + Math.random() * 130;
    grain((Math.random() - 0.5) * wormSize * 0.6, 0, Math.sin(angle) * speed, Math.cos(angle) * speed, 380 + Math.random() * 80);
  }

  // ---- 3. Sand pours off the lip ----------------------------------------------------------
  const r = wormSize / 2 - 4;
  for (let i = 0; i < 30; i++) {
    // Mostly from the sides and lower rim, where sand would slide off a rising mouth.
    const a = (Math.random() * 0.8 + 0.1) * Math.PI; // 18°..162°, measured from the right, going down
    const side = Math.random() < 0.5 ? -1 : 1;
    const x = Math.cos(a) * r * side;
    const y = Math.min(-4, -wormSize / 2 + sink + Math.sin(a) * r * 0.6 - Math.random() * r * 0.4);
    grain(x, y, Math.cos(a) * side * (8 + Math.random() * 18), Math.random() * 20, 450 + Math.random() * 900);
  }

  const cleanup = () => spawned.forEach((el) => el.remove());
  Promise.all(anims.map((a) => a.finished)).then(cleanup, () => {});

  return () => {
    anims.forEach((a) => a.cancel());
    cleanup();
  };
}
