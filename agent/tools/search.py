"""Web search tool using DuckDuckGo (ddgs) without API keys."""

from __future__ import annotations

from typing import Any

from ddgs import DDGS

from agent.cache import get_cache
from agent.config import DEFAULT_SEARCH_MAX_RESULTS, MAX_SEARCH_RESULTS
from agent.tools.base import fail, ok, trigger_simulated_failure_if_armed


def _clamp_max_results(max_results):
    try:
        return max(1, min(int(max_results), MAX_SEARCH_RESULTS))
    except (TypeError, ValueError):
        return DEFAULT_SEARCH_MAX_RESULTS


def _normalize_search_items(raw_results):
    normalized = []
    for item in raw_results:
        if not isinstance(item, dict):
            continue
        url = str(item.get("href") or item.get("url") or "").strip()
        if not url:
            continue
        normalized.append(
            {
                "title": str(item.get("title") or "").strip(),
                "url": url,
                "snippet": str(item.get("body") or item.get("snippet") or "").strip(),
            }
        )
    return normalized


def web_search(
    query: str,
    max_results: int = DEFAULT_SEARCH_MAX_RESULTS,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Search the web via DuckDuckGo and return normalized {title, url, snippet} items."""
    try:
        trigger_simulated_failure_if_armed("web_search")

        if not isinstance(query, str) or not query.strip():
            return fail("Search query must be a non-empty string.", retryable=False)

        clean_query = query.strip()
        limit = _clamp_max_results(max_results)
        cache = get_cache()
        cache_key = {"query": clean_query, "max_results": limit}
        if use_cache:
            cached = cache.get("web_search", cache_key)
            if isinstance(cached, list) and cached:
                return ok(cached)

        raw_results = DDGS().text(clean_query, max_results=limit)
        if not raw_results:
            return fail(f"No search results found for query: {clean_query}", retryable=True)

        normalized = _normalize_search_items(raw_results)
        if not normalized:
            return fail(f"Search returned no usable URLs for query: {clean_query}", retryable=True)

        if use_cache:
            cache.set("web_search", cache_key, normalized)
        return ok(normalized)
    except TimeoutError as exc:
        return fail(str(exc), retryable=True)
    except Exception as exc:
        return fail(f"web_search error: {type(exc).__name__}: {exc}", retryable=True)
