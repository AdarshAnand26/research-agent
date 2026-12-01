"""Web search tool using DuckDuckGo (ddgs) without API keys."""

from __future__ import annotations

from typing import Any

from ddgs import DDGS

from agent.cache import get_cache
from agent.tools.base import fail, ok, trigger_simulated_failure_if_armed


def web_search(query: str, max_results: int = 5, use_cache: bool = True) -> dict[str, Any]:
    """Search the web via DuckDuckGo and return normalized result dicts.

    Args:
        query: Search query string.
        max_results: Maximum number of results to return (clamped to 1..15).
        use_cache: Whether to read/write the on-disk cache.

    Returns:
        Uniform tool result dict with list of {title, url, snippet}.
    """
    try:
        trigger_simulated_failure_if_armed("web_search")

        if not isinstance(query, str) or not query.strip():
            return fail("Search query must be a non-empty string.", retryable=False)

        clean_query = query.strip()
        try:
            limit = max(1, min(int(max_results), 15))
        except (TypeError, ValueError):
            limit = 5

        cache = get_cache()
        cache_key = {"query": clean_query, "max_results": limit}
        if use_cache:
            cached = cache.get("web_search", cache_key)
            if isinstance(cached, list) and cached:
                return ok(cached)

        raw_results = DDGS().text(clean_query, max_results=limit)
        if not raw_results:
            return fail(f"No search results found for query: {clean_query}", retryable=True)

        normalized: list[dict[str, str]] = []
        for item in raw_results:
            if not isinstance(item, dict):
                continue
            url = str(item.get("href") or item.get("url") or "").strip()
            title = str(item.get("title") or "").strip()
            snippet = str(item.get("body") or item.get("snippet") or "").strip()
            if url:
                normalized.append({"title": title, "url": url, "snippet": snippet})

        if not normalized:
            return fail(f"Search returned no usable URLs for query: {clean_query}", retryable=True)

        if use_cache:
            cache.set("web_search", cache_key, normalized)

        return ok(normalized)
    except TimeoutError as exc:
        return fail(str(exc), retryable=True)
    except Exception as exc:
        return fail(f"web_search error: {type(exc).__name__}: {exc}", retryable=True)
