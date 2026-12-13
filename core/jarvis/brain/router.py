"""The brain router: Gemini free -> Groq free (main, then a backup model) -> local Ollama.

All three speak the OpenAI chat-completions protocol (Gemini through its
OpenAI-compatible endpoint), so one streaming + tool-calling loop serves them
all. A provider is skipped when it has no key; on a rate limit (429), a
network failure or a 5xx, the same request moves to the next provider. If a
provider fails after it already streamed some text, the HUD is told to reset
the partial answer before the next provider starts.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

import openai

from ..secrets import get_secret
from ..tools import Tool, ToolResult
from .prompts import system_prompt

log = logging.getLogger(__name__)

Emit = Callable[[dict[str, Any]], Awaitable[None]]

BASE_URLS = {
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
    "groq": "https://api.groq.com/openai/v1",
    "ollama": "http://127.0.0.1:11434/v1",  # 127.0.0.1 avoids a slow IPv6 attempt on Windows
}
# Fail fast when a provider is unreachable; allow long streams once connected.
TIMEOUT = openai.Timeout(60.0, connect=3.0)
SETUP_HINT = (
    "Add a free key with `uv run python -m jarvis.secrets set GEMINI_API_KEY` "
    "(or GROQ_API_KEY), or install Ollama and run `ollama pull llama3.2:3b`."
)
KEY_NAMES = {"gemini": "GEMINI_API_KEY", "groq": "GROQ_API_KEY"}

CACHEABLE_TOOLS = {"web_search", "read_page"}

# Errors that mean "try the next provider".
FALLBACK_ERRORS = (
    openai.RateLimitError,
    openai.APIConnectionError,
    openai.APITimeoutError,
    openai.InternalServerError,
    openai.AuthenticationError,
    openai.PermissionDeniedError,
    openai.NotFoundError,  # model id retired / wrong
)


@dataclass
class Provider:
    name: str
    model: str
    client: Any  # openai.AsyncOpenAI-compatible


class AllProvidersFailed(RuntimeError):
    pass


class AnswerCache:
    """Short-lived cache so a repeated question doesn't spend free-tier quota."""

    def __init__(self, ttl_seconds: float = 15 * 60, max_items: int = 200) -> None:
        self.ttl = ttl_seconds
        self.max_items = max_items
        self._items: dict[str, tuple[float, str, list[dict[str, str]]]] = {}

    @staticmethod
    def key(question: str, history: list[dict[str, str]], mode: str) -> str:
        norm = " ".join(question.lower().split()).rstrip("?!. ")
        tail = json.dumps(history[-2:], sort_keys=True)
        return hashlib.sha256(f"{mode}|{tail}|{norm}".encode()).hexdigest()

    def get(self, key: str) -> tuple[str, list[dict[str, str]]] | None:
        hit = self._items.get(key)
        if not hit:
            return None
        ts, text, sources = hit
        if time.monotonic() - ts > self.ttl:
            self._items.pop(key, None)
            return None
        return text, sources

    def put(self, key: str, text: str, sources: list[dict[str, str]]) -> None:
        if len(self._items) >= self.max_items:
            oldest = min(self._items, key=lambda k: self._items[k][0])
            self._items.pop(oldest, None)
        self._items[key] = (time.monotonic(), text, sources)


def build_providers(settings: dict[str, Any]) -> list[Provider]:
    brain = settings["brain"]
    out: list[Provider] = []
    for name in brain.get("providers", ["gemini", "groq", "ollama"]):
        if name == "ollama":
            key = "ollama"  # Ollama ignores the key but the client wants one
        else:
            key = get_secret(KEY_NAMES[name])
            if not key:
                continue
        client = openai.AsyncOpenAI(
            base_url=BASE_URLS[name], api_key=key, timeout=TIMEOUT, max_retries=0
        )
        out.append(Provider(name=name, model=brain[f"{name}_model"], client=client))
        # Groq's free limits are per model: a smaller sibling takes over when the
        # main model is rate-limited, before falling through to Ollama.
        backup = brain.get("groq_backup_model")
        if name == "groq" and backup and backup != brain["groq_model"]:
            out.append(Provider(name="groq-backup", model=backup, client=client))
    return out


class Brain:
    def __init__(
        self,
        settings_getter: Callable[[], dict[str, Any]],
        store: Any,
        tools: list[Tool],
        providers_factory: Callable[[dict[str, Any]], list[Provider]] = build_providers,
    ) -> None:
        self.settings_getter = settings_getter
        self.store = store
        self.tools = {t.name: t for t in tools}
        self.providers_factory = providers_factory
        self.cache = AnswerCache()
        # What's viral right now (ops/memes.py); the persona may quote one.
        self.memes: Callable[[], list[dict[str, str]]] | None = None

    def _memories_for(self, question: str) -> list[str]:
        from ..memory import relevant

        items = getattr(self.store, "memories", None)
        return relevant(items(), question) if items else []

    async def ask(self, question: str, emit: Emit, ask_id: str | None = None) -> str:
        ask_id = ask_id or uuid.uuid4().hex[:8]
        settings = self.settings_getter()
        history = self.store.recent_messages(settings["brain"]["history_turns"])
        mode = settings["voice"]["mode"]

        cache_key = AnswerCache.key(question, history, mode)
        cached = self.cache.get(cache_key)
        if cached:
            text, sources = cached
            await emit({"type": "token", "id": ask_id, "text": text})
            if sources:
                await emit({"type": "sources", "id": ask_id, "items": sources})
            await emit({"type": "done", "id": ask_id, "provider": "cache"})
            self._remember(question, text)
            return text

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt(
                settings, memories=self._memories_for(question), memes=self.memes() if self.memes else None)},
            *history,
            {"role": "user", "content": question},
        ]

        providers = self.providers_factory(settings)
        if not providers:
            raise AllProvidersFailed("No brain is configured. " + SETUP_HINT)

        errors: list[str] = []
        for i, provider in enumerate(providers):
            sources: list[dict[str, str]] = []
            streamed = False
            cacheable = True  # personal data (calendar, mail, weather now) goes stale: don't cache it

            async def tracking_emit(event: dict[str, Any]) -> None:
                nonlocal streamed, cacheable
                if event["type"] == "token":
                    streamed = True
                elif event["type"] == "tool" and event["name"] not in CACHEABLE_TOOLS:
                    cacheable = False
                elif event["type"] == "sources":
                    sources.extend(event["items"])
                await emit(event)

            try:
                self.store.count_request(provider.name)
                text = await self._run(provider, list(messages), tracking_emit, ask_id, settings)
            except FALLBACK_ERRORS as exc:
                log.warning("%s failed: %s", provider.name, exc)
                errors.append(f"{provider.name}: {type(exc).__name__}")
                if streamed:
                    await emit({"type": "reset", "id": ask_id})
                if i + 1 < len(providers):
                    await emit(
                        {"type": "notice", "id": ask_id,
                         "text": f"{provider.name} unavailable, trying {providers[i + 1].name}"}
                    )
                continue

            await emit({"type": "done", "id": ask_id, "provider": provider.name})
            if cacheable:
                self.cache.put(cache_key, text, _dedupe(sources))
            self._remember(question, text)
            return text

        if [p.name for p in providers] == ["ollama"]:
            raise AllProvidersFailed("No cloud brain is set up and Ollama isn't running. " + SETUP_HINT)
        raise AllProvidersFailed("Every brain failed (" + "; ".join(errors) + "). Try again shortly.")

    async def complete(self, prompt: str) -> str | None:
        """One plain, non-streamed answer (background jobs). None if every brain failed."""
        settings = self.settings_getter()
        for provider in self.providers_factory(settings):
            try:
                self.store.count_request(provider.name)
                r = await provider.client.chat.completions.create(
                    model=provider.model, messages=[{"role": "user", "content": prompt}])
                return r.choices[0].message.content or ""
            except FALLBACK_ERRORS as exc:
                log.warning("%s failed: %s", provider.name, exc)
        return None

    def _remember(self, question: str, answer: str) -> None:
        self.store.add_message("user", question)
        self.store.add_message("assistant", answer)

    async def _run(
        self,
        provider: Provider,
        messages: list[dict[str, Any]],
        emit: Emit,
        ask_id: str,
        settings: dict[str, Any],
    ) -> str:
        max_rounds = settings["brain"].get("max_tool_rounds", 5)
        tool_schemas = [t.schema() for t in self.tools.values()]
        final_text = ""

        for round_no in range(max_rounds + 1):
            use_tools = bool(tool_schemas) and round_no < max_rounds
            kwargs: dict[str, Any] = {"model": provider.model, "messages": messages, "stream": True}
            if use_tools:
                kwargs["tools"] = tool_schemas

            stream = await provider.client.chat.completions.create(**kwargs)
            content = ""
            calls: dict[int, dict[str, str]] = {}
            async for chunk in stream:
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta
                if delta is None:
                    continue
                if delta.content:
                    content += delta.content
                    await emit({"type": "token", "id": ask_id, "text": delta.content})
                for tc in delta.tool_calls or []:
                    idx = tc.index if tc.index is not None else len(calls)
                    slot = calls.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                    if tc.id:
                        slot["id"] = tc.id
                    if tc.function is not None:
                        if tc.function.name:
                            slot["name"] += tc.function.name
                        if tc.function.arguments:
                            slot["arguments"] += tc.function.arguments

            final_text += content
            if not calls:
                return final_text

            ordered = [calls[k] for k in sorted(calls)]
            for c in ordered:
                c["id"] = c["id"] or f"call_{uuid.uuid4().hex[:8]}"
            messages.append(
                {
                    "role": "assistant",
                    "content": content or None,
                    "tool_calls": [
                        {"id": c["id"], "type": "function",
                         "function": {"name": c["name"], "arguments": c["arguments"] or "{}"}}
                        for c in ordered
                    ],
                }
            )
            results = await asyncio.gather(*(self._call_tool(c, emit, ask_id) for c in ordered))
            for c, result in zip(ordered, results):
                messages.append(
                    {"role": "tool", "tool_call_id": c["id"],
                     "content": json.dumps(result.content, ensure_ascii=False)[:12000]}
                )
        return final_text

    async def _call_tool(self, call: dict[str, str], emit: Emit, ask_id: str) -> ToolResult:
        tool = self.tools.get(call["name"])
        if tool is None:
            return ToolResult(content={"error": f"unknown tool {call['name']}"})
        try:
            args = json.loads(call["arguments"] or "{}")
            if not isinstance(args, dict):
                args = {}
        except json.JSONDecodeError:
            args = {}
        await emit({"type": "tool", "id": ask_id, "name": tool.name, "args": args})
        try:
            result = await tool.fn(**args)
        except TypeError as exc:
            result = ToolResult(content={"error": f"bad arguments: {exc}"})
        except Exception as exc:
            log.exception("tool %s failed", tool.name)
            result = ToolResult(content={"error": str(exc)})
        if result.sources:
            await emit({"type": "sources", "id": ask_id, "items": result.sources})
        if result.card:
            await emit({"type": "card", "id": ask_id, **result.card})
        return result


def _dedupe(sources: list[dict[str, str]]) -> list[dict[str, str]]:
    seen, out = set(), []
    for s in sources:
        if s["url"] not in seen:
            seen.add(s["url"])
            out.append(s)
    return out
