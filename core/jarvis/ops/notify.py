"""Phone pushes: a free Telegram bot is the main channel, ntfy is the backup.

Rules from the plan, enforced here:
- Pushes are short status lines. Callers never pass email text (subjects,
  bodies, snippets); counts and names of your own meetings only.
- The ntfy topic is a secret (on the public server the topic is the
  password), so it lives in Credential Manager with the bot token.
- Tokens go in URLs for Telegram, so httpx request logging is kept off.

CLI (run from core/):
    uv run python -m jarvis.ops.notify telegram   # save bot token, find your chat id
    uv run python -m jarvis.ops.notify ntfy       # make and save a long random topic
    uv run python -m jarvis.ops.notify test       # send a test push
    uv run python -m jarvis.ops.notify status
"""

from __future__ import annotations

import asyncio
import getpass
import logging
import secrets as pysecrets
import sys
from dataclasses import dataclass, field
from typing import Any, Callable, Literal

import httpx

from ..secrets import get_secret, set_secret

log = logging.getLogger(__name__)
logging.getLogger("httpx").setLevel(logging.WARNING)  # its INFO lines would print the bot token

Priority = Literal["high", "normal", "low"]
NTFY_PRIORITY = {"high": "high", "normal": "default", "low": "low"}
TELEGRAM = "https://api.telegram.org/bot{token}/{method}"
MAX_LEN = 900  # a push is a status line, not a document


def configured() -> dict[str, bool]:
    return {
        "telegram": bool(get_secret("TELEGRAM_BOT_TOKEN") and get_secret("TELEGRAM_CHAT_ID")),
        "ntfy": bool(get_secret("NTFY_TOPIC")),
    }


@dataclass
class PushResult:
    sent: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)
    skipped: str | None = None

    @property
    def ok(self) -> bool:
        return bool(self.sent)


class Notifier:
    def __init__(self, settings_getter: Callable[[], dict[str, Any]],
                 transport: httpx.AsyncBaseTransport | None = None,
                 secret: Callable[[str], str | None] | None = None) -> None:
        self.settings_getter = settings_getter
        self.transport = transport
        # Looked up at call time, so tests can swap the module's get_secret.
        self.secret = secret or (lambda name: get_secret(name))
        self.last_error: str | None = None
        # Focus mode holds pushes back: given a category, says whether it's muted right now.
        self.muted: Callable[[str], bool] = lambda category: False

    def _channels(self) -> list[str]:
        cfg = self.settings_getter().get("notify", {})
        choice = cfg.get("channel", "auto")
        have = {
            "telegram": bool(self.secret("TELEGRAM_BOT_TOKEN") and self.secret("TELEGRAM_CHAT_ID")),
            "ntfy": bool(self.secret("NTFY_TOPIC")),
        }
        if choice == "off":
            return []
        if choice == "both":
            return [c for c in ("telegram", "ntfy") if have[c]]
        if choice in ("telegram", "ntfy"):
            return [choice] if have[choice] else []
        # auto: Telegram first; ntfy only if Telegram isn't set up or fails.
        return [c for c in ("telegram", "ntfy") if have[c]]

    async def push(self, category: str, text: str, priority: Priority = "normal",
                   title: str = "Jarvis") -> PushResult:
        """Send one short line to the phone. Never raises."""
        cfg = self.settings_getter().get("notify", {})
        result = PushResult()
        if category != "test" and not cfg.get(category, True):
            result.skipped = f"{category} pushes are off"
            return result
        if category != "test" and self.muted(category):
            result.skipped = "focus mode is on"
            return result
        channels = self._channels()
        if not channels:
            result.skipped = "no push channel set up"
            return result
        text = text.strip()
        if len(text) > MAX_LEN:
            text = text[: MAX_LEN - 1] + "…"
        auto = cfg.get("channel", "auto") == "auto"
        async with httpx.AsyncClient(timeout=10, transport=self.transport) as client:
            for channel in channels:
                try:
                    if channel == "telegram":
                        await self._telegram(client, text, priority, title)
                    else:
                        await self._ntfy(client, text, priority, title, cfg.get("ntfy_server", "https://ntfy.sh"))
                    result.sent.append(channel)
                    if auto:
                        break  # the backup is only for when the main channel fails
                except Exception as exc:
                    result.failed[channel] = _describe(exc)
                    log.warning("push via %s failed: %s", channel, result.failed[channel])
        self.last_error = None if result.ok else "; ".join(f"{k}: {v}" for k, v in result.failed.items()) or None
        return result

    async def _telegram(self, client: httpx.AsyncClient, text: str, priority: Priority, title: str) -> None:
        token = self.secret("TELEGRAM_BOT_TOKEN") or ""
        body = {
            "chat_id": self.secret("TELEGRAM_CHAT_ID"),
            "text": f"{title}\n{text}" if title and title != "Jarvis" else text,
            "disable_notification": priority == "low",
            "disable_web_page_preview": True,
        }
        r = await client.post(TELEGRAM.format(token=token, method="sendMessage"), json=body)
        if r.status_code != 200:
            raise PushError(f"Telegram answered {r.status_code}: {_tg_desc(r)}")

    async def _ntfy(self, client: httpx.AsyncClient, text: str, priority: Priority, title: str, server: str) -> None:
        topic = self.secret("NTFY_TOPIC") or ""
        headers = {"Title": title.encode("ascii", "ignore").decode() or "Jarvis",
                   "Priority": NTFY_PRIORITY[priority], "Tags": "robot"}
        r = await client.post(f"{server.rstrip('/')}/{topic}", content=text.encode("utf-8"), headers=headers)
        if r.status_code >= 300:
            raise PushError(f"ntfy answered {r.status_code}")


class PushError(RuntimeError):
    pass


def _tg_desc(r: httpx.Response) -> str:
    try:
        return str(r.json().get("description", ""))[:120]
    except Exception:
        return ""


def _describe(exc: Exception) -> str:
    # httpx errors can carry the request URL, which holds the bot token: never show it.
    if isinstance(exc, PushError):
        return str(exc)
    if isinstance(exc, httpx.TimeoutException):
        return "timed out"
    if isinstance(exc, httpx.HTTPError):
        return "network error"
    return type(exc).__name__


# --------------------------------------------------------------------- CLI
def _settings() -> dict[str, Any]:
    from ..config import Settings

    return Settings().get()


async def _tg(method: str, token: str, **params: Any) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=15) as client:
        r = await client.post(TELEGRAM.format(token=token, method=method), json=params)
    data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if not data.get("ok"):
        raise PushError(f"Telegram said: {data.get('description') or r.status_code}")
    return data["result"]


async def _setup_telegram() -> int:
    print("1. In Telegram, open @BotFather, send /newbot, and copy the token it gives you.")
    token = getpass.getpass("Bot token (input hidden): ").strip()
    if not token:
        print("Nothing entered; unchanged.")
        return 1
    try:
        me = await _tg("getMe", token)
    except Exception as exc:
        print(f"That token didn't work ({_describe(exc)}). Check it and run this again.")
        return 1
    print(f"Token works: @{me.get('username')}.")
    input(f"2. On your iPhone, open t.me/{me.get('username')}, tap Start (or send 'hi'), then press Enter here... ")
    try:
        updates = await _tg("getUpdates", token, timeout=0)
    except Exception as exc:
        print(f"Couldn't read messages: {_describe(exc)}")
        return 1
    chats = [u["message"]["chat"] for u in updates if u.get("message", {}).get("chat", {}).get("type") == "private"]
    if not chats:
        print("No message from you yet. Send the bot a message, then run this again.")
        return 1
    chat = chats[-1]
    set_secret("TELEGRAM_BOT_TOKEN", token)
    set_secret("TELEGRAM_CHAT_ID", str(chat["id"]))
    who = chat.get("first_name") or chat.get("username") or "you"
    await _tg("sendMessage", token, chat_id=chat["id"], text="Jarvis is connected. Pushes will arrive here.")
    print(f"Saved the token and chat id (chat with {who}) to Windows Credential Manager. Check your phone.")
    return 0


def _setup_ntfy() -> int:
    topic = "jarvis-" + pysecrets.token_hex(12)
    set_secret("NTFY_TOPIC", topic)
    print("Saved a new random ntfy topic to Windows Credential Manager.")
    print("In the ntfy iPhone app: tap +, turn off 'Use another server', and subscribe to:")
    print(f"    {topic}")
    print("Treat it like a password: anyone with the topic name can read and send pushes.")
    return 0


async def _test() -> int:
    n = Notifier(_settings)
    result = await n.push("test", "Test push from Jarvis. If you can read this, phone alerts work.")
    if result.ok:
        print("Sent via " + ", ".join(result.sent))
        return 0
    print("Not sent: " + (result.skipped or "; ".join(f"{k}: {v}" for k, v in result.failed.items())))
    return 1


def _main(argv: list[str]) -> int:
    cmd = argv[0] if argv else ""
    if cmd == "telegram":
        return asyncio.run(_setup_telegram())
    if cmd == "ntfy":
        return _setup_ntfy()
    if cmd == "test":
        return asyncio.run(_test())
    if cmd == "status":
        have = configured()
        print(f"Telegram: {'set up' if have['telegram'] else 'not set up'}")
        print(f"ntfy:     {'set up' if have['ntfy'] else 'not set up'}")
        print(f"Channel:  {_settings().get('notify', {}).get('channel', 'auto')}")
        return 0
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
