"""Global hotkey (Ctrl+Alt+J) via the Win32 RegisterHotKey API. No dependencies.

Runs a tiny message loop on its own thread and calls `on_press` on the asyncio
loop when the hotkey fires. A no-op on non-Windows systems.
"""

from __future__ import annotations

import asyncio
import logging
import sys
import threading
from typing import Callable

log = logging.getLogger(__name__)

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012
MODS = {"ctrl": MOD_CONTROL, "control": MOD_CONTROL, "alt": MOD_ALT, "shift": MOD_SHIFT, "win": MOD_WIN}


def parse_hotkey(spec: str) -> tuple[int, int]:
    """'Ctrl+Alt+J' -> (modifiers, virtual-key code)."""
    parts = [p.strip().lower() for p in spec.split("+") if p.strip()]
    mods, key = 0, None
    for p in parts:
        if p in MODS:
            mods |= MODS[p]
        elif len(p) == 1 and p.isalnum():
            key = ord(p.upper())
        elif p.startswith("f") and p[1:].isdigit():
            key = 0x6F + int(p[1:])  # F1 = 0x70
        elif p == "space":
            key = 0x20
        else:
            raise ValueError(f"unsupported key {p!r} in hotkey {spec!r}")
    if key is None:
        raise ValueError(f"hotkey {spec!r} has no key")
    return mods | MOD_NOREPEAT, key


class GlobalHotkey:
    def __init__(self, spec: str, on_press: Callable[[], None], loop: asyncio.AbstractEventLoop) -> None:
        self.spec = spec
        self.on_press = on_press
        self.loop = loop
        self._thread: threading.Thread | None = None
        self._thread_id: int | None = None
        self.registered = False

    def start(self) -> None:
        if sys.platform != "win32":
            log.info("global hotkey only supported on Windows; skipping")
            return
        self._thread = threading.Thread(target=self._run, name="hotkey", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._thread_id = kernel32.GetCurrentThreadId()
        mods, vk = parse_hotkey(self.spec)
        if not user32.RegisterHotKey(None, 1, mods, vk):
            log.warning("could not register %s (another app may own it)", self.spec)
            return
        self.registered = True
        log.info("global hotkey %s registered", self.spec)
        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY:
                    self.loop.call_soon_threadsafe(self.on_press)
        finally:
            user32.UnregisterHotKey(None, 1)

    def stop(self) -> None:
        if self._thread_id is not None and sys.platform == "win32":
            import ctypes

            ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
