"""The HUD window without Tauri: an Edge app window the core shows and hides.

Windows Application Control on this laptop blocks unsigned executables, so the
Tauri build can't run. Edge is signed and already installed, and its --app
mode gives a frameless-tab window with no address bar. The core serves the
built HUD at http://127.0.0.1:8765/ and drives the window over Win32:

- summon (hotkey, clap, API): show the window and bring it to the front,
  opening it first if it was never opened or was closed
- dismiss (Esc, orb click, third clap, clicking away): shrink it to the dock,
  a sand strip just above the taskbar that stays on top without taking focus
  (or hide it outright when the dock is off); the page keeps running, so the
  next summon is instant

The dock is its own small native window (dock.py): Edge's window can't be
shaped into a clean strip. While a fullscreen app or a presentation is up, the
dock steps aside.

The window gets its own Edge profile in Documents\\Jarvis\\shell, so it never
touches your normal browsing profile, and flags that stop Edge from throttling
the hidden page (the WebSocket and the orb must wake instantly).
"""

from __future__ import annotations

import ctypes
import logging
import os
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

from .config import data_dir

log = logging.getLogger(__name__)

TITLE = "Jarvis"  # hud/index.html <title>
WIDTH, HEIGHT = 640, 820  # DIPs: room for the panel above the orb
EDGE_PATHS = [
    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe",
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Microsoft/Edge/Application/msedge.exe",
]

SW_HIDE, SW_SHOWNORMAL, SW_SHOWNOACTIVATE, SW_SHOW, SW_RESTORE = 0, 1, 4, 5, 9
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 1, 2, 0x10
HWND_NOTOPMOST = -2
# SHQueryUserNotificationState: not present (locked), busy (fullscreen), D3D fullscreen,
# presentation mode, a fullscreen Store app. The dock hides for all of these.
QUNS_AWAY = {1, 2, 3, 4, 7}
GW_HWNDNEXT, GWL_EXSTYLE, WS_EX_TOOLWINDOW = 2, -20, 0x00000080
VK_MENU, KEYEVENTF_KEYUP = 0x12, 0x0002
SPI_GETWORKAREA = 0x0030


class _Placement(ctypes.Structure):
    _fields_ = [("length", wintypes.UINT), ("flags", wintypes.UINT), ("showCmd", wintypes.UINT),
                ("ptMinPosition", wintypes.POINT), ("ptMaxPosition", wintypes.POINT),
                ("rcNormalPosition", wintypes.RECT)]


def find_edge() -> Path | None:
    return next((p for p in EDGE_PATHS if p.exists()), None)


class Shell:
    def __init__(self, url: str) -> None:
        self.url = url
        self.hwnd: int | None = None
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._previous: int | None = None  # the window you were in before a summon
        self.ok = sys.platform == "win32" and find_edge() is not None
        self.mode = "full"  # full | dock | hidden
        self.ducked = False  # the dock stepped aside for a fullscreen app
        self.dock = None  # NativeDock (dock.py), set up by the app in desktop mode
        self.dock_position = "right"
        self.insist = False  # wormsign: the dock stays up even over fullscreen
        if self.ok:
            self.user32 = ctypes.WinDLL("user32", use_last_error=True)
            self.user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                                 ctypes.c_int, ctypes.c_int, ctypes.c_uint]

    # ---- window lookup ----------------------------------------------------------------
    def _find(self) -> int | None:
        if self.hwnd and self.user32.IsWindow(self.hwnd):
            return self.hwnd
        found: list[int] = []
        buf = ctypes.create_unicode_buffer(256)
        cls = ctypes.create_unicode_buffer(64)

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def visit(hwnd, _):
            self.user32.GetWindowTextW(hwnd, buf, 256)
            if buf.value == TITLE:
                self.user32.GetClassNameW(hwnd, cls, 64)
                if cls.value.startswith("Chrome_WidgetWin"):
                    found.append(hwnd)
                    return False
            return True

        self.user32.EnumWindows(visit, 0)
        self.hwnd = found[0] if found else None
        return self.hwnd

    def _work_area(self) -> tuple[wintypes.RECT, float]:
        u = self.user32
        old = u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))  # per-monitor v2: real pixels
        try:
            rect = wintypes.RECT()
            u.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0)
            scale = u.GetDpiForSystem() / 96
        finally:
            u.SetThreadDpiAwarenessContext(old)
        return rect, scale

    def _geometry(self) -> tuple[int, int, int, int, float]:
        """Physical (x, y, w, h) for the window: bottom-centre of the work area, plus the scale."""
        rect, scale = self._work_area()
        work_w, work_h = rect.right - rect.left, rect.bottom - rect.top
        w, h = min(round(WIDTH * scale), work_w), min(round(HEIGHT * scale), work_h)
        # Bottom edge on the bottom of the work area: the orb sits low, where it rises from.
        return rect.left + (work_w - w) // 2, rect.top + work_h - h, w, h, scale

    def _set_placement(self, hwnd: int, rect: tuple[int, int, int, int], show: int) -> None:
        """Size, position and show state in one call: works from minimised or maximised too."""
        work, _ = self._work_area()
        wp = _Placement()
        wp.length = ctypes.sizeof(_Placement)
        self.user32.GetWindowPlacement(hwnd, ctypes.byref(wp))
        wp.flags = 0
        wp.showCmd = show
        # rcNormalPosition is in workspace coordinates: relative to the work area.
        wp.rcNormalPosition = wintypes.RECT(rect[0] - work.left, rect[1] - work.top,
                                            rect[2] - work.left, rect[3] - work.top)
        self.user32.SetWindowPlacement(hwnd, ctypes.byref(wp))

    def _place(self, hwnd: int, show: int = SW_SHOWNORMAL) -> None:
        """Full size, bottom-centre, not on top, nothing clipped."""
        x, y, w, h, _ = self._geometry()
        u = self.user32
        old = u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        try:
            self._set_placement(hwnd, (x, y, x + w, y + h), show)
            u.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        finally:
            u.SetThreadDpiAwarenessContext(old)

    def _open(self) -> None:
        edge = find_edge()
        if not edge:
            return
        x, y, w, h, scale = self._geometry()
        profile = data_dir() / "shell"
        args = [
            str(edge),
            # ?shell marks the real desktop window: only it draws the dock's frames.
            f"--app={self.url}{'&' if '?' in self.url else '?'}shell=1",
            f"--user-data-dir={profile}",
            f"--window-size={round(w / scale)},{round(h / scale)}",
            f"--window-position={round(x / scale)},{round(y / scale)}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-timer-throttling",
            "--disable-renderer-backgrounding",
            "--disable-backgrounding-occluded-windows",
            "--disable-features=Translate,msEdgeSidebarV2",
        ]
        # The core itself may be started hidden; make sure Edge's first window isn't.
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = SW_SHOWNORMAL
        self._proc = subprocess.Popen(args, startupinfo=si)
        # Edge can still open it minimised or hidden: wait for it, then place and show it ourselves.
        for _ in range(60):
            time.sleep(0.25)
            hwnd = self._find()
            if hwnd:
                time.sleep(0.5)  # let Edge finish its own first placement
                self._place(hwnd)
                self._front(hwnd)
                log.info("opened the HUD window")
                return
        log.warning("the HUD window didn't appear")

    def _focus(self, hwnd: int) -> None:
        # Windows only lets the foreground app hand focus over. A tapped Alt key
        # counts as input from this process, which lifts that lock for a clap.
        u = self.user32
        u.keybd_event(VK_MENU, 0, 0, 0)
        u.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
        u.SetForegroundWindow(hwnd)

    def _front(self, hwnd: int) -> None:
        u = self.user32
        u.ShowWindow(hwnd, SW_RESTORE if u.IsIconic(hwnd) else SW_SHOW)
        self._focus(hwnd)

    def _remember_previous(self) -> None:
        """Note the app you're in before Jarvis takes the foreground (also before a fresh open,
        since Edge grabs the foreground itself the moment its window appears)."""
        current = self.user32.GetForegroundWindow()
        if current and current != self.hwnd and self._title(current) != TITLE:
            self._previous = current

    def _title(self, hwnd: int) -> str:
        buf = ctypes.create_unicode_buffer(256)
        self.user32.GetWindowTextW(hwnd, buf, 256)
        return buf.value

    def _next_window(self, hwnd: int) -> int | None:
        """The next real window below ours in z-order, if we don't know where you were."""
        u = self.user32
        h = u.GetWindow(hwnd, GW_HWNDNEXT)
        while h:
            if (u.IsWindowVisible(h) and not u.IsIconic(h) and self._title(h)
                    and not (u.GetWindowLongW(h, GWL_EXSTYLE) & WS_EX_TOOLWINDOW)):
                return h
            h = u.GetWindow(h, GW_HWNDNEXT)
        return None

    # ---- show / hide ------------------------------------------------------------------
    def show(self) -> bool:
        """Bring the HUD up. Returns False if the window had to be opened (it shows itself on load)."""
        if not self.ok:
            return True
        with self._lock:
            hwnd = self._find()
            self._remember_previous()
            if not hwnd:
                self._open()
                self.mode = "full"
                return False
            if self.dock:
                self.dock.hide()
            if self.mode != "full" or self.user32.IsIconic(hwnd):
                self._place(hwnd)
            self.mode, self.ducked = "full", False
            self._front(hwnd)
            return True

    def hide(self, refocus: bool = True, dock: str | None = None) -> None:
        """Hide the HUD, or shrink it to the dock when `dock` names a position.
        `refocus=False` when you already clicked into another app: handing focus
        back to the previous one would pull you out of it."""
        if not self.ok:
            return
        with self._lock:
            hwnd = self._find()
            if hwnd:
                u = self.user32
                below = self._next_window(hwnd)
                u.ShowWindow(hwnd, SW_HIDE)
                if dock and self.dock:
                    log.info("hiding the HUD window to the dock")
                    self.dock_position, self.mode, self.ducked = dock, "dock", False
                    self.dock.show(dock)
                else:
                    log.info("hiding the HUD window")
                    if self.dock:
                        self.dock.hide()
                    self.mode = "hidden"
                if not refocus:
                    return
                # A hidden window would keep the keyboard: hand it back to where you were.
                prev = self._previous
                if not (prev and u.IsWindow(prev) and u.IsWindowVisible(prev) and not u.IsIconic(prev)):
                    prev = below
                if prev:
                    self._focus(prev)

    # ---- the dock -----------------------------------------------------------------------
    def away(self) -> None:
        """The dock's cross: hide it until the next summon."""
        if self.dock:
            self.dock.hide()
        self.mode = "hidden"

    def _fullscreen_busy(self) -> bool:
        state = ctypes.c_int(0)
        try:
            ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state))
        except OSError:
            return False
        return state.value in QUNS_AWAY

    def guard(self) -> None:
        """Called every couple of seconds: the dock steps aside for fullscreen video,
        games and presentations, and comes back after."""
        if not self.ok or not self.dock or self.mode != "dock":
            return
        busy = self._fullscreen_busy() and not self.insist
        if busy and not self.ducked:
            log.info("a fullscreen app is up: the dock steps aside")
            self.dock.hide()
            self.ducked = True
        elif not busy and self.ducked:
            self.dock.show(self.dock_position)
            self.ducked = False
