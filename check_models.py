"""Startup health-check script for Gemini models in the configured fallback chain."""

from __future__ import annotations

import argparse
import os
import sys
import time
from typing import Any

from dotenv import load_dotenv
from google import genai
from google.genai import types

from agent.llm import detect_daily_quota_exhaustion, resolve_model_chain


def _classify_probe_status(exc: Exception) -> tuple[str, str]:
    """Map an exception from a single probe call to (status_code_label, short_error)."""
    code = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    msg = str(exc).replace("\n", " ").strip()
    lower = msg.lower()

    if code == 404 or "404" in lower or "not_found" in lower or "no longer available" in lower:
        return "404", "model unavailable"
    if code == 429 or "429" in lower or "resource_exhausted" in lower or "rate limit" in lower:
        is_daily, delay_s = detect_daily_quota_exhaustion(exc)
        if is_daily:
            mins = max(1, round(delay_s / 60))
            return "429", f"daily quota exhausted (resets in ~{mins}m)"
        return "429", "rate limit (per-minute)"
    if code == 503 or "503" in lower or "unavailable" in lower or "high demand" in lower:
        return "503", "503 unavailable (high demand)"
    if code == 403 or "403" in lower or "permission" in lower:
        return "403", "permission denied"
    return "OTHER", msg[:90]


def check_models(
    primary_model: str | None = None,
    fallback_models: str | list[str] | None = None,
    sdk_client: Any | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Probe each model in the chain once (no retries) and return (rows, exit_code)."""
    load_dotenv()
    chain = resolve_model_chain(primary_model=primary_model, fallback_models=fallback_models)

    client = sdk_client
    if client is None:
        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        if not api_key:
            print(
                "ERROR: GEMINI_API_KEY is not set. Add it to .env or your environment.",
                file=sys.stderr,
            )
            return [{"model": m, "status": "OTHER", "latency_s": 0.0, "error": "GEMINI_API_KEY missing"} for m in chain], 1
        http_opts = types.HttpOptions(
            timeout=15000,
            retry_options=types.HttpRetryOptions(attempts=1),
        )
        client = genai.Client(api_key=api_key, http_options=http_opts)

    config = types.GenerateContentConfig(max_output_tokens=10, temperature=0.0)
    rows: list[dict[str, Any]] = []

    for model_name in chain:
        t0 = time.perf_counter()
        try:
            resp = client.models.generate_content(
                model=model_name,
                contents="Reply with the word OK",
                config=config,
            )
            latency = time.perf_counter() - t0
            text = (getattr(resp, "text", None) or "").strip()
            if text:
                rows.append({"model": model_name, "status": "OK", "latency_s": latency, "error": ""})
            else:
                rows.append({"model": model_name, "status": "OTHER", "latency_s": latency, "error": "Empty response"})
        except Exception as exc:
            latency = time.perf_counter() - t0
            status, short_err = _classify_probe_status(exc)
            rows.append({"model": model_name, "status": status, "latency_s": latency, "error": short_err})

    any_ok = any(r["status"] == "OK" for r in rows)
    return rows, (0 if any_ok else 1)


def print_model_table(rows: list[dict[str, Any]]) -> None:
    """Print the model probe results as a clean ASCII table."""
    header = f"{'model':<24} | {'status':<6} | {'latency':<8} | error"
    print(header)
    print("-" * max(72, len(header)))
    for row in rows:
        lat_str = f"{row['latency_s']:.2f}s"
        err_str = row["error"] or "-"
        print(f"{row['model']:<24} | {row['status']:<6} | {lat_str:<8} | {err_str}")


def run_model_check(
    primary_model: str | None = None,
    fallback_models: str | list[str] | None = None,
    sdk_client: Any | None = None,
) -> int:
    """Run startup model check, print table, and return exit code (0 if >=1 OK, else 1)."""
    rows, code = check_models(
        primary_model=primary_model,
        fallback_models=fallback_models,
        sdk_client=sdk_client,
    )
    print_model_table(rows)
    return code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check availability of configured Gemini models.")
    parser.add_argument("--model", default=None, help="Override GEMINI_MODEL primary model for this check.")
    args = parser.parse_args(argv)
    return run_model_check(primary_model=args.model)


if __name__ == "__main__":
    raise SystemExit(main())
