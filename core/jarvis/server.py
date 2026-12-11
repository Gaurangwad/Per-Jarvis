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
from .commands import match_command
from .config import Settings
from .hotkey import GlobalHotkey
from .store import Store
from .tools import default_tools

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
                 providers_factory=build_providers) -> None:
        self.settings = settings or Settings()
        self.store = store or Store()
        self.hub = Hub()
        self.brain = Brain(self.settings.get, self.store, default_tools(self.settings.get),
                           providers_factory=providers_factory)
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
