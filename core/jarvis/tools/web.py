"""web_search (DuckDuckGo via ddgs, no key) and read_page (trafilatura).

Fallback for search is the Wikipedia API, per the plan.
"""

from __future__ import annotations

import asyncio
import logging

import httpx

from . import Tool, ToolResult

log = logging.getLogger(__name__)
USER_AGENT = "JarvisJrProMax/0.1 (personal assistant)"


DDGS_BACKENDS = ("auto", "bing", "duckduckgo", "google")


def _ddgs_search(query: str, max_results: int) -> list[dict[str, str]]:
    """ddgs's 'auto' backend picks engines at random and sometimes comes back
    empty, so walk a short list before giving up."""
    from ddgs import DDGS

    last_exc: Exception | None = None
    for backend in DDGS_BACKENDS:
        try:
            rows = DDGS().text(query, max_results=max_results, backend=backend) or []
        except Exception as exc:
            last_exc = exc
            continue
        out = [
            {"title": r.get("title", ""), "url": r["href"], "snippet": r.get("body", "")}
            for r in rows
            if str(r.get("href", "")).startswith(("http://", "https://"))
        ]
        if out:
            return out
    if last_exc:
        log.info("ddgs found nothing (%s)", last_exc)
    return []


async def _wikipedia_search(query: str, max_results: int) -> list[dict[str, str]]:
    params = {
        "action": "query",
        "list": "search",
        "srsearch": query,
        "srlimit": max_results,
        "format": "json",
    }
    async with httpx.AsyncClient(timeout=10, headers={"User-Agent": USER_AGENT}) as client:
        r = await client.get("https://en.wikipedia.org/w/api.php", params=params)
        r.raise_for_status()
        hits = r.json().get("query", {}).get("search", [])
    out = []
    for h in hits:
        title = h["title"]
        snippet = h.get("snippet", "").replace('<span class="searchmatch">', "").replace("</span>", "")
        out.append(
            {
                "title": title,
                "url": "https://en.wikipedia.org/wiki/" + title.replace(" ", "_"),
                "snippet": snippet,
            }
        )
    return out


async def web_search(query: str, max_results: int = 5) -> ToolResult:
    max_results = max(1, min(int(max_results), 8))
    try:
        results = await asyncio.to_thread(_ddgs_search, query, max_results)
    except Exception as exc:  # rate limit, network, parser change
        log.warning("ddgs failed (%s); falling back to Wikipedia", exc)
        results = []
    if not results:
        try:
            results = await _wikipedia_search(query, max_results)
        except Exception as exc:
            return ToolResult(content={"error": f"search failed: {exc}"})
    sources = [{"title": r["title"], "url": r["url"]} for r in results]
    return ToolResult(content={"query": query, "results": results}, sources=sources)


def _extract(html: str, url: str) -> str | None:
    import trafilatura

    return trafilatura.extract(html, url=url, include_comments=False, include_tables=True)


async def read_page(url: str, max_chars: int = 6000) -> ToolResult:
    try:
        async with httpx.AsyncClient(
            timeout=15, follow_redirects=True, headers={"User-Agent": USER_AGENT}
        ) as client:
            r = await client.get(url)
            r.raise_for_status()
        text = await asyncio.to_thread(_extract, r.text, url)
    except Exception as exc:
        return ToolResult(content={"error": f"could not read {url}: {exc}"})
    text = (text or "").strip()
    if not text:
        return ToolResult(content={"error": "no readable text on that page"})
    return ToolResult(
        content={"url": url, "text": text[:max_chars], "truncated": len(text) > max_chars},
        sources=[{"title": url, "url": url}],
    )


def web_search_tool() -> Tool:
    return Tool(
        name="web_search",
        description=(
            "Search the live web (DuckDuckGo). Use for anything current, factual or "
            "that you are not sure about. Returns titles, URLs and snippets."
        ),
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query"},
                "max_results": {"type": "integer", "description": "1-8, default 5"},
            },
            "required": ["query"],
        },
        fn=web_search,
    )


def read_page_tool() -> Tool:
    return Tool(
        name="read_page",
        description="Fetch a web page and return its main readable text. Use after web_search when snippets are not enough.",
        parameters={
            "type": "object",
            "properties": {"url": {"type": "string", "description": "Full http(s) URL"}},
            "required": ["url"],
        },
        fn=read_page,
    )
