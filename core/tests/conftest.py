from __future__ import annotations

from types import SimpleNamespace as NS
from typing import Any

import httpx
import openai
import pytest

from jarvis.brain import Provider
from jarvis.config import Settings
from jarvis.store import Store


def chunk(content: str | None = None, tool_calls: list[Any] | None = None) -> Any:
    return NS(choices=[NS(delta=NS(content=content, tool_calls=tool_calls))])


def tool_call_delta(index: int, id: str | None, name: str | None, args: str | None) -> Any:
    return NS(index=index, id=id, function=NS(name=name, arguments=args))


class _Stream:
    def __init__(self, chunks: list[Any], fail_after: int | None = None, exc: Exception | None = None):
        self.chunks, self.fail_after, self.exc = chunks, fail_after, exc

    def __aiter__(self):
        return self._gen()

    async def _gen(self):
        for i, c in enumerate(self.chunks):
            if self.fail_after is not None and i == self.fail_after:
                raise self.exc  # type: ignore[misc]
            yield c


class FakeClient:
    """Mimics openai.AsyncOpenAI: each create() pops the next scripted response."""

    def __init__(self, script: list[Any]):
        self.script = list(script)
        self.calls: list[dict[str, Any]] = []
        self.chat = NS(completions=NS(create=self._create))

    async def _create(self, **kwargs):
        self.calls.append(kwargs)
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step


def rate_limit() -> openai.RateLimitError:
    req = httpx.Request("POST", "http://test")
    return openai.RateLimitError("429", response=httpx.Response(429, request=req), body=None)


def make_provider(name: str, script: list[Any]) -> Provider:
    return Provider(name=name, model=f"{name}-model", client=FakeClient(script))


@pytest.fixture(autouse=True)
def no_real_pushes(monkeypatch):
    """Tests must never reach a real phone: hide any saved Telegram / ntfy secrets."""
    import jarvis.ops.notify as notify

    monkeypatch.setattr(notify, "get_secret", lambda name: None)


@pytest.fixture(autouse=True)
def no_real_google(monkeypatch):
    """Tests must never reach the real Google account signed in on this laptop."""
    import jarvis.ops.prep as prep

    monkeypatch.setattr(prep.GoogleAuth, "signed_in", staticmethod(lambda: False))


@pytest.fixture(autouse=True)
def no_real_sky(monkeypatch):
    """No weather calls from tests."""
    import jarvis.ops.sky as sky

    async def offline(*a, **k):
        raise RuntimeError("offline in tests")
    monkeypatch.setattr(sky, "fetch_sky", offline)


@pytest.fixture
def tmp_env(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path))
    settings = Settings(tmp_path / "settings.json")
    store = Store(tmp_path / "jarvis.db")
    return settings, store


__all__ = ["chunk", "tool_call_delta", "_Stream", "FakeClient", "rate_limit", "make_provider"]
