"""Shared tool result helpers and one-shot simulated failure hook."""

from __future__ import annotations

import os
from typing import Any


# Documented global state for demonstrating failure recovery via --simulate-failure or SIMULATE_FAILURE.
_simulated_failure_tool: str | None = None


def ok(data: Any) -> dict[str, Any]:
    """Build a standardized success ToolResult dictionary."""
    return {
        "ok": True,
        "data": data,
        "error": None,
        "retryable": False,
    }


def fail(error: str, retryable: bool = False, data: Any = None) -> dict[str, Any]:
    """Build a standardized failure ToolResult dictionary."""
    return {
        "ok": False,
        "data": data,
        "error": error,
        "retryable": retryable,
    }


def set_simulated_failure(tool_name: str | None) -> None:
    """Configure a tool name to raise a simulated timeout exactly once."""
    global _simulated_failure_tool
    _simulated_failure_tool = tool_name.strip() if tool_name else None


def reset_simulated_failure() -> None:
    """Clear any pending simulated failure."""
    global _simulated_failure_tool
    _simulated_failure_tool = None


def get_pending_simulated_failure() -> str | None:
    """Return the pending simulated failure tool name (CLI flag or env var)."""
    if _simulated_failure_tool is not None:
        return _simulated_failure_tool
    env_val = os.getenv("SIMULATE_FAILURE", "").strip()
    return env_val or None


def trigger_simulated_failure_if_armed(tool_name: str) -> None:
    """Raise TimeoutError once if this tool is targeted by the failure hook.

    Clears the hook (and env var if set) on trigger so the subsequent retry succeeds.
    """
    global _simulated_failure_tool
    target = get_pending_simulated_failure()
    if target and target == tool_name:
        _simulated_failure_tool = None
        if os.getenv("SIMULATE_FAILURE", "").strip() == tool_name:
            os.environ.pop("SIMULATE_FAILURE", None)
        raise TimeoutError(f"Simulated timeout for tool '{tool_name}'")
