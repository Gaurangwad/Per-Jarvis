"""The dock: a little sandworm crawling along the taskbar while Jarvis rests.

It lives on the taskbar itself, never over your apps or browser: a layered
popup (per-pixel alpha), topmost above the taskbar, a tool window (no taskbar
button) that never takes focus. Fully clear pixels let clicks through to the
taskbar icons under it, so only the worm itself is clickable:

- a click on the worm opens Jarvis; a right-click sends it away until the next summon
- the worm is drawn here (taskworm.py), so it keeps moving while the HUD page is hidden
- with an auto-hiding taskbar it shows only while the taskbar is up, riding it
  as it slides; it also steps aside (via the shell) for fullscreen apps
- with Windows' animation effects off it rests in place instead of crawling

It runs its own Win32 message loop on a thread. Everything else talks to it
through posted messages, so no call ever blocks on that thread.
"""

from __future__ import annotations

import ctypes
import logging
import subprocess
import threading
import time
from ctypes import wintypes
from typing import Callable

import numpy as np

from .taskworm import WIN_W, Worm, render

log = logging.getLogger(__name__)

FPS_MOVING, FPS_RESTING = 15, 6
GAPS_EVERY = 60  # seconds: re-read where the taskbar icons are (apps open and close)

# The taskbar's buttons and where they are, from UI Automation (screen px).
_BUTTONS_PS = r"""
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$root = [Windows.Automation.AutomationElement]::RootElement
$cls = New-Object Windows.Automation.PropertyCondition([Windows.Automation.AutomationElement]::ClassNameProperty, 'Shell_TrayWnd')
$tray = $root.FindFirst([Windows.Automation.TreeScope]::Children, $cls)
if ($tray) {
  $btn = New-Object Windows.Automation.PropertyCondition([Windows.Automation.AutomationElement]::ControlTypeProperty, [Windows.Automation.ControlType]::Button)
  foreach ($b in $tray.FindAll([Windows.Automation.TreeScope]::Descendants, $btn)) {
    $r = $b.Current.BoundingRectangle
    if (-not $r.IsEmpty) { '{0} {1}' -f [int]$r.Left, [int]$r.Right }
  }
}
"""


def taskbar_buttons() -> list[tuple[int, int]]:
    """Left/right edges of every taskbar button, or [] if Windows won't say."""
    try:
        run = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", _BUTTONS_PS],
            capture_output=True, text=True, timeout=15, creationflags=0x08000000,  # CREATE_NO_WINDOW
            stdin=subprocess.DEVNULL,
        )
        out = run.stdout
        if not out.strip():
            log.info("taskbar buttons unavailable (exit %s): %s", run.returncode, run.stderr.strip()[:300])
    except Exception as exc:
        log.info("taskbar buttons unavailable: %s", exc)
        return []
    spans = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 2 and all(p.lstrip("-").isdigit() for p in parts):
            spans.append((int(parts[0]), int(parts[1])))
    return spans


def open_gaps(left: float, right: float, buttons: list[tuple[int, int]]) -> list[tuple[float, float]]:
    """The empty stretches of taskbar between the buttons."""
    gaps, edge = [], left
    for b0, b1 in sorted(buttons):
        if b1 <= left or b0 >= right:
            continue
        if b0 > edge:
            gaps.append((edge, float(b0)))
        edge = max(edge, float(b1))
    if right > edge:
        gaps.append((edge, right))
    return gaps
WM_APP = 0x8000
WM_TIMER, WM_RBUTTONUP = 0x0113, 0x0205
SPI_GETCLIENTAREAANIMATION = 0x1042
ABM_GETSTATE, ABM_GETTASKBARPOS, ABS_AUTOHIDE = 4, 5, 1
WM_SHOW, WM_HIDE, WM_FRAME, WM_QUIT_DOCK = WM_APP + 1, WM_APP + 2, WM_APP + 3, WM_APP + 4
WM_DESTROY, WM_SETCURSOR, WM_MOUSEACTIVATE, WM_LBUTTONUP = 0x0002, 0x0020, 0x0021, 0x0202
WS_POPUP = 0x80000000
WS_EX_TOPMOST, WS_EX_TOOLWINDOW, WS_EX_LAYERED, WS_EX_NOACTIVATE = 0x8, 0x80, 0x80000, 0x08000000
SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 1, 2, 0x10
HWND_TOPMOST = -1
MA_NOACTIVATE, IDC_HAND, ULW_ALPHA, SPI_GETWORKAREA = 3, 32649, 2, 0x30

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("style", wintypes.UINT), ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE),
                ("hIcon", wintypes.HICON), ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR), ("hIconSm", wintypes.HICON)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


class APPBARDATA(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uCallbackMessage", wintypes.UINT),
                ("uEdge", wintypes.UINT), ("rc", wintypes.RECT), ("lParam", wintypes.LPARAM)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]


def premultiplied_bgra(rgba: bytes, w: int, h: int) -> bytes:
    """Canvas pixels (RGBA, straight alpha) to what UpdateLayeredWindow wants."""
    a = np.frombuffer(rgba, dtype=np.uint8).reshape(h, w, 4).astype(np.uint16)
    alpha = a[..., 3:4]
    rgb = (a[..., :3] * alpha + 127) // 255
    out = np.empty((h, w, 4), dtype=np.uint8)
    out[..., 0], out[..., 1], out[..., 2] = rgb[..., 2], rgb[..., 1], rgb[..., 0]
    out[..., 3] = alpha[..., 0]
    return out.tobytes()


class NativeDock:
    def __init__(self, on_click: Callable[[str], None]) -> None:
        """on_click("open" | "away") is called on the dock's thread: hop threads yourself."""
        self.on_click = on_click
        self.hwnd: int | None = None
        self.visible = False
        self.position = "right"
        self._worm: Worm | None = None
        self._band: tuple[int, int, int, int] | None = None  # taskbar left, top, right, bottom (px)
        self._size = (0, 0)
        self._still = False  # Windows' animation effects are off
        self._ticks = 0
        self._autohide = False
        self._gaps_at = 0.0
        self._gaps_last: list[tuple[float, float]] = []
        self._gaps_busy = False
        self._live = False  # shown and crawling (the window itself may be tucked away with the taskbar)
        self._up = True  # an auto-hiding taskbar is showing
        self._top = 0  # the taskbar's current top edge (px)
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self._thread: threading.Thread | None = None
        self._proc = WNDPROC(self._wndproc)  # keep a reference: Windows calls it
        self.u = ctypes.WinDLL("user32", use_last_error=True)
        self.g = ctypes.WinDLL("gdi32", use_last_error=True)
        u, g = self.u, self.g
        u.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        u.DefWindowProcW.restype = LRESULT
        u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                      ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                      wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
        u.CreateWindowExW.restype = wintypes.HWND
        u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_uint]
        u.LoadCursorW.argtypes = [wintypes.HINSTANCE, wintypes.LPVOID]
        u.LoadCursorW.restype = wintypes.HANDLE
        u.SetCursor.argtypes = [wintypes.HANDLE]
        u.GetDC.restype = wintypes.HDC
        u.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        u.UpdateLayeredWindow.argtypes = [wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT),
                                          ctypes.POINTER(wintypes.SIZE), wintypes.HDC, ctypes.POINTER(wintypes.POINT),
                                          wintypes.COLORREF, ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD]
        g.CreateCompatibleDC.argtypes = [wintypes.HDC]
        g.CreateCompatibleDC.restype = wintypes.HDC
        g.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
                                       ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
        g.CreateDIBSection.restype = wintypes.HBITMAP
        g.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        g.SelectObject.restype = wintypes.HGDIOBJ
        g.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        g.DeleteDC.argtypes = [wintypes.HDC]
        u.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p]
        u.KillTimer.argtypes = [wintypes.HWND, ctypes.c_size_t]
        u.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        u.FindWindowW.restype = wintypes.HWND
        u.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
        u.FindWindowExW.restype = wintypes.HWND
        u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        self.shell32 = ctypes.WinDLL("shell32")
        self.shell32.SHAppBarMessage.argtypes = [wintypes.DWORD, ctypes.POINTER(APPBARDATA)]
        self.shell32.SHAppBarMessage.restype = ctypes.c_size_t

    # ---- called from anywhere -----------------------------------------------------------
    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="jarvis-dock", daemon=True)
        self._thread.start()
        self._ready.wait(5)

    def stop(self) -> None:
        self._post(WM_QUIT_DOCK)

    def show(self, position: str = "right") -> None:
        self.position = position
        self.visible = True
        self._post(WM_SHOW)

    def hide(self) -> None:
        self.visible = False
        self._post(WM_HIDE)

    def set_frame(self, w: int, h: int, rgba: bytes) -> None:  # noqa: ARG002
        """Older HUDs send a drawn dock; the worm draws itself now."""

    def _post(self, msg: int) -> None:
        if self.hwnd:
            self.u.PostMessageW(self.hwnd, msg, 0, 0)

    # ---- the dock's thread --------------------------------------------------------------
    def _run(self) -> None:
        u = self.u
        u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))  # per-monitor v2: real pixels
        hinst = ctypes.WinDLL("kernel32").GetModuleHandleW(None)
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._proc
        wc.hInstance = hinst
        wc.lpszClassName = "JarvisDock"
        u.RegisterClassExW(ctypes.byref(wc))
        self.hwnd = u.CreateWindowExW(WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_LAYERED | WS_EX_NOACTIVATE,
                                      "JarvisDock", "Jarvis dock", WS_POPUP, 0, 0, 1, 1, None, None, hinst, None)
        self._ready.set()
        msg = wintypes.MSG()
        while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            u.TranslateMessage(ctypes.byref(msg))
            u.DispatchMessageW(ctypes.byref(msg))

    def _taskbar(self) -> tuple[int, int, int, int] | None:
        """Where the worm may crawl: the bottom taskbar, short of the clock and tray."""
        u = self.u
        abd = APPBARDATA(cbSize=ctypes.sizeof(APPBARDATA))
        self._autohide = bool(self.shell32.SHAppBarMessage(ABM_GETSTATE, ctypes.byref(abd)) & ABS_AUTOHIDE)
        if not self.shell32.SHAppBarMessage(ABM_GETTASKBARPOS, ctypes.byref(abd)):
            return None
        r = abd.rc
        if r.right - r.left < (r.bottom - r.top) * 3:
            return None  # a taskbar on the side: no room to crawl
        right = r.right
        tray = u.FindWindowW("Shell_TrayWnd", None)
        notify = u.FindWindowExW(tray, None, "TrayNotifyWnd", None) if tray else None
        if notify:
            nr = wintypes.RECT()
            if u.GetWindowRect(notify, ctypes.byref(nr)) and r.left < nr.left < r.right:
                right = nr.left
        return r.left, r.top, right, r.bottom

    def _begin(self) -> bool:
        """(Re)measure the taskbar and set the worm on it. False when there's no room."""
        band = self._taskbar()
        if not band:
            log.info("taskbar worm: no bottom taskbar to crawl on")
            return False
        scale = self.u.GetDpiForSystem() / 96
        left, top, right, bottom = band
        w, h = round(WIN_W * scale), bottom - top
        if right - left < w * 2:
            return False
        anim = wintypes.BOOL(True)
        self.u.SystemParametersInfoW(SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(anim), 0)
        self._still = not anim.value
        # Windows lists the icons only while the taskbar shows: until the first read,
        # guess the left fifth (empty on Windows 11's centred taskbar, bar the widgets).
        guess = [(left + 90 * scale, left + (right - left) * 0.22)]
        worm = Worm(left, right, scale=scale, width=w, gaps=self._gaps_last or guess)
        worm.place({"left": left, "centre": (left + right) / 2}.get(self.position, right))
        if self._still:
            worm.emerge, worm.state = 1.0, "rest"
        with self._lock:
            self._band, self._size, self._worm = band, (w, h), worm
        self._top = top
        self._up = not self._autohide or self._tray_up()
        return True

    def _refresh_gaps(self) -> None:  # its own thread: reading the buttons takes ~1 s
        try:
            band, worm = self._band, self._worm
            if not band or not worm:
                return
            buttons = taskbar_buttons()
            self._gaps_at = time.monotonic()
            if not buttons:
                return  # the taskbar hid before we looked: keep what we have
            gaps = open_gaps(band[0], band[2], buttons)
            if gaps != self._gaps_last:
                log.info("taskbar worm: open taskbar %s", [(round(a), round(b)) for a, b in gaps])
            self._gaps_last = worm.gaps = gaps
            if worm.state == "rest":
                worm.wait = min(worm.wait, 0.5)  # resting on an icon? move off it now
        finally:
            self._gaps_busy = False

    def _want_gaps(self) -> None:
        """Re-read the icons if the map is old, and only while the taskbar shows."""
        if self._up and not self._gaps_busy and time.monotonic() - self._gaps_at > GAPS_EVERY:
            self._gaps_busy = True
            threading.Thread(target=self._refresh_gaps, daemon=True).start()

    def _tray_up(self) -> bool:
        """An auto-hiding taskbar: is it showing? Follows its top edge as it slides."""
        band = self._band
        tray = self.u.FindWindowW("Shell_TrayWnd", None)
        r = wintypes.RECT()
        if not band or not tray or not self.u.GetWindowRect(tray, ctypes.byref(r)):
            return False
        self._top = r.top
        return r.top < band[3] - (band[3] - band[1]) // 3

    def _paint(self) -> None:
        with self._lock:
            worm, (w, h), band = self._worm, self._size, self._band
        if not worm or not band or not self.hwnd:
            return
        bgra = render(worm, w, h)
        u, g = self.u, self.g
        screen = u.GetDC(None)
        mem = g.CreateCompatibleDC(screen)
        bmi = BITMAPINFOHEADER(biSize=ctypes.sizeof(BITMAPINFOHEADER), biWidth=w, biHeight=-h, biPlanes=1,
                               biBitCount=32, biCompression=0)
        bits = ctypes.c_void_p()
        bmp = g.CreateDIBSection(screen, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        try:
            ctypes.memmove(bits, bgra, len(bgra))
            old = g.SelectObject(mem, bmp)
            x, y = worm.window_left(w), self._top
            blend = BLENDFUNCTION(0, 0, 255, 1)  # AC_SRC_OVER, per-pixel alpha
            u.UpdateLayeredWindow(self.hwnd, screen, ctypes.byref(wintypes.POINT(x, y)), ctypes.byref(wintypes.SIZE(w, h)),
                                  mem, ctypes.byref(wintypes.POINT(0, 0)), 0, ctypes.byref(blend), ULW_ALPHA)
            g.SelectObject(mem, old)
        finally:
            g.DeleteObject(bmp)
            g.DeleteDC(mem)
            u.ReleaseDC(None, screen)

    def _tick(self) -> None:
        """One timer beat: move the worm, draw it, keep it above the taskbar."""
        worm = self._worm
        if not worm:
            return
        self._ticks += 1
        resting = worm.state == "rest" or self._still
        # Resting it only breathes: fewer frames. Moving: every beat.
        if resting and self._ticks % (FPS_MOVING // FPS_RESTING) and not (self._autohide and not self._up):
            return
        if self._autohide:
            up = self._tray_up()
            if up != self._up:
                self._up = up
                if up and not self._gaps_last:
                    self._gaps_at = 0.0  # first time we see the taskbar: read the icons now
                self.u.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE if up else SW_HIDE)
                if up:
                    self.u.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        if not self._still:
            worm.step((FPS_MOVING // FPS_RESTING if resting else 1) / FPS_MOVING)
        if self._up:
            self._paint()
        self._want_gaps()
        if self._ticks % FPS_MOVING == 0:
            # Clicking the taskbar raises it over us; take the top back once a second.
            self.u.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)

    def _wndproc(self, hwnd, msg, wparam, lparam):
        u = self.u
        try:
            if msg == WM_SHOW:
                if not self._live:
                    if not self._begin():
                        return 0
                    self._live = True
                    if self._up:
                        self._paint()  # the first frame before showing: no flash of an empty window
                        u.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
                        u.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
                    u.SetTimer(hwnd, 1, 1000 // FPS_MOVING, None)
                return 0
            if msg == WM_TIMER:
                if self.visible:
                    self._tick()
                return 0
            if msg == WM_FRAME:
                return 0
            if msg == WM_HIDE:
                self._live = False
                u.KillTimer(hwnd, 1)
                u.ShowWindow(hwnd, SW_HIDE)
                return 0
            if msg == WM_QUIT_DOCK:
                u.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                u.PostQuitMessage(0)
                return 0
            if msg == WM_MOUSEACTIVATE:
                return MA_NOACTIVATE  # a click never takes the keyboard from your app
            if msg == WM_SETCURSOR:
                u.SetCursor(u.LoadCursorW(None, ctypes.c_void_p(IDC_HAND)))
                return 1
            if msg == WM_LBUTTONUP:
                self.on_click("open")
                return 0
            if msg == WM_RBUTTONUP:
                self.on_click("away")  # back at the next summon
                return 0
        except Exception:
            log.exception("dock window message %s failed", msg)
        return u.DefWindowProcW(hwnd, msg, wparam, lparam)
