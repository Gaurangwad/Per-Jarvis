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
  card       {id, kind, data}
  done       {id, provider}
  error      {id, message}
  settings   {settings}
  usage      {usage}
  toast      {message, level}
  level      {value}                 mic level while listening / voice level while speaking (0..1)
  dismiss    {}                      a third clap withdrew the wake

HUD -> core
  ask {text} | cancel | listen | voice.sample | settings.update {patch} | history.clear | ping
  booking.choose {proposal, index} | booking.confirm {proposal} | booking.cancel {proposal}
  google.auth                       run the Google sign-in in the browser

Card kinds: weather, meetings, digest, email, slots, invite, booked, draft, google_auth
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from . import __version__
from .brain import AllProvidersFailed, Brain, build_providers
from .cal.booking import Scheduler
from .commands import match_command
from .config import Settings
from .google.api import GoogleAPI
from .google.auth import GoogleAuth, NeedsGoogleAuth
from .hotkey import GlobalHotkey
from .mail.intents import match_booking, match_mail
from .store import Store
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
}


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
        tools = default_tools(self.settings.get) + google_tools(self)
        self.brain = Brain(self.settings.get, self.store, tools, providers_factory=providers_factory)
        self.current: asyncio.Task | None = None
        self.hotkey: GlobalHotkey | None = None
        self.voice = None  # VoiceEngine, started by the app lifespan when enabled

    def hello(self) -> dict[str, Any]:
        return {
            "type": "hello",
            "version": __version__,
            "settings": self.settings.get(),
            "usage": self.store.usage_today(),
            "providers": [p.name for p in build_providers(self.settings.get())],
            "voice": {"enabled": self.voice is not None, "mic": bool(self.voice and self.voice.mic_ok)},
            "google": {"client": GoogleAuth.has_client(), "signed_in": GoogleAuth.signed_in()},
        }

    async def summon(self, via: str) -> None:
        await self.hub.broadcast({"type": "summon", "via": via})

    async def handle(self, msg: dict[str, Any]) -> None:
        kind = msg.get("type")
        if kind == "ask":
            text = str(msg.get("text", "")).strip()
            if text:
                await self.start_ask(text)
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
        elif kind == "settings.update":
            patch = msg.get("patch")
            if isinstance(patch, dict):
                new = self.settings.update(patch)
                if self.voice:
                    self.voice.reload_settings()
                await self.hub.broadcast({"type": "settings", "settings": new})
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
        elif kind == "history.clear":
            self.store.clear_history()
            await self.hub.broadcast({"type": "toast", "message": "Conversation cleared", "level": "info"})

    async def start_ask(self, text: str, spoken: bool = False) -> None:
        if self.current and not self.current.done():
            self.current.cancel()
        self.current = asyncio.create_task(self._ask(text))

    async def _ask(self, text: str) -> None:
        ask_id = uuid.uuid4().hex[:8]
        emit = self.hub.broadcast
        await emit({"type": "ask", "id": ask_id, "text": text})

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


    async def _local(self, text: str, ask_id: str) -> bool:
        """Mail (kept off the cloud brain) and booking replies (only the user can confirm)."""
        emit = self.hub.broadcast
        reply, card, toast, remember = None, None, None, True

        booking = match_booking(text) if self.scheduler.pending() else None
        mail = None if booking else match_mail(text)
        if not (booking or mail):
            return False
        try:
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
        await emit({"type": "token", "id": ask_id, "text": reply or ""})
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

    async def _google_sign_in(self) -> None:
        await self.hub.broadcast({"type": "toast", "message": "Opening Google sign-in in your browser…", "level": "info"})
        try:
            await asyncio.to_thread(self.google_auth.sign_in)
        except Exception as exc:
            await self.hub.broadcast({"type": "toast", "message": f"Google sign-in failed: {exc}", "level": "error"})
            return
        await self.hub.broadcast({"type": "toast", "message": "Google connected", "level": "success"})
        await self.hub.broadcast(self.hello())


def create_app(core: Core | None = None, enable_hotkey: bool = True, enable_voice: bool = False) -> FastAPI:
    core = core or Core()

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
        yield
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

    return app
