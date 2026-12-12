"""The dock: a small always-on-top strip above the taskbar while Jarvis rests.

Edge draws its own title bar inside its window, and Windows doesn't clip its
DirectComposition content to a window region, so the HUD window can't be
shrunk into a clean strip. The dock is a separate native window instead:

- a layered popup (per-pixel alpha, so rounded corners and a soft shadow),
  topmost, a tool window (no taskbar button) that never takes focus
- the picture comes from the HUD page, which draws it on a canvas with the
  same fonts and world colours and sends the pixels over the local socket;
  this window only shows the latest frame
- a click opens Jarvis; a click on the cross at the right end hides the dock
  until the next summon

It runs its own Win32 message loop on a thread. Everything else talks to it
through posted messages, so no call ever blocks on that thread.
"""

from __future__ import annotations

import ctypes
import logging
import threading
from ctypes import wintypes
from typing import Callable

import numpy as np

log = logging.getLogger(__name__)

PAD, GAP, CLOSE_W = 6, 10, 32  # DIPs: shadow padding drawn by the HUD, gap above the taskbar, the cross
WM_APP = 0x8000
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
        self._frame: tuple[int, int, bytes] | None = None  # w, h, premultiplied BGRA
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

    def set_frame(self, w: int, h: int, rgba: bytes) -> None:
        if w <= 0 or h <= 0 or len(rgba) != w * h * 4 or w > 2000 or h > 400:
            return
        frame = (w, h, premultiplied_bgra(rgba, w, h))
        with self._lock:
            self._frame = frame
        self._post(WM_FRAME)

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

    def _origin(self, w: int, h: int) -> tuple[int, int]:
        rect = wintypes.RECT()
        self.u.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0)
        scale = self.u.GetDpiForSystem() / 96
        gap = round((GAP - PAD) * scale)  # the shadow padding sits inside the gap
        if self.position == "left":
            x = rect.left + gap
        elif self.position == "centre":
            x = rect.left + (rect.right - rect.left - w) // 2
        else:
            x = rect.right - w - gap
        return x, rect.bottom - h - gap

    def _paint(self) -> None:
        with self._lock:
            frame = self._frame
        if not frame or not self.hwnd:
            return
        w, h, bgra = frame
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
            x, y = self._origin(w, h)
            blend = BLENDFUNCTION(0, 0, 255, 1)  # AC_SRC_OVER, per-pixel alpha
            u.UpdateLayeredWindow(self.hwnd, screen, ctypes.byref(wintypes.POINT(x, y)), ctypes.byref(wintypes.SIZE(w, h)),
                                  mem, ctypes.byref(wintypes.POINT(0, 0)), 0, ctypes.byref(blend), ULW_ALPHA)
            g.SelectObject(mem, old)
        finally:
            g.DeleteObject(bmp)
            g.DeleteDC(mem)
            u.ReleaseDC(None, screen)

    def _wndproc(self, hwnd, msg, wparam, lparam):
        u = self.u
        try:
            if msg in (WM_FRAME, WM_SHOW):
                self._paint()
                # Shown once there's a picture: the first frame can arrive after the show.
                if self.visible and self._frame and not u.IsWindowVisible(hwnd):
                    u.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
                    u.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
                return 0
            if msg == WM_HIDE:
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
                x = ctypes.c_short(lparam & 0xFFFF).value
                w = self._frame[0] if self._frame else 0
                scale = u.GetDpiForSystem() / 96
                hit = "away" if x >= w - round((PAD + CLOSE_W) * scale) else "open"
                self.on_click(hit)
                return 0
        except Exception:
            log.exception("dock window message %s failed", msg)
        return u.DefWindowProcW(hwnd, msg, wparam, lparam)
