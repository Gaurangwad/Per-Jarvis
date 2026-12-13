"""Heat and hog watch: when the laptop runs hot or memory fills up, name the culprit.

Every 10 seconds, one look at the processor and memory (psutil, all local).
"Hot" means the processor stayed above 85% for two minutes; "full" means
memory above 90% two looks running. Then Jarvis names the app doing it
("Chrome is eating 3.1 GB across 38 tabs") and offers to close it.

It never closes anything on its own. Only your "close it" (said, typed or
clicked) does, and even then it asks the app to close the way its own X
button would, so an app with unsaved work can still stop and ask you.
Windows' own processes (Defender scanning, Update installing) are named but
never offered for closing, and Jarvis's own processes are never counted.

Windows doesn't hand out CPU temperatures without admin rights, so "hot"
is read from how busy the processor is, which is what heats it.
"""

from __future__ import annotations

import asyncio
import ctypes
import logging
import os
import re
import time
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable

from ..lines import line

if TYPE_CHECKING:
    from ..server import Core

log = logging.getLogger(__name__)

EVERY = 10  # seconds between looks
CPU_HOT, CPU_COOL, HOT_FOR = 85.0, 70.0, 120  # % of all cores; hysteresis; seconds
MEM_FULL = 90.0  # % of memory in use
APP_COOLDOWN, ANY_COOLDOWN = 30 * 60, 10 * 60  # seconds between alerts (same app, any app)
OFFER_TTL = 10 * 60  # how long "close it" still refers to the last alert

BROWSERS = {"chrome.exe", "msedge.exe", "brave.exe", "firefox.exe", "opera.exe", "vivaldi.exe", "arc.exe"}
FRIENDLY = {
    "chrome.exe": "Chrome", "msedge.exe": "Edge", "firefox.exe": "Firefox", "brave.exe": "Brave",
    "opera.exe": "Opera", "vivaldi.exe": "Vivaldi", "arc.exe": "Arc", "code.exe": "VS Code",
    "ms-teams.exe": "Teams", "teams.exe": "Teams", "slack.exe": "Slack", "spotify.exe": "Spotify",
    "discord.exe": "Discord", "whatsapp.exe": "WhatsApp", "zoom.exe": "Zoom", "excel.exe": "Excel",
    "winword.exe": "Word", "powerpnt.exe": "PowerPoint", "outlook.exe": "Outlook", "olk.exe": "Outlook",
    "notion.exe": "Notion", "figma.exe": "Figma", "obs64.exe": "OBS", "claude.exe": "Claude",
    "node.exe": "Node", "python.exe": "Python", "java.exe": "Java", "steam.exe": "Steam", "vlc.exe": "VLC",
    "explorer.exe": "File Explorer", "msedgewebview2.exe": "Edge WebView (inside other apps)",
    "msmpeng.exe": "Windows Defender", "mpdefendercoreservice.exe": "Windows Defender",
    "svchost.exe": "Windows services", "dwm.exe": "Desktop Window Manager", "searchindexer.exe": "Windows Search",
    "tiworker.exe": "Windows Update", "trustedinstaller.exe": "Windows Update", "system": "Windows",
    "memory compression": "Memory Compression", "audiodg.exe": "Windows audio",
}
# Windows' own: named, never closed.
SYSTEM_NOTES = {
    "msmpeng.exe": "Windows Defender is scanning",
    "mpdefendercoreservice.exe": "Windows Defender is scanning",
    "searchindexer.exe": "Windows Search is indexing your files",
    "tiworker.exe": "Windows Update is installing",
    "trustedinstaller.exe": "Windows Update is installing",
    "memory compression": "Windows is compressing memory",
    "system": "Windows itself is busy",
    "svchost.exe": "Windows background services are busy",
    "dwm.exe": "Windows' screen drawing is busy",
    "audiodg.exe": "Windows audio is busy",
    "wmiprvse.exe": "Windows management services are busy",
    "compattelrunner.exe": "Windows is running its compatibility checks",
    "explorer.exe": "File Explorer (and the taskbar) is busy",
    "csrss.exe": "Windows itself is busy",
}
NEVER_CLOSE = set(SYSTEM_NOTES) | {
    "registry", "smss.exe", "wininit.exe", "winlogon.exe", "services.exe", "lsass.exe", "fontdrvhost.exe",
    "sihost.exe", "ctfmon.exe", "searchhost.exe", "startmenuexperiencehost.exe", "shellexperiencehost.exe",
    "textinputhost.exe", "runtimebroker.exe", "applicationframehost.exe", "msedgewebview2.exe",
}
IGNORE = {"system idle process", "idle"}


@dataclass
class App:
    key: str  # exe name, lower case
    cpu: float = 0.0  # % of all cores
    mem: int = 0  # private bytes
    pids: list[int] = field(default_factory=list)
    tabs: int | None = None

    @property
    def name(self) -> str:
        return FRIENDLY.get(self.key) or re.sub(r"\.exe$", "", self.key).replace("-", " ").title()

    @property
    def note(self) -> str | None:
        return SYSTEM_NOTES.get(self.key)

    @property
    def closable(self) -> bool:
        return self.key not in NEVER_CLOSE


def gb(n: int) -> str:
    return f"{n / 2**30:.1f} GB" if n >= 2**30 * 0.95 else f"{round(n / 2**20)} MB"


# ---- looking (blocking: run in a thread) ---------------------------------------------
def _nt_processes() -> list[tuple[int, int, str, int, int]]:
    """Every process in one system call, the way Task Manager reads them:
    (pid, parent pid, exe name, CPU time in 100 ns units, private bytes).
    psutil asks process by process, and for Windows' protected processes that
    falls back to a full scan each time: seconds per look instead of milliseconds."""
    import struct

    ntdll = ctypes.WinDLL("ntdll")
    size = ctypes.c_ulong(1 << 20)
    while True:
        buf = ctypes.create_string_buffer(size.value)
        status = ntdll.NtQuerySystemInformation(5, buf, size, ctypes.byref(size))  # SystemProcessInformation
        if status & 0xFFFFFFFF == 0xC0000004:  # STATUS_INFO_LENGTH_MISMATCH: grow and retry
            size = ctypes.c_ulong(size.value + (1 << 16))
            continue
        if status != 0:
            raise OSError(f"NtQuerySystemInformation failed: {status & 0xFFFFFFFF:#x}")
        break
    base = ctypes.addressof(buf)
    out = []
    off = 0
    while True:
        nxt = struct.unpack_from("<I", buf, off)[0]
        user, kernel = struct.unpack_from("<qq", buf, off + 40)
        name_len, _, name_ptr = struct.unpack_from("<HHxxxxQ", buf, off + 56)
        pid, ppid = struct.unpack_from("<QQ", buf, off + 80)
        private = struct.unpack_from("<Q", buf, off + 200)[0]
        name = ctypes.wstring_at(name_ptr, name_len // 2) if name_ptr and name_len else ("system idle process" if pid == 0 else "")
        out.append((pid, ppid, name, user + kernel, private))
        if not nxt:
            break
        off += nxt
    assert ctypes.addressof(buf) == base  # the name pointers point into buf: keep it alive until here
    return out


class Sampler:
    """One look at every process, grouped by app. CPU is the change in each
    process's CPU time since the previous look, so the first look reads idle."""

    def __init__(self) -> None:
        import psutil

        self.psutil = psutil
        self.cores = psutil.cpu_count() or 1
        self._cmd: dict[int, str] = {}  # pid -> command line (it never changes)
        self._prev: dict[int, int] = {}  # pid -> CPU time at the previous look
        self._prev_at = time.perf_counter()
        self._me = os.getpid()
        psutil.cpu_percent(None)

    def _cmdline(self, pid: int) -> str:
        if pid not in self._cmd:
            try:
                self._cmd[pid] = " ".join(self.psutil.Process(pid).cmdline()).lower()
            except Exception:
                self._cmd[pid] = ""
        return self._cmd[pid]

    @staticmethod
    def _own(me: int, parent: dict[int, int]) -> set[int]:
        """Jarvis itself: this process, two parents up (uv) and everything it started."""
        own = {me}
        p = parent.get(me)
        for _ in range(2):
            if p:
                own.add(p)
                p = parent.get(p)
        grew = True
        while grew:
            kids = {pid for pid, pp in parent.items() if pp in own and pid not in own and pid != pp}
            grew = bool(kids - own)
            own |= kids
        return own

    def sample(self) -> tuple[float, float, dict[str, App]]:
        ps = self.psutil
        total = ps.cpu_percent(None)
        mem_pct = ps.virtual_memory().percent
        rows = _nt_processes()
        now = time.perf_counter()
        elapsed = max(now - self._prev_at, 1e-3) * 1e7 * self.cores  # in 100 ns units, all cores
        self._prev_at = now
        own = self._own(self._me, {pid: ppid for pid, ppid, *_ in rows})
        prev, self._prev = self._prev, {}
        apps: dict[str, App] = {}
        for pid, _ppid, name, cpu_time, private in rows:
            self._prev[pid] = cpu_time
            key = name.lower()
            if not key or key in IGNORE or pid in own:
                continue
            if key == "msedge.exe" and "jarvis\\shell" in self._cmdline(pid):
                continue  # the HUD window's own Edge
            cpu = 100.0 * (cpu_time - prev[pid]) / elapsed if pid in prev else 0.0
            app = apps.setdefault(key, App(key))
            app.cpu += max(cpu, 0.0)
            app.mem += private
            app.pids.append(pid)
        for pid in list(self._cmd):
            if pid not in self._prev:
                del self._cmd[pid]
        return total, mem_pct, apps

    def tabs(self, app: App) -> int | None:
        """Browsers: roughly one renderer process per tab (and per site in a tab)."""
        if app.key not in BROWSERS:
            return None
        n = sum(1 for pid in app.pids
                if "--type=renderer" in (c := self._cmdline(pid)) and "--extension-process" not in c)
        return n or None

    def mem_pct(self) -> float:
        return self.psutil.virtual_memory().percent


# ---- closing (blocking) ----------------------------------------------------------------
def _windows_of(pids: set[int]) -> list[int]:
    """Visible top-level windows of these processes (what you'd click X on)."""
    if os.name != "nt":
        return []
    from ctypes import wintypes

    u = ctypes.windll.user32
    found: list[int] = []
    proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def each(hwnd, _):
        if u.IsWindowVisible(hwnd) and u.GetWindowTextLengthW(hwnd) > 0 and not u.GetWindow(hwnd, 4):  # GW_OWNER
            pid = wintypes.DWORD()
            u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value in pids:
                found.append(hwnd)
        return True

    u.EnumWindows(proto(each), 0)
    return found


def close_app(sampler: Sampler, key: str, wait: float = 8.0) -> str:
    """Ask every window of the app to close, as its X button would. Returns
    closed | stuck | nowindow. Never force-kills: unsaved work can still ask."""
    _, _, apps = sampler.sample()
    app = apps.get(key)
    if not app:
        return "closed"  # already gone
    hwnds = _windows_of(set(app.pids))
    if not hwnds:
        return "nowindow"
    u = ctypes.windll.user32
    for h in hwnds:
        u.PostMessageW(h, 0x0010, 0, 0)  # WM_CLOSE
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        time.sleep(0.5)
        if not _windows_of(set(app.pids)):
            return "closed"
    return "stuck"


# ---- deciding (pure, tested) -------------------------------------------------------------
class Judge:
    """Turns looks into at most one alert, with cooldowns."""

    def __init__(self) -> None:
        self.hot_since: float | None = None
        self.mem_hits = 0
        self.last_any = -1e9
        self.last_app: dict[str, float] = {}
        self.cpu_hist: dict[str, deque] = defaultdict(lambda: deque(maxlen=3))

    def look(self, now: float, total: float, mem_pct: float, apps: dict[str, App]) -> tuple[str, App] | None:
        for key, app in apps.items():
            self.cpu_hist[key].append(app.cpu)
        for key in list(self.cpu_hist):
            if key not in apps:
                self.cpu_hist[key].append(0.0)
                if not any(self.cpu_hist[key]):
                    del self.cpu_hist[key]

        if total >= CPU_HOT:
            self.hot_since = self.hot_since if self.hot_since is not None else now
        elif total < CPU_COOL:
            self.hot_since = None
        self.mem_hits = self.mem_hits + 1 if mem_pct >= MEM_FULL else 0

        reason = None
        if self.mem_hits >= 2:
            reason = "mem"
        elif self.hot_since is not None and now - self.hot_since >= HOT_FOR:
            reason = "cpu"
        if not reason or now - self.last_any < ANY_COOLDOWN or not apps:
            return None

        if reason == "cpu":
            avg = {k: sum(self.cpu_hist[k]) / len(self.cpu_hist[k]) for k in apps if self.cpu_hist[k]}
            ranked = sorted(apps.values(), key=lambda a: avg.get(a.key, 0), reverse=True)
        else:
            ranked = sorted(apps.values(), key=lambda a: a.mem, reverse=True)
        culprit = next((a for a in ranked if now - self.last_app.get(a.key, -1e9) >= APP_COOLDOWN), None)
        if not culprit:
            return None
        if reason == "cpu":
            culprit.cpu = sum(self.cpu_hist[culprit.key]) / len(self.cpu_hist[culprit.key])
        self.last_any = now
        self.last_app[culprit.key] = now
        self.hot_since = None
        self.mem_hits = 0
        return reason, culprit


def describe(reason: str, app: App, mem_pct: float, settings: dict[str, Any], asked: bool = False) -> str:
    """asked: you asked what's heavy (nothing is necessarily wrong), so no alarm in the wording."""
    across = f" across {app.tabs} tabs" if app.tabs and app.tabs > 1 else ""
    kind = ("top_cpu" if reason == "cpu" else "top_mem") if asked else ("hog_cpu" if reason == "cpu" else "hog_mem")
    return line(kind, settings, app=app.name, cpu=round(app.cpu), mem=gb(app.mem), across=across, pct=round(mem_pct))


# ---- the watcher -------------------------------------------------------------------------
_CLOSE = re.compile(r"^(?:yes|yeah|yep|ok|okay|sure|do it|please)?\s*(?:close|kill|quit|end|yeet)\s*(?:it|that|them|(?P<app>[a-z ]+?))?\s*(?:please|pls|plz|now)?$")
_YES = {"yes", "yeah", "yep", "sure", "do it", "ok", "okay", "yes please", "go ahead"}
_LEAVE = {"no", "nah", "nope", "leave it", "leave it open", "keep it", "dont", "no thanks", "its fine", "ignore it"}
_REPORT = re.compile(
    r"\b(?:what(?:s| is)\s+(?:eating|hogging|using|slowing)|why is my (?:laptop|pc|computer) (?:so )?(?:slow|hot|lagging|laggy)"
    r"|laptop check|(?:cpu|ram|memory) check|whats (?:using|eating) my (?:cpu|ram|memory))"
)


def match_hog(t: str, pending: bool) -> str | None:
    """t is normalised text. close / leave only while an offer stands; report any time."""
    if _REPORT.search(t):
        return "report"
    if pending:
        if t in _LEAVE:
            return "leave"
        if t in _YES or _CLOSE.match(t):
            return "close"
    return None


class HogWatch:
    def __init__(self, core: "Core", sampler_factory: Callable[[], Any] = Sampler,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.core = core
        self._factory = sampler_factory
        self._sampler: Any = None
        self.clock = clock
        self.judge = Judge()
        self.offer: dict[str, Any] | None = None
        self._task: asyncio.Task | None = None

    @property
    def sampler(self) -> Any:
        if self._sampler is None:
            self._sampler = self._factory()
        return self._sampler

    def pending(self) -> bool:
        return bool(self.offer and self.clock() - self.offer["at"] < OFFER_TTL)

    async def tick(self) -> None:
        total, mem_pct, apps = await asyncio.to_thread(self.sampler.sample)
        verdict = self.judge.look(self.clock(), total, mem_pct, apps)
        if verdict:
            await self._alert(*verdict, mem_pct)

    async def _windowed(self, app: App) -> bool:
        return bool(await asyncio.to_thread(_windows_of, set(app.pids)))

    async def _card(self, reason: str, app: App, mem_pct: float, asked: bool = False) -> tuple[str, dict[str, Any]]:
        settings = self.core.settings.get()
        app.tabs = await asyncio.to_thread(self.sampler.tabs, app)
        text = describe(reason, app, mem_pct, settings, asked)
        offer_id = None
        if app.note:
            text += " " + line("hog_system", settings, note=app.note)
        elif app.closable and await self._windowed(app):
            offer_id = uuid.uuid4().hex[:8]
            self.offer = {"id": offer_id, "key": app.key, "name": app.name, "at": self.clock()}
            text += " " + line("hog_ask", settings)
        elif app.closable:
            text += " " + line("hog_nowindow", settings)
        card = {
            "kind": "hog",
            "data": {
                "text": text, "app": app.name, "reason": reason, "offer": offer_id,
                "cpu": round(app.cpu), "mem": gb(app.mem), "mem_pct": round(mem_pct), "tabs": app.tabs,
            },
        }
        return text, card

    async def _alert(self, reason: str, app: App, mem_pct: float) -> None:
        core = self.core
        text, card = await self._card(reason, app, mem_pct)
        core.store.log_task("hog", f"{app.name}: {reason}")
        await core.announce("Laptop check", text, card)
        if core.focus.active():
            return  # the card waits in the conversation; no dock line, no voice
        short = f"{app.name}: {card['data']['mem']}" + (f", {app.tabs} tabs" if app.tabs and app.tabs > 1 else "")
        await core.hub.broadcast({"type": "hog", "text": short})
        spoken = core.settings.get()["behaviour"].get("hog_spoken", True)
        if spoken and core.may_speak("hog") and not core.voice.busy:
            core.voice.say_now(text)

    async def report(self) -> tuple[str, dict[str, Any]]:
        """You asked: what's eating the laptop right now."""
        s = self.sampler
        await asyncio.to_thread(s.sample)  # prime per-process CPU
        await asyncio.sleep(1.5)
        total, mem_pct, apps = await asyncio.to_thread(s.sample)
        if not apps:
            return "I can't see any apps right now.", {}
        by_mem = sorted(apps.values(), key=lambda a: a.mem, reverse=True)
        by_cpu = sorted(apps.values(), key=lambda a: a.cpu, reverse=True)
        reason = "cpu" if total >= 50 and mem_pct < 80 else "mem"
        top = by_cpu[0] if reason == "cpu" else by_mem[0]
        text, card = await self._card(reason, top, mem_pct, asked=True)
        others = [a for a in by_mem[:4] if a.key != top.key][:2]
        if others:
            text = f"Processor {round(total)}%, memory {round(mem_pct)}%. " + text + " Next: " + ", ".join(
                f"{a.name} {gb(a.mem)}" for a in others) + "."
        card["data"]["text"] = text
        card["data"]["cpu_total"] = round(total)
        return text, card

    async def close(self) -> str:
        settings = self.core.settings.get()
        if not self.pending():
            return line("hog_nothing", settings)
        offer, self.offer = self.offer, None
        result = await asyncio.to_thread(close_app, self.sampler, offer["key"])
        self.core.store.log_task("hog.close", f"{offer['name']}: {result}")
        if result == "closed":
            await asyncio.sleep(1.0)
            return line("hog_closed", settings, app=offer["name"], pct=round(self.sampler.mem_pct()))
        if result == "nowindow":
            return line("hog_nowindow", settings)
        return line("hog_stuck", settings, app=offer["name"])

    def leave(self) -> str:
        self.offer = None
        return line("hog_left", self.core.settings.get())

    async def run_forever(self) -> None:
        while True:
            try:
                if self.core.settings.get()["behaviour"].get("hog_watch", True):
                    await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("hog watch look failed")
            await asyncio.sleep(EVERY)

    def start(self) -> None:
        self._task = asyncio.get_running_loop().create_task(self.run_forever())

    def stop(self) -> None:
        if self._task:
            self._task.cancel()
