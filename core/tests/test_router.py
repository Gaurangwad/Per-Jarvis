from __future__ import annotations

import pytest

from conftest import _Stream, chunk, make_provider, rate_limit, tool_call_delta
from jarvis.brain import AllProvidersFailed, Brain
from jarvis.tools import Tool, ToolResult


class Recorder:
    def __init__(self):
        self.events = []

    async def __call__(self, event):
        self.events.append(event)

    def types(self):
        return [e["type"] for e in self.events]

    def text(self):
        return "".join(e["text"] for e in self.events if e["type"] == "token")


def brain_with(tmp_env, providers, tools=()):
    settings, store = tmp_env
    return Brain(settings.get, store, list(tools), providers_factory=lambda s: providers)


async def test_streams_tokens_and_remembers(tmp_env):
    p = make_provider("gemini", [_Stream([chunk("Hello "), chunk("there.")])])
    brain = brain_with(tmp_env, [p])
    rec = Recorder()
    out = await brain.ask("hi", rec)
    assert out == "Hello there."
    assert rec.text() == "Hello there."
    assert rec.events[-1] == {"type": "done", "id": rec.events[-1]["id"], "provider": "gemini"}
    _, store = tmp_env
    assert store.recent_messages(5)[-1] == {"role": "assistant", "content": "Hello there."}
    assert store.usage_today() == {"gemini": 1}


async def test_falls_back_on_rate_limit(tmp_env):
    gemini = make_provider("gemini", [rate_limit()])
    groq = make_provider("groq", [_Stream([chunk("From groq")])])
    brain = brain_with(tmp_env, [gemini, groq])
    rec = Recorder()
    assert await brain.ask("q", rec) == "From groq"
    assert "notice" in rec.types()
    assert rec.events[-1]["provider"] == "groq"


async def test_mid_stream_failure_resets_partial_text(tmp_env):
    gemini = make_provider("gemini", [_Stream([chunk("partial"), chunk("x")], fail_after=1, exc=rate_limit())])
    ollama = make_provider("ollama", [_Stream([chunk("full answer")])])
    brain = brain_with(tmp_env, [gemini, ollama])
    rec = Recorder()
    assert await brain.ask("q", rec) == "full answer"
    types = rec.types()
    assert types.index("reset") < types.index("done")


async def test_all_fail_raises(tmp_env):
    brain = brain_with(tmp_env, [make_provider("gemini", [rate_limit()]), make_provider("groq", [rate_limit()])])
    with pytest.raises(AllProvidersFailed):
        await brain.ask("q", Recorder())


async def test_no_providers_raises_helpful_error(tmp_env):
    brain = brain_with(tmp_env, [])
    with pytest.raises(AllProvidersFailed, match="GEMINI_API_KEY"):
        await brain.ask("q", Recorder())


async def test_tool_call_loop_emits_sources_and_card(tmp_env):
    async def fake_search(query: str) -> ToolResult:
        return ToolResult(
            content={"results": [query]},
            sources=[{"title": "Ex", "url": "https://example.com"}],
            card={"kind": "demo", "data": {"q": query}},
        )

    tool = Tool("web_search", "search", {"type": "object", "properties": {}}, fake_search)
    p = make_provider(
        "gemini",
        [
            # Round 1: model asks for a tool, arguments split across chunks.
            _Stream([
                chunk(tool_calls=[tool_call_delta(0, "c1", "web_search", '{"que')]),
                chunk(tool_calls=[tool_call_delta(0, None, None, 'ry": "tea"}')]),
            ]),
            # Round 2: model answers from the tool result.
            _Stream([chunk("Tea is good.")]),
        ],
    )
    brain = brain_with(tmp_env, [p], [tool])
    rec = Recorder()
    assert await brain.ask("tea?", rec) == "Tea is good."
    assert [e for e in rec.events if e["type"] == "tool"][0]["args"] == {"query": "tea"}
    assert any(e["type"] == "sources" for e in rec.events)
    assert any(e["type"] == "card" and e["kind"] == "demo" for e in rec.events)
    second_call_msgs = p.client.calls[1]["messages"]
    assert second_call_msgs[-1]["role"] == "tool"
    assert second_call_msgs[-2]["tool_calls"][0]["function"]["name"] == "web_search"


async def test_cache_serves_repeat_question(tmp_env):
    p = make_provider("gemini", [_Stream([chunk("42")])])
    brain = brain_with(tmp_env, [p])
    await brain.ask("meaning of life?", Recorder())
    # History changed after the first answer, so clear it to simulate a fresh context.
    tmp_env[1].clear_history()
    rec = Recorder()
    assert await brain.ask("Meaning of life", rec) == "42"
    assert rec.events[-1]["provider"] == "cache"
    assert len(p.client.calls) == 1
