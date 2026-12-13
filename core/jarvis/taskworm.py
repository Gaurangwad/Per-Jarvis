"""The taskbar worm: a small sandworm that crawls along the taskbar while Jarvis rests.

Pure numpy, no window code: `Worm` holds where the worm is and what it's doing,
`render()` paints one frame as premultiplied BGRA for a layered window.

It moves like a sandworm: humps of its ridged body arch out of a thin trail of
sand and slide back under, the maw leading. Now and then it rests; for a long
trip it dives and only the sand ripple travels, then it surfaces again.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

import numpy as np

# Sizes in DIPs (multiplied by the display scale).
WIN_W = 124  # the window around the worm
SEGMENTS = 12
SPACING = 7.0
HEAD_R, TAIL_R = 8.5, 4.8
HUMP = 12.0  # how high the humps arch
WAVE = 0.55  # radians of wave per segment
CRAWL = 32.0  # DIP/s on the surface
UNDER = 80.0  # DIP/s underground
SINK, RISE = 0.6, 0.9  # seconds to dive under, to surface

BODY = np.array([0.80, 0.60, 0.36])
LIGHT = np.array([0.96, 0.84, 0.62])
DARK = np.array([0.42, 0.27, 0.14])
SAND = np.array([0.87, 0.69, 0.43])
MAW = np.array([0.16, 0.07, 0.03])
TEETH = np.array([0.98, 0.93, 0.80])


@dataclass
class Worm:
    left: float  # the taskbar stretch it lives on, in screen px
    right: float
    scale: float = 1.0
    width: int = 0  # the window around it, px (WIN_W DIPs when 0)
    x: float = 0.0  # where its head is, screen px
    facing: int = 1  # 1 right, -1 left
    phase: float = 0.0
    emerge: float = 0.0  # 0 under the sand .. 1 fully out
    state: str = "rise"  # rest | crawl | dive | under | rise
    target: float = 0.0
    wait: float = 0.0
    # Empty stretches of taskbar (between the icons), screen px: it rests only
    # where it fits whole, and crosses under the icons as a ripple.
    gaps: list[tuple[float, float]] = field(default_factory=list)
    rng: random.Random = field(default_factory=random.Random)

    def __post_init__(self) -> None:
        if not self.width:
            self.width = round(WIN_W * self.scale)

    def span(self, gap: tuple[float, float], facing: int) -> tuple[float, float]:
        """Where the head may rest in a gap so the whole worm, facing that way, fits."""
        front = 14 * self.scale + 4 * self.scale
        back = self.width - 14 * self.scale + 4 * self.scale
        g0, g1 = gap
        return (g0 + back, g1 - front) if facing > 0 else (g0 + front, g1 - back)

    def homes(self) -> list[tuple[float, float]]:
        fit = [g for g in self.gaps if self.span(g, 1)[1] > self.span(g, 1)[0]]
        return fit or [(self.left, self.right)]

    def place(self, x: float) -> None:
        """Surface near x, in the nearest stretch it fits."""
        gap = min(self.homes(), key=lambda g: 0 if g[0] <= x <= g[1] else min(abs(x - g[0]), abs(x - g[1])))
        self.facing = 1 if x < (gap[0] + gap[1]) / 2 else -1
        lo, hi = self.span(gap, self.facing)
        self.x = min(max(x, lo), hi) if hi >= lo else (gap[0] + gap[1]) / 2
        self.target = self.x
        self.emerge, self.state = 0.0, "rise"

    def step(self, dt: float) -> None:
        s = self.scale
        if self.state == "rest":
            self.phase += dt * 0.8  # breathing in place
            self.wait -= dt
            if self.wait <= 0:
                self._pick()
        elif self.state == "crawl":
            self._move(dt, CRAWL * s)
            if self.x == self.target:
                self.state, self.wait = "rest", self.rng.uniform(3, 9)
        elif self.state == "dive":
            self.emerge = max(0.0, self.emerge - dt / SINK)
            self._move(dt, CRAWL * s * 0.6)
            if self.emerge == 0:
                self.state = "under"
        elif self.state == "under":
            self._move(dt, UNDER * s)
            if self.x == self.target:
                self.state = "rise"
        elif self.state == "rise":
            self.emerge = min(1.0, self.emerge + dt / RISE)
            self.phase += dt * 2
            if self.emerge == 1:
                self.state, self.wait = "rest", self.rng.uniform(2, 6)

    def _pick(self) -> None:
        homes = self.homes()
        gap = self.rng.choices(homes, weights=[max(1.0, g[1] - g[0]) for g in homes])[0]
        probe = self.rng.uniform(*gap)
        facing = 1 if probe > self.x else -1
        lo, hi = self.span(gap, facing)
        target = min(max(probe, lo), hi) if hi >= lo else (gap[0] + gap[1]) / 2
        if abs(target - self.x) < 20 * self.scale:
            self.wait = 2
            return
        self.target, self.facing = target, 1 if target > self.x else -1
        # Crawl along open taskbar; anything in the way, it goes under.
        front, back = 16 * self.scale, self.width - 12 * self.scale  # a little slack for rounding
        if self.facing < 0:
            front, back = back, front  # the body trails to the right
        a, b = min(self.x, target), max(self.x, target)
        clear = any(g0 <= a - back and b + front <= g1 for g0, g1 in (self.gaps or [(self.left, self.right)]))
        far = b - a > (self.right - self.left) * 0.35
        self.state = "crawl" if clear and not far else "dive"

    def _move(self, dt: float, speed: float) -> None:
        d = self.target - self.x
        step = min(abs(d), speed * dt)
        self.x += math.copysign(step, d)
        # The wave travels with the ground, so humps look planted as it pushes on.
        self.phase += step / (SPACING * self.scale) * WAVE

    def window_left(self, w: int) -> int:
        """Screen x of the window's left edge, so the head sits at self.x."""
        head = head_x(w, self.scale)
        return round(self.x - head) if self.facing > 0 else round(self.x - (w - 1 - head))


def head_x(w: int, scale: float) -> float:
    return w - 14 * scale


def _over(acc_rgb, acc_a, rgb, a):
    """Composite a layer (straight colour, coverage) over premultiplied accumulators."""
    acc_rgb *= (1 - a)[..., None]
    acc_rgb += rgb * a[..., None]
    acc_a *= 1 - a
    acc_a += a


_GRID: dict[tuple[int, int], tuple[np.ndarray, np.ndarray]] = {}


def render(worm: Worm, w: int, h: int) -> bytes:
    """One frame, w x h px, as premultiplied BGRA (top-down rows)."""
    s = worm.scale
    if (w, h) not in _GRID:
        _GRID.clear()
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        _GRID[(w, h)] = (yy, xx)
    yy, xx = _GRID[(w, h)]
    rgb = np.zeros((h, w, 3), np.float32)
    a = np.zeros((h, w), np.float32)
    sand = h - 8 * s  # the sand line, near the bottom of the taskbar
    hx = head_x(w, s)
    e = worm.emerge
    tail_x = hx - (SEGMENTS - 1) * SPACING * s

    # The sand trail: a low ridge along the worm, with a grainy top edge (its rows only).
    r0, r1 = max(0, int(sand - 5 * s)), min(h, int(sand + 3 * s + 2))
    X, Y = xx[r0:r1], yy[r0:r1]
    ripple = 2.2 * s + 1.4 * s * np.sin(X / (3.2 * s) + worm.phase * 0.7)
    along = np.clip(np.minimum(X - (tail_x - 14 * s), (hx + 12 * s) - X) / (10 * s), 0, 1)
    top = sand - ripple * (0.6 + 0.4 * e)
    cover = np.clip(Y - top + 0.5, 0, 1) * np.clip(sand + 3 * s - Y, 0, 1) * along
    grain = 0.88 + 0.12 * np.sin(X * 12.9898 + Y * 78.233) * np.sin(X * 4.1)
    _over(rgb[r0:r1], a[r0:r1], SAND * grain[..., None], cover * 0.95)

    if e > 0.01:
        lifts = [(HUMP * math.sin(worm.phase - i * WAVE) + 4.0) * s for i in range(SEGMENTS)]
        lifts[0] = lifts[1] + 7 * s  # the head rears from its neck, maw forward
        for i in range(SEGMENTS - 1, -1, -1):  # tail first, head on top
            r = (HEAD_R + (TAIL_R - HEAD_R) * i / (SEGMENTS - 1)) * s
            cx = hx - i * SPACING * s
            cy = sand - lifts[i] * e + (1 - e) * r * 1.6
            # Only the pixels around this ring, and only above the sand.
            x0, x1 = max(0, int(cx - r - 2)), min(w, int(cx + r + 3))
            y0, y1 = max(0, int(cy - r - 2)), min(h, int(min(cy + r + 3, sand + 1)))
            if x0 >= x1 or y0 >= y1:
                continue
            X, Y = xx[y0:y1, x0:x1], yy[y0:y1, x0:x1]
            d = np.hypot(X - cx, Y - cy) - r
            cov = np.clip(0.5 - d, 0, 1) * np.clip(sand - Y - 0.5 * s, 0, 1)
            if not cov.any():
                continue
            t = np.clip((Y - cy) / r, -1, 1)[..., None]
            col = np.where(t < 0, LIGHT + (BODY - LIGHT) * (t + 1), BODY + (DARK - BODY) * t)
            # The groove between rings: the tail-side rim only, so it reads as one ridged tube.
            groove = (d > -1.5 * s) & (X < cx - r * 0.25)
            col = col * np.where(groove, 0.72, 1.0)[..., None]
            if i == 0:
                # The maw, seen from the side: a dark oval ringed with pale teeth.
                mx, my = cx + r * 0.5, cy - r * 0.05
                q = np.hypot((X - mx) / (r * 0.4), (Y - my) / (r * 0.66))
                ang = np.arctan2(Y - my, X - mx)
                teeth = (q > 0.7) & (q < 1.0) & (np.cos(ang * 9) > 0.1)
                col = np.where((q < 1.0)[..., None], MAW, col)
                col = np.where(teeth[..., None], TEETH, col)
            _over(rgb[y0:y1, x0:x1], a[y0:y1, x0:x1], col, cov)

    if worm.facing < 0:
        rgb, a = rgb[:, ::-1], a[:, ::-1]
    out = np.empty((h, w, 4), np.uint8)
    out[..., 0] = np.clip(rgb[..., 2] * 255, 0, 255)
    out[..., 1] = np.clip(rgb[..., 1] * 255, 0, 255)
    out[..., 2] = np.clip(rgb[..., 0] * 255, 0, 255)
    out[..., 3] = np.clip(a * 255, 0, 255)
    return out.tobytes()
