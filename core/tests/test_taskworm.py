"""The taskbar worm: it stays on its stretch of taskbar and draws a clean frame."""

from __future__ import annotations

import random

import numpy as np

from jarvis.taskworm import WIN_W, Worm, render


def test_wanders_but_never_leaves_its_stretch():
    worm = Worm(0, 1900, scale=1.5, rng=random.Random(3))
    worm.place(500)
    states = set()
    for _ in range(15 * 600):  # ten minutes at 15 fps
        worm.step(1 / 15)
        states.add(worm.state)
        assert 0 <= worm.x <= 1900
        assert 0 <= worm.emerge <= 1
    assert {"rest", "crawl", "dive", "under", "rise"} <= states


def test_rests_only_between_the_icons_and_goes_under_them():
    # The real layout: widgets 15-81, icons 490-1350, tray from 1437.
    worm = Worm(0, 1437, scale=1.5, gaps=[(81, 490), (1350, 1437)], rng=random.Random(5))
    worm.place(1200)  # asked to surface on the icons: it moves to open taskbar
    w = worm.width
    for _ in range(15 * 900):
        worm.step(1 / 15)
        left = worm.window_left(w)
        if worm.state in ("rest", "crawl", "rise"):
            assert 81 <= left and left + w <= 490, (worm.state, left)  # whole worm on open taskbar
        if worm.state == "under":
            assert worm.emerge == 0


def test_frame_shape_and_clear_background():
    w, h = round(WIN_W * 1.5), 72
    worm = Worm(0, 1000, scale=1.5)
    worm.place(500)
    worm.emerge = 1
    px = np.frombuffer(render(worm, w, h), np.uint8).reshape(h, w, 4)
    assert (px[..., 3] == 255).sum() > 500  # the worm
    assert (px[0, :, 3] == 0).all()  # the top row is clear: clicks fall through to the taskbar
    assert (px[..., :3].max(axis=2) <= px[..., 3]).all()  # premultiplied


def test_under_the_sand_only_the_trail_shows():
    w, h = round(WIN_W * 1.5), 72
    worm = Worm(0, 1000, scale=1.5)
    worm.place(500)
    worm.emerge = 0
    px = np.frombuffer(render(worm, w, h), np.uint8).reshape(h, w, 4)
    assert (px[: h // 2, :, 3] == 0).all()


def test_facing_left_mirrors_the_head():
    w, h = round(WIN_W * 1.5), 72
    worm = Worm(0, 1000, scale=1.5)
    worm.place(500)
    worm.emerge, worm.facing = 1, 1
    right = np.frombuffer(render(worm, w, h), np.uint8).reshape(h, w, 4)
    worm.facing = -1
    left = np.frombuffer(render(worm, w, h), np.uint8).reshape(h, w, 4)
    assert (left == right[:, ::-1]).all()


def test_open_gaps_between_buttons():
    from jarvis.dock import open_gaps

    buttons = [(15, 81), (490, 558), (558, 624), (1284, 1350), (1437, 1485)]
    assert open_gaps(0, 1437, buttons) == [(0, 15.0), (81.0, 490.0), (624.0, 1284.0), (1350.0, 1437)]
    assert open_gaps(0, 500, []) == [(0, 500)]
