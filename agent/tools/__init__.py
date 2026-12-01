"""Tool registry, schemas for the planner, and safe tool dispatcher."""

from __future__ import annotations

from typing import Any, Callable

from agent.tools.base import fail
from agent.tools.calculator import calculate
from agent.tools.fetch import fetch_page
from agent.tools.search import web_search


ToolFn = Callable[..., dict[str, Any]]

TOOLS: dict[str, dict[str, Any]] = {
    "web_search": {
        "fn": web_search,
        "name": "web_search",
        "description": (
            "Search the live web using DuckDuckGo to discover competitors, news, "
            "market positioning, financial metrics, and authoritative URLs."
        ),
        "args_schema": {
            "query": {"type": "string", "required": True, "description": "Targeted search query"},
            "max_results": {
                "type": "integer",
                "required": False,
                "default": 5,
                "description": "Number of search results (1-15)",
            },
        },
        "returns": "List of {title, url, snippet} items.",
    },
    "fetch_page": {
        "fn": fetch_page,
        "name": "fetch_page",
        "description": (
            "Fetch an HTTP(S) web page and extract clean readable text (boilerplate removed) "
            "for deeper evidence on a competitor, article, or company page."
        ),
        "args_schema": {
            "url": {"type": "string", "required": True, "description": "Full HTTP(S) URL to fetch"},
            "max_chars": {
                "type": "integer",
                "required": False,
                "default": 4000,
                "description": "Maximum characters of cleaned text to return",
            },
        },
        "returns": "Object {url, title, text, char_count}.",
    },
    "calculate": {
        "fn": calculate,
        "name": "calculate",
        "description": (
            "Safely evaluate pure arithmetic expressions (+, -, *, /, //, %, **) "
            "using ONLY numbers extracted by a preceding extract_figures step. "
            "NEVER pre-fill literal numbers before data is fetched."
        ),
        "args_schema": {
            "expression": {
                "type": "string",
                "required": True,
                "description": "Symbolic formula using variable names from extract_figures, e.g. '(latest_rev - prior_rev) / prior_rev'",
            },
        },
        "returns": "Object {expression, result}.",
    },
}

PLANNER_ALLOWED_TOOLS: frozenset[str] = frozenset([*TOOLS.keys(), "extract_figures", "llm_synthesize"])


def get_tool_descriptions() -> str:
    """Format registered tools and schemas into a clear prompt block for the planner."""
    lines: list[str] = []
    for name, meta in TOOLS.items():
        args_parts = []
        for arg_name, spec in meta["args_schema"].items():
            req = "required" if spec.get("required") else f"optional, default={spec.get('default')}"
            args_parts.append(f"{arg_name} ({spec['type']}, {req}): {spec['description']}")
        lines.append(
            f"- {name}: {meta['description']}\n"
            f"  Args: {'; '.join(args_parts)}\n"
            f"  Returns: {meta['returns']}"
        )
    lines.append(
        "- extract_figures: LLM extraction step that pulls specific numeric figures and verbatim "
        "quoted snippets from a preceding fetch_page (or web_search) step's text. Must precede any calculate step.\n"
        "  Args: source_step (integer, required): ID of earlier fetch_page/web_search step; "
        "targets (list[string], required): Metric names to extract verbatim from the fetched text."
    )
    lines.append(
        "- llm_synthesize: Synthesize all gathered evidence into the final structured "
        "competitive-landscape brief. Must be used ONLY as the final step.\n"
        "  Args: focus (string, optional): Specific emphasis for the final synthesis."
    )
    return "\n".join(lines)


def call_tool(name: str, args: dict[str, Any] | None = None, **extra_kwargs: Any) -> dict[str, Any]:
    """Safely invoke a registered tool by name and return a uniform result dict."""
    if name not in TOOLS:
        return fail(f"Unknown tool: '{name}'", retryable=False)

    tool_meta = TOOLS[name]
    fn: ToolFn = tool_meta["fn"]
    allowed_keys = set(tool_meta["args_schema"].keys())
    call_kwargs: dict[str, Any] = {}
    if isinstance(args, dict):
        for k, v in args.items():
            if k in allowed_keys:
                call_kwargs[k] = v
    call_kwargs.update(extra_kwargs)

    # Check required parameters before invocation
    for arg_name, spec in tool_meta["args_schema"].items():
        if spec.get("required") and arg_name not in call_kwargs:
            return fail(f"Missing required argument '{arg_name}' for tool '{name}'", retryable=False)

    try:
        return fn(**call_kwargs)
    except Exception as exc:
        return fail(f"Tool '{name}' failed unexpectedly: {type(exc).__name__}: {exc}", retryable=False)
