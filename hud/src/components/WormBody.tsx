/**
 * The worm's body: the ridged, leaning column under the maw, as in the
 * reference (a giant sandworm standing out of a sandstorm, sand streaming off
 * its lip). Hidden below the burrow floor at rest; it shows when the worm
 * rises to stand while Jarvis speaks (App sets data-stand on the HUD).
 *
 * Static SVG, drawn once. The only motion is CSS on transform and opacity:
 * the stand itself (a spring), a slow sway, and grains pouring off the lip.
 */

/** Apple-style spring offset (1 → 0), the same model wormRise uses. */
function springOffset(t: number, duration: number, bounce: number): number {
  const w0 = (2 * Math.PI) / duration;
  const zeta = 1 - bounce;
  const wd = w0 * Math.sqrt(1 - zeta * zeta);
  return Math.exp(-zeta * w0 * t) * (Math.cos(wd * t) + ((zeta * w0) / wd) * Math.sin(wd * t));
}

/** The rise as a CSS linear() easing: spring { duration 0.6, bounce 0.2 }, settled by 690 ms. */
export const STAND_MS = 690;
export const STAND_EASE = (() => {
  const n = 40;
  const total = STAND_MS / 1000;
  const pts: string[] = [];
  for (let i = 0; i <= n; i++) {
    const p = i === n ? 1 : 1 - springOffset((i / n) * total, 0.6, 0.2);
    pts.push(p.toFixed(4));
  }
  return `linear(${pts.join(", ")})`;
})();

const RIDGES = 21;
// Uneven ring spacing, fixed so every render matches: hide, not coins.
const SPACING = [1, 0.8, 1.15, 0.9, 1.05, 0.75, 1.2, 0.95, 0.85, 1.1, 1, 0.8, 1.15, 0.9, 1.05, 0.85, 1.1, 0.95, 1, 0.9, 1.1];

/** `width`: the column's width at the top, in px (narrower than the maw). */
export function WormBody({ width }: { width: number }) {
  const W = 100;
  const H = 230;
  const lean = 9; // the base sits right of the head, like the reference's slight lean
  const top = 22; // the column starts behind the maw's middle, so there's never a gap
  const half0 = 37;
  const half1 = 44;
  const xl = (y: number) => 50 - half0 - ((half1 - half0) * (y - top)) / (H - top) + (lean * (y - top)) / (H - top);
  const xr = (y: number) => 50 + half0 + ((half1 - half0) * (y - top)) / (H - top) + (lean * (y - top)) / (H - top);
  const outline = `M${xl(top)},${top} L${xr(top)},${top} L${xr(H)},${H} L${xl(H)},${H} Z`;
  const unit = (H - top - 10) / SPACING.reduce((a, b) => a + b, 0);
  let acc = top + 10;
  const ridges = Array.from({ length: RIDGES }, (_, i) => {
    const y = acc;
    acc += SPACING[i] * unit;
    const a = xl(y);
    const b = xr(y);
    const sag = 4.5 + i * 0.15; // seen from a little below: each ring bows downward
    const tilt = (i % 3) - 1; // rings sit a touch askew
    return {
      y,
      d: `M${a},${y + tilt} Q${(a + b) / 2},${y + sag} ${b},${y - tilt}`,
      lit: `M${a + 3},${y + tilt + 1.8} Q${(a + b) / 2 - 6},${y + sag + 1.8} ${b - 10},${y - tilt + 1.6}`,
    };
  });
  const h = (width * H) / W;
  return (
    <div className="worm-body" style={{ width, height: h, marginLeft: -width / 2 }} aria-hidden>
      <svg viewBox={`0 0 ${W} ${H}`} width={width} height={h}>
        <defs>
          {/* Round, lit from the upper left like the maw's lip. */}
          <linearGradient id="wb-round" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0" stopColor="rgb(34,20,10)" />
            <stop offset="0.22" stopColor="rgb(120,80,44)" />
            <stop offset="0.38" stopColor="rgb(170,124,78)" />
            <stop offset="0.62" stopColor="rgb(104,68,38)" />
            <stop offset="1" stopColor="rgb(26,15,8)" />
          </linearGradient>
          {/* The maw shades the top of the column; lower down it fades into the haze and the sand. */}
          <linearGradient id="wb-haze" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="rgb(12,6,3)" stopOpacity="0.85" />
            <stop offset="0.3" stopColor="rgb(12,6,3)" stopOpacity="0" />
            <stop offset="0.7" stopColor="rgb(214,176,124)" stopOpacity="0" />
            <stop offset="1" stopColor="rgb(214,176,124)" stopOpacity="0.55" />
          </linearGradient>
          <clipPath id="wb-clip">
            <path d={outline} />
          </clipPath>
        </defs>
        <path d={outline} fill="url(#wb-round)" />
        <g clipPath="url(#wb-clip)" fill="none" strokeLinecap="round">
          {ridges.map((r, i) => (
            <g key={i}>
              <path d={r.d} stroke="rgba(16,8,3,0.62)" strokeWidth="1.9" />
              <path d={r.lit} stroke="rgba(230,190,136,0.24)" strokeWidth="0.9" />
            </g>
          ))}
          {/* Grit and old scars along the hide. */}
          <path d={`M${xl(60) + 8},60 l2,40 M${xr(110) - 12},110 l-1,34 M${xl(150) + 14},150 l1,30`} stroke="rgba(30,16,8,0.4)" strokeWidth="1" />
          {/* A thin rim of light down the lit flank. */}
          <path d={`M${xl(top) + 2.5},${top} L${xl(H) + 2.5},${H}`} stroke="rgba(236,200,150,0.22)" strokeWidth="1.4" />
          <rect x="0" y="0" width={W} height={H} fill="url(#wb-haze)" />
        </g>
      </svg>
      {/* Sand streaming off the lip and down the flanks. */}
      <span className="worm-pour left" />
      <span className="worm-pour right" />
    </div>
  );
}
