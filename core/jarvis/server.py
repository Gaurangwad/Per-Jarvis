"""FastAPI app: one WebSocket on localhost that the HUD connects to.

Core -> HUD events
  hello      {settings, usage, providers, version}
  summon     {via: "hotkey" | "clap"}
  state      {value: idle | listening | thinking | speaking}
  ask        {id, text}              echo of the question (for every connected HUD)
  token      {id, text}              streamed answer text
  reset      {id}                    drop partial text (provider fell over mid-answer)
  notice     {id, text}              e.g. "gemini unavailable, trying groq"
  tool       {id, name, args}        a tool started
  sources    {id, items: [{title, url}]}
  ask        {id, text, origin?}     origin "jarvis" = Jarvis spoke first (morning brief, day summary)
  card       {id, kind, data}
  done       {id, provider}
  error      {id, message}
  settings   {settings}
  usage      {usage}
  toast      {message, level}
  level      {value}                 mic level while listening / voice level while speaking (0..1)
  dismiss    {}                      a third clap withdrew the wake
  window     {mode: full | dock | hidden}
  focus      {until, minutes}        focus mode on (until set) or off
  cricket    {match}                 the followed team's live / today's match, or null
  cricket.event {kind, text, match}  wicket | star_in | star_50 | star_100 | result
  hog        {text}                  the laptop ran hot / memory filled: a short line for the dock
  wormsign   {active, pending?, stage?, minutes?, what?, text?, surface?}  doomscrolling in work hours

HUD -> core
  ask {text} | cancel | listen | voice.sample | clap.test | settings.update {patch} | history.clear | ping
  window.hide {refocus} | window.show (dock clicked) | window.away (dock closed)
  dock.frame {w, h, rgba}            the dock's picture (base64 RGBA), drawn by the HUD (dock.py)
  booking.choose {proposal, index} | booking.confirm {proposal} | booking.cancel {proposal}
  hog.close {offer} | hog.dismiss {offer}   the hog card's buttons (same as saying "close it" / "leave it")
  google.auth                       run the Google sign-in in the browser
  ops.run {job: brief | summary}    run a daily job now, phone push included
  notify.test                       send a test push to the phone

Card kinds: weather, meetings, digest, email, slots, invite, booked, draft, google_auth, brief, summary, hog
"""

from __future__ import annotations

import asyncio
import base64
import logging
import uuid
from pathlib import Path
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles

from . import __version__
from .brain import AllProvidersFailed, Brain, build_providers
from .cal.booking import Scheduler
from .commands import _norm, match_command
from .config import Settings
from .google.api import GoogleAPI
from .google.auth import GoogleAuth, NeedsGoogleAuth
from .hotkey import GlobalHotkey
from .mail.intents import match_booking, match_mail
from .ops.daily import DailyRunner
from .ops.focus import Focus, match_focus
from .ops.hogs import HogWatch, match_hog
from .ops.memes import Memes
from .ops.wormsign import CLOSE_PLEASE, Wormsign
from .ops.sky import SkyWatcher
from .ops.cricket import CricketWatcher
from .ops.intents import match_ops
from .ops.notify import Notifier, configured
from .store import Store
from .memory import memory_tools
from .tools import default_tools
from .tools.google_tools import google_tools, run_digest, run_read_from

log = logging.getLogger("jarvis")

ALLOWED_ORIGINS = {
    None,  # non-browser clients (tests, CLI)
    "http://localhost:1420",  # Vite dev server / Tauri dev
    "http://127.0.0.1:1420",
    "tauri://localhost",  # Tauri on macOS/Linux
    "http://tauri.localhost",  # Tauri on Windows
    "https://tauri.localhost",
    "http://127.0.0.1:8765",  # the HUD served by the core itself (Edge app window, see shell.py)
    "http://localhost:8765",
}

HUD_DIST = Path(__file__).resolve().parents[2] / "hud" / "dist"


class Hub:
    def __init__(self) -> None:
        self.clients: set[WebSocket] = set()
        # In-process subscribers (the voice engine speaks streamed answers).
        self.listeners: list = []

    async def broadcast(self, event: dict[str, Any]) -> None:
        dead = []
        for ws in list(self.clients):
            try:
                await ws.send_json(event)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)
        for listener in list(self.listeners):
            try:
                await listener(event)
            except Exception:
                log.exception("hub listener failed")


class Core:
    def __init__(self, settings: Settings | None = None, store: Store | None = None,
                 providers_factory=build_providers, google_api: GoogleAPI | None = None) -> None:
        self.settings = settings or Settings()
        self.store = store or Store()
        self.hub = Hub()
        self.google_auth = GoogleAuth()
        self.google = google_api or GoogleAPI(self.google_auth.access_token)
        self.scheduler = Scheduler(self.google, self.settings.get, self.store)
        self.notifier = Notifier(self.settings.get)
        self.daily = DailyRunner(self)
        self.focus = Focus(self)
        self.notifier.muted = self._push_muted
        self.sky = SkyWatcher(self)
        self.cricket = CricketWatcher(self)
        self.hogs = HogWatch(self)
        self.wormsign = Wormsign(self)
        self.memes = Memes(self)
        tools = default_tools(self.settings.get) + google_tools(self) + memory_tools(self)
        self.brain = Brain(self.settings.get, self.store, tools, providers_factory=providers_factory)
        self.brain.memes = self.memes.current
        self.current: asyncio.Task | None = None
        self.hotkey: GlobalHotkey | None = None
        self.voice = None  # VoiceEngine, started by the app lifespan when enabled
        self.shell = None  # Shell (Edge app window), when the core runs as the desktop app
        self.updates = None  # UpdateWatcher, in desktop-app mode

    def hello(self) -> dict[str, Any]:
        return {
            "type": "hello",
            "version": __version__,
            "settings": self.settings.get(),
            "usage": self.store.usage_today(),
            "providers": [p.name for p in build_providers(self.settings.get())],
            "voice": {"enabled": self.voice is not None, "mic": bool(self.voice and self.voice.mic_ok)},
            "google": {"client": GoogleAuth.has_client(), "signed_in": GoogleAuth.signed_in()},
            "notify": {**configured(), "last_error": self.notifier.last_error},
            "memories": self.store.memories(),
            "sky": self.sky.latest,
            "focus": self.focus.state(),
            "cricket": self.cricket.latest,
            "wormsign": self.wormsign.latest,
            "window": self.shell.mode if self.shell else "full",
        }

    def _dock_position(self) -> str | None:
        b = self.settings.get()["behaviour"]
        return (b.get("dock_position") or "right") if b.get("dock", True) else None

    def _allowed_in_focus(self, kind: str) -> bool:
        if kind in ("test", "booked"):  # things you just asked for
            return True
        return kind == "prep" and self.settings.get()["behaviour"].get("focus_allow_prep", True)

    def _push_muted(self, category: str) -> bool:
        return self.focus.active() and not self._allowed_in_focus(category)

    def may_speak(self, kind: str) -> bool:
        """Jarvis speaking up on its own (not answering you): never during focus, unless allowed."""
        if not self.voice:
            return False
        return not self.focus.active() or self._allowed_in_focus(kind)

    async def summon(self, via: str) -> None:
        if self.shell and not await asyncio.to_thread(self.shell.show):
            return  # the window was closed and is reopening; the page shows itself on load
        if self.shell:
            await self.hub.broadcast({"type": "window", "mode": self.shell.mode})
        await self.hub.broadcast({"type": "summon", "via": via})
        note = self.updates.toast() if self.updates else None
        if note:
            await self.hub.broadcast(note)

    async def handle(self, msg: dict[str, Any]) -> None:
        kind = msg.get("type")
        if kind == "ask":
            text = str(msg.get("text", "")).strip()
            if text:
                await self.start_ask(text)
        elif kind == "window.hide":
            if self.shell:
                await asyncio.to_thread(self.shell.hide, bool(msg.get("refocus", True)), self._dock_position())
                await self.hub.broadcast({"type": "window", "mode": self.shell.mode})
        elif kind == "window.show":
            await self.summon("dock")
        elif kind == "window.away":
            if self.wormsign.active():
                # The worm won't be shooed with a click: open Jarvis, where "close please" works.
                await self.summon("dock")
            elif self.shell:
                await asyncio.to_thread(self.shell.away)
                await self.hub.broadcast({"type": "window", "mode": self.shell.mode})
        elif kind == "dock.frame":
            if self.shell and self.shell.dock:
                try:
                    rgba = base64.b64decode(str(msg.get("rgba", "")))
                    await asyncio.to_thread(self.shell.dock.set_frame, int(msg.get("w", 0)), int(msg.get("h", 0)), rgba)
                except (ValueError, TypeError):
                    pass
        elif kind == "cancel":
            if self.current and not self.current.done():
                self.current.cancel()
            if self.voice:
                self.voice.stop_speaking()
        elif kind == "listen":
            if self.voice:
                self.voice.listen(6.0)
            else:
                await self.hub.broadcast({"type": "toast", "message": "Voice is off (core started with --no-voice)", "level": "error"})
        elif kind == "voice.sample":
            if self.voice:
                self.voice.say_now("Good evening. Jarvis here, all systems nominal.")
        elif kind == "clap.test":
            if self.voice:
                await self.voice.clap_test()
        elif kind == "settings.update":
            patch = msg.get("patch")
            if isinstance(patch, dict):
                new = self.settings.update(patch)
                if self.voice:
                    self.voice.reload_settings()
                await self.hub.broadcast({"type": "settings", "settings": new})
                if self.shell and self.shell.mode == "dock" and "behaviour" in patch:
                    # Dock switched off or moved while showing: follow it.
                    await asyncio.to_thread(self.shell.hide, False, self._dock_position())
                    await self.hub.broadcast({"type": "window", "mode": self.shell.mode})
        elif kind in ("hog.close", "hog.dismiss"):
            # A click is user input: same path as saying it.
            await self.start_ask("close it" if kind == "hog.close" else "leave it")
        elif kind in ("booking.choose", "booking.confirm", "booking.cancel"):
            # A click is user input, so it goes through the same local path as typing it.
            proposal = msg.get("proposal")
            if proposal in self.scheduler.proposals:
                self.scheduler.latest = proposal
            text = {"booking.confirm": "confirm", "booking.cancel": "cancel"}.get(kind)
            if kind == "booking.choose":
                text = f"option {int(msg.get('index', 0)) + 1}"
            await self.start_ask(text)
        elif kind == "google.auth":
            asyncio.create_task(self._google_sign_in())
        elif kind == "ops.run":
            job = msg.get("job")
            if job in ("brief", "summary"):
                asyncio.create_task(self._run_job(job))
        elif kind == "notify.test":
            asyncio.create_task(self._test_push())
        elif kind == "memory.forget":
            if self.store.delete_memory(int(msg.get("id", 0))):
                await self.hub.broadcast({"type": "memories", "items": self.store.memories()})
        elif kind == "history.clear":
            self.store.clear_history()
            await self.hub.broadcast({"type": "toast", "message": "Conversation cleared", "level": "info"})

    async def start_ask(self, text: str, spoken: bool = False) -> None:
        if self.current and not self.current.done():
            self.current.cancel()
        self.current = asyncio.create_task(self._ask(text, spoken))

    async def _ask(self, text: str, spoken: bool = False) -> None:
        ask_id = uuid.uuid4().hex[:8]
        emit = self.hub.broadcast
        # spoken: asked out loud (maw click, double clap), so the answer is said out loud too.
        await emit({"type": "ask", "id": ask_id, "text": text, **({"spoken": True} if spoken else {})})

        t = _norm(text)
        if await self._laptop(t, ask_id):
            return

        focus = match_focus(t)
        if focus:
            if focus.kind == "start":
                reply = await self.focus.start(focus.minutes)
            elif focus.kind == "stop":
                reply = await self.focus.stop()
            else:
                reply = self.focus.status()
            await emit({"type": "token", "id": ask_id, "text": reply})
            await emit({"type": "done", "id": ask_id, "provider": "local"})
            return

        cmd = match_command(text)
        if cmd:
            if cmd.patch:
                new = self.settings.update(cmd.patch)
                if self.voice:
                    self.voice.reload_settings()
                await emit({"type": "settings", "settings": new})
            if cmd.clear_history:
                self.store.clear_history()
            await emit({"type": "token", "id": ask_id, "text": cmd.reply})
            await emit({"type": "done", "id": ask_id, "provider": "local"})
            return

        await emit({"type": "state", "value": "thinking"})
        try:
            if await self._local(text, ask_id):
                return
            await self.brain.ask(text, emit, ask_id=ask_id)
        except asyncio.CancelledError:
            await emit({"type": "done", "id": ask_id, "provider": "cancelled"})
            raise
        except AllProvidersFailed as exc:
            await emit({"type": "error", "id": ask_id, "message": str(exc)})
        except Exception as exc:  # never let one bad answer kill the core
            log.exception("ask failed")
            await emit({"type": "error", "id": ask_id, "message": f"Something broke: {exc}"})
        finally:
            if not (self.voice and self.voice.busy):  # the voice engine owns the state while speaking
                await emit({"type": "state", "value": "idle"})
            await emit({"type": "usage", "usage": self.store.usage_today()})


    async def _laptop(self, t: str, ask_id: str) -> bool:
        """The worm's "close please", and the hog watch's "close it" / "what's eating my laptop"."""
        emit = self.hub.broadcast
        card = None
        if t in CLOSE_PLEASE and (self.wormsign.active() or self.wormsign.stage or not self.hogs.pending()):
            reply = await self.wormsign.close_please()
        else:
            hog = match_hog(t, self.hogs.pending())
            if not hog:
                return False
            if hog == "report":
                await emit({"type": "state", "value": "thinking"})
                try:
                    reply, card = await self.hogs.report()
                finally:
                    await emit({"type": "state", "value": "idle"})
            elif hog == "close":
                await emit({"type": "state", "value": "thinking"})
                try:
                    reply = await self.hogs.close()
                finally:
                    await emit({"type": "state", "value": "idle"})
            else:
                reply = self.hogs.leave()
        if card:
            await emit({"type": "card", "id": ask_id, **card})
        vocal = self.settings.get()["voice"].get("mode") == "vocal"
        await emit({"type": "token", "id": ask_id, "text": reply if (vocal or not card) else ""})
        await emit({"type": "done", "id": ask_id, "provider": "local"})
        return True

    async def _local(self, text: str, ask_id: str) -> bool:
        """Mail (kept off the cloud brain) and booking replies (only the user can confirm)."""
        emit = self.hub.broadcast
        reply, card, toast, remember = None, None, None, True

        booking = match_booking(text) if self.scheduler.pending() else None
        mail = None if booking else match_mail(text)
        ops = None if (booking or mail) else match_ops(text)
        if not (booking or mail or ops):
            return False
        try:
            if ops == "brief":
                from .ops.brief import run_brief

                brief = await run_brief(self, push=False)  # you're at the laptop: no phone ping
                reply, card = brief.spoken, brief.card
            elif ops == "summary":
                from .ops.summary import run_summary, summary_card

                summary = await run_summary(self, self.daily.now().date(), push=False)
                reply, card = summary.recap, summary_card(summary)
            if booking and booking.kind == "pick":
                result = self.scheduler.choose(booking.option - 1)
                card = result.card
                c = result.content
                reply = c.get("error") or f"{c['slot']} with {c['with']}. Say confirm to book it, or cancel."
            elif booking and booking.kind == "confirm":
                reply, data = await self.scheduler.confirm()
                if data:
                    card = {"kind": "booked", "data": data}
                    toast = ("Meeting booked", "success")
                    await self.notifier.push("booked", f"Meeting booked: {data.get('title') or 'meeting'} with {data.get('person', '?')}, {data.get('label', '')}".rstrip(", "), "high")
            elif booking and booking.kind == "cancel":
                reply = self.scheduler.cancel()
            elif mail and mail.kind == "digest":
                reply, card = await run_digest(self, mail.hours)
                remember = False  # mail text never goes into history the cloud brain sees
            elif mail and mail.kind == "read_from":
                reply, card = await run_read_from(self, mail.who or "")
                remember = False
        except NeedsGoogleAuth as exc:
            reply = f"{exc} Use the Connect Google button."
            card = {"kind": "google_auth", "data": {"message": str(exc)}}
            remember = False

        if card:
            await emit({"type": "card", "id": ask_id, **card})
        # The brief and summary cards say it all on screen; the words are for vocal mode (and history).
        card_only = ops and self.settings.get()["voice"].get("mode") != "vocal"
        await emit({"type": "token", "id": ask_id, "text": "" if card_only else (reply or "")})
        await emit({"type": "done", "id": ask_id, "provider": "local"})
        if toast:
            await emit({"type": "toast", "message": toast[0], "level": toast[1]})
        if remember:
            self.store.add_message("user", text)
            self.store.add_message("assistant", reply or "")
        else:
            self.store.add_message("user", text)
            self.store.add_message("assistant", "(Shown on screen; mail content kept on the laptop.)")
        return True

    async def announce(self, label: str, text: str, card: dict[str, Any] | None = None) -> None:
        """An exchange Jarvis starts itself (morning brief, day summary)."""
        ask_id = uuid.uuid4().hex[:8]
        emit = self.hub.broadcast
        await emit({"type": "ask", "id": ask_id, "text": label, "origin": "jarvis"})
        if card:
            await emit({"type": "card", "id": ask_id, **card})
        if not card or self.settings.get()["voice"].get("mode") == "vocal":  # vocal mode speaks the tokens
            await emit({"type": "token", "id": ask_id, "text": text})
        await emit({"type": "done", "id": ask_id, "provider": "local"})

    async def _run_job(self, job: str) -> None:
        try:
            await self.daily.run_job(job)
        except Exception as exc:
            log.exception("job %s failed", job)
            await self.hub.broadcast({"type": "toast", "message": f"{job} failed: {exc}", "level": "error"})
            return
        await self.hub.broadcast(self.hello())  # refreshes the push status in settings

    async def _test_push(self) -> None:
        result = await self.notifier.push("test", "Test push from Jarvis. Phone alerts work.")
        if result.ok:
            await self.hub.broadcast({"type": "toast", "message": "Test push sent via " + " and ".join(result.sent), "level": "success"})
        else:
            why = result.skipped or "; ".join(f"{k}: {v}" for k, v in result.failed.items())
            await self.hub.broadcast({"type": "toast", "message": f"Push not sent: {why}", "level": "error"})
        await self.hub.broadcast(self.hello())

    async def _google_sign_in(self) -> None:
        await self.hub.broadcast({"type": "toast", "message": "Opening Google sign-in in your browser…", "level": "info"})
        try:
            await asyncio.to_thread(self.google_auth.sign_in)
        except Exception as exc:
            await self.hub.broadcast({"type": "toast", "message": f"Google sign-in failed: {exc}", "level": "error"})
            return
        await self.hub.broadcast({"type": "toast", "message": "Google connected", "level": "success"})
        await self.hub.broadcast(self.hello())


def create_app(core: Core | None = None, enable_hotkey: bool = True, enable_voice: bool = False,
               enable_daily: bool = False, window_url: str | None = None) -> FastAPI:
    """window_url: run as the desktop app, opening the HUD there in an Edge app window."""
    core = core or Core()
    if window_url:
        from .shell import Shell

        core.shell = Shell(window_url)
        from .updates import UpdateWatcher

        core.updates = UpdateWatcher(core)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if enable_hotkey:
            loop = asyncio.get_running_loop()
            spec = core.settings.get()["behaviour"]["hotkey"]
            core.hotkey = GlobalHotkey(spec, lambda: loop.create_task(core.summon("hotkey")), loop)
            core.hotkey.start()
        if enable_voice:
            from .voice.engine import VoiceEngine

            core.voice = VoiceEngine(core, asyncio.get_running_loop())
            core.voice.start()
        if enable_daily:
            core.daily.start()
            core.sky.start()
            core.cricket.start()
            core.hogs.start()
            core.wormsign.start()
            core.memes.start()
        core.focus.resume()
        if core.shell and core.shell.ok:
            from .dock import NativeDock

            loop = asyncio.get_running_loop()

            def dock_clicked(hit: str) -> None:  # on the dock's thread
                msg = {"type": "window.show" if hit == "open" else "window.away"}
                loop.call_soon_threadsafe(lambda: loop.create_task(core.handle(msg)))

            core.shell.dock = NativeDock(dock_clicked)
            core.shell.dock.start()
        if core.shell:
            async def open_window() -> None:
                await asyncio.sleep(0.5)  # let uvicorn start listening first
                await asyncio.to_thread(core.shell.show)

            asyncio.get_running_loop().create_task(open_window())

            async def guard_dock() -> None:
                while True:
                    await asyncio.sleep(2)
                    try:
                        await asyncio.to_thread(core.shell.guard)
                    except Exception:
                        log.exception("dock guard failed")

            dock_guard = asyncio.get_running_loop().create_task(guard_dock())
        if core.updates:
            core.updates.start()
        yield
        if core.shell:
            dock_guard.cancel()
            if core.shell.dock:
                core.shell.dock.stop()
        core.daily.stop()
        core.sky.stop()
        core.cricket.stop()
        core.hogs.stop()
        core.wormsign.stop()
        core.memes.stop()
        if core.updates:
            core.updates.stop()
        if core.hotkey:
            core.hotkey.stop()
        if core.voice:
            core.voice.stop()

    app = FastAPI(title="Jarvis core", version=__version__, lifespan=lifespan)
    app.state.core = core

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {"ok": True, "version": __version__, "clients": len(core.hub.clients)}

    @app.post("/summon")
    async def summon_endpoint() -> dict[str, bool]:
        """Lets a tray icon, script or Stream Deck bring the HUD up."""
        await core.summon("api")
        return {"ok": True}

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket) -> None:
        origin = ws.headers.get("origin")
        if origin not in ALLOWED_ORIGINS:
            log.warning("rejected websocket from origin %s", origin)
            await ws.close(code=1008)
            return
        await ws.accept()
        core.hub.clients.add(ws)
        await ws.send_json(core.hello())
        try:
            while True:
                msg = await ws.receive_json()
                if isinstance(msg, dict):
                    if msg.get("type") == "ping":
                        await ws.send_json({"type": "pong"})
                    else:
                        await core.handle(msg)
        except WebSocketDisconnect:
            pass
        finally:
            core.hub.clients.discard(ws)

    # The built HUD (npm run build), so the desktop app needs no Node or dev server.
    if HUD_DIST.is_dir():
        app.mount("/", StaticFiles(directory=HUD_DIST, html=True), name="hud")

    return app
