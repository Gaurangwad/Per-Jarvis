"""Tools the brain can call. Each one is a plain async Python function.

A tool returns a ToolResult: `content` goes back to the model, while `sources`
and `card` go to the HUD (source chips under the answer, compact cards).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable


@dataclass
class ToolResult:
    content: Any
    sources: list[dict[str, str]] = field(default_factory=list)
    card: dict[str, Any] | None = None


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    fn: Callable[..., Awaitable[ToolResult]]

    def schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


def default_tools(settings_getter: Callable[[], dict[str, Any]]) -> list[Tool]:
    from .weather import make_weather_tool
    from .web import read_page_tool, web_search_tool

    return [web_search_tool(), read_page_tool(), make_weather_tool(settings_getter)]
