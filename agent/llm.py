"""Google Gemini LLM wrapper with daily quota tracking, LLM cache, fallback chain, and JSON repair."""

from __future__ import annotations

import json
import logging
import os
import random
import re
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from google import genai
from google.genai import types

from agent.cache import get_cache, load_exhausted_models, mark_model_daily_exhausted
from agent.config import (
    DEFAULT_DAILY_QUOTA_FALLBACK_S,
    DEFAULT_FALLBACK_MODELS,
    DEFAULT_LLM_BASE_BACKOFF_S,
    DEFAULT_LLM_MAX_RETRIES,
    DEFAULT_MAX_LLM_CALLS,
    DEFAULT_MIN_LLM_INTERVAL_S,
    DEFAULT_MODEL,
    LLM_HTTP_TIMEOUT_MS,
    MAX_BACKOFF_WAIT_S,
    MIN_QUOTA_COOLDOWN_S,
)

logger = logging.getLogger("research_agent.llm")


class LLMError(RuntimeError):
    """Raised when an LLM call fails with a non-retryable error, budget cap, or bad config."""


class LLMBudgetExceededError(LLMError):
    """Raised when the per-run non-cached LLM call budget (--max-llm-calls) is exhausted."""


class LLMUnavailableError(LLMError):
    """Raised when every model in the fallback chain is exhausted or unavailable."""

    def __init__(
        self,
        failures: list[tuple[str, str]],
        raw_failures: list[tuple[str, str]] | None = None,
    ) -> None:
        self.failures = failures
        self.raw_failures = raw_failures if raw_failures is not None else list(failures)
        details = "; ".join(f"{model} ({reason})" for model, reason in failures)
        super().__init__(f"All Gemini models failed ({len(failures)} tried): {details}")


class JSONRepairError(LLMError):
    """Raised when LLM output cannot be parsed or repaired into valid JSON."""


def resolve_model_chain(
    primary_model: str | None = None,
    fallback_models: str | list[str] | tuple[str, ...] | None = None,
) -> list[str]:
    """Load .env and build a deduplicated ordered chain [primary, *fallbacks]."""
    load_dotenv()

    primary = (primary_model or "").strip() or os.getenv("GEMINI_MODEL", "").strip() or DEFAULT_MODEL

    if fallback_models is None:
        raw_fb = os.getenv("GEMINI_FALLBACK_MODELS", "").strip()
        fb_list = [m.strip() for m in raw_fb.split(",") if m.strip()] if raw_fb else list(DEFAULT_FALLBACK_MODELS)
    elif isinstance(fallback_models, str):
        fb_list = [m.strip() for m in fallback_models.split(",") if m.strip()]
    else:
        fb_list = [str(m).strip() for m in fallback_models if str(m).strip()]

    chain: list[str] = []
    for model_name in [primary, *fb_list]:
        if model_name not in chain:
            chain.append(model_name)
    return chain


def _extract_status_code(exc):
    code = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if isinstance(code, int):
        return code
    match = re.search(r"\b(400|401|403|404|429|500|502|503|504)\b", str(exc))
    return int(match.group(1)) if match else None


def _parse_retry_delay_seconds(exc):
    parts = []
    for attr in ("details", "response_json"):
        value = getattr(exc, attr, None)
        if value is not None:
            try:
                parts.append(json.dumps(value, default=str))
            except TypeError:
                parts.append(str(value))
    parts.append(str(exc))
    blob = " ".join(parts)

    delay_match = re.search(r"retryDelay['\"]?\s*:\s*['\"]?(\d+(?:\.\d+)?)s", blob, re.IGNORECASE)
    if delay_match:
        return float(delay_match.group(1))

    human_match = re.search(r"retry\s+in\s+(?:(\d+)h)?(?:(\d+)m)?(\d+(?:\.\d+)?)s", blob, re.IGNORECASE)
    if human_match:
        hrs = int(human_match.group(1) or 0)
        mins = int(human_match.group(2) or 0)
        secs = float(human_match.group(3) or 0)
        return hrs * 3600 + mins * 60 + secs

    return 0.0


def detect_daily_quota_exhaustion(exc: Exception) -> tuple[bool, float]:
    """Detect whether an exception represents a daily quota limit rather than per-minute throttling."""
    status_code = _extract_status_code(exc)
    msg = str(exc)
    lower = msg.lower()

    if status_code != 429 and "429" not in lower and "resource_exhausted" not in lower:
        return False, 0.0

    retry_delay_s = _parse_retry_delay_seconds(exc)
    has_per_day = bool(
        re.search(r"quotaId['\"]?\s*:\s*['\"][^'\"]*PerDay", msg, re.IGNORECASE)
        or "perday" in lower
        or "requests per day" in lower
    )

    if has_per_day or retry_delay_s > MIN_QUOTA_COOLDOWN_S:
        effective_delay = retry_delay_s if retry_delay_s > MIN_QUOTA_COOLDOWN_S else DEFAULT_DAILY_QUOTA_FALLBACK_S
        return True, effective_delay
    return False, 0.0


def _summarize_short_error(exc, kind, label):
    msg = str(exc).lower()
    if kind == "unavailable":
        return "403 permission denied" if ("403" in label or "permission" in msg) else "404 model unavailable"
    if "504" in label or "deadline" in msg:
        return "504 deadline exceeded"
    if "503" in label or "high demand" in msg:
        return "503 unavailable (high demand)"
    if "429" in label or "quota" in msg or "rate limit" in msg:
        return "429 rate limit persisted"
    if "timeout" in msg or "timed out" in msg:
        return "request timed out"
    if "500" in label or "502" in label:
        return f"{label} server error"
    return str(exc).replace("\n", " ").strip()[:80]


def _classify_error(exc):
    status_code = _extract_status_code(exc)
    msg = str(exc).lower()

    unavailable_markers = (
        "no longer available",
        "not_found",
        "model not found",
        "is not found",
        "permission_denied",
        "permission denied",
    )
    if status_code in (403, 404) or any(marker in msg for marker in unavailable_markers):
        return "unavailable", str(status_code or "404/403")

    is_daily, _ = detect_daily_quota_exhaustion(exc)
    if is_daily:
        return "daily_quota", "429"

    transient_markers = (
        "resource_exhausted",
        "rate limit",
        "quota",
        "unavailable",
        "high demand",
        "internal",
        "timeout",
        "timed out",
        "connection",
        "temporarily",
    )
    if status_code in (429, 500, 502, 503, 504) or any(marker in msg for marker in transient_markers):
        return "transient", str(status_code or "transient")

    if status_code is not None and 400 <= status_code < 500:
        return "fatal", str(status_code)
    if any(marker in msg for marker in ("api_key_invalid", "invalid api key", "unauthenticated", "invalid argument")):
        return "fatal", "400/401"

    return "fatal", type(exc).__name__


def repair_and_parse_json(raw_text: str) -> Any:
    """Parse JSON with fallbacks for markdown fences, surrounding prose, and trailing commas."""
    if not isinstance(raw_text, str) or not raw_text.strip():
        raise JSONRepairError("Empty response received when JSON was expected.")

    text = raw_text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text, re.IGNORECASE)
    if fence_match:
        candidate = fence_match.group(1).strip()
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            text = candidate

    starts = [idx for idx in (text.find("{"), text.find("[")) if idx != -1]
    if starts:
        start = min(starts)
        close_ch = "}" if text[start] == "{" else "]"
        end = text.rfind(close_ch)
        if end > start:
            text = text[start : end + 1]

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    repaired = re.sub(r",\s*([}\]])", r"\1", text)
    repaired = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", repaired)
    try:
        return json.loads(repaired)
    except json.JSONDecodeError as exc:
        preview = raw_text[:300].replace("\n", "\\n")
        raise JSONRepairError(f"Failed to parse or repair JSON from LLM ({exc}): {preview}") from exc


def _resolve_min_interval(min_interval_s):
    if min_interval_s is not None:
        return max(0.0, float(min_interval_s))
    env_interval = os.getenv("GEMINI_MIN_INTERVAL", str(DEFAULT_MIN_LLM_INTERVAL_S)).strip()
    try:
        return max(0.0, float(env_interval))
    except ValueError:
        return DEFAULT_MIN_LLM_INTERVAL_S


class GeminiClient:
    """Resilient wrapper around google-genai with daily quota memory, LLM caching, and call budget."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        fallback_models: str | list[str] | tuple[str, ...] | None = None,
        min_interval_s: float | None = None,
        max_retries: int = DEFAULT_LLM_MAX_RETRIES,
        base_backoff_s: float = DEFAULT_LLM_BASE_BACKOFF_S,
        max_backoff_s: float = MAX_BACKOFF_WAIT_S,
        max_llm_calls: int | None = DEFAULT_MAX_LLM_CALLS,
        use_cache: bool = True,
        quota_file: str | Path | None = None,
        client: Any | None = None,
        on_event: Callable[[str], None] | None = None,
    ) -> None:
        load_dotenv()
        self.api_key = api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "").strip()
        self.model_chain: list[str] = resolve_model_chain(primary_model=model, fallback_models=fallback_models)
        self.model: str = self.model_chain[0]
        self.min_interval_s = _resolve_min_interval(min_interval_s)
        self.max_retries = max(0, int(max_retries))
        self.base_backoff_s = max(0.0, float(base_backoff_s))
        self.max_backoff_s = max(0.1, float(max_backoff_s))
        self.max_llm_calls = None if max_llm_calls is None else max(1, int(max_llm_calls))
        self.use_cache = bool(use_cache)
        self.quota_file = Path(quota_file) if quota_file is not None else None
        self._client = client
        self.on_event = on_event
        self._last_call_ts: float = 0.0
        self.call_count: int = 0
        self.real_call_count: int = 0
        self.cache_hits: int = 0

        self._unavailable_models: set[str] = set()
        self._transient_degraded_models: list[str] = []
        self.last_model_used: str | None = None
        self.models_used: list[str] = []
        self.fallback_events: list[dict[str, str]] = []

    def remaining_budget(self) -> int | None:
        """Return remaining non-cached LLM calls allowed, or None if unlimited."""
        if self.max_llm_calls is None:
            return None
        return max(0, self.max_llm_calls - self.real_call_count)

    def _get_sdk_client(self):
        if self._client is None:
            if not self.api_key:
                raise LLMError(
                    "GEMINI_API_KEY is not set. Add it to .env or your environment "
                    "(get a free key at https://aistudio.google.com/apikey)."
                )
            # Disable SDK-level retries so our fallback chain controls backoff and switching.
            http_opts = types.HttpOptions(
                timeout=LLM_HTTP_TIMEOUT_MS,
                retry_options=types.HttpRetryOptions(attempts=1),
            )
            self._client = genai.Client(api_key=self.api_key, http_options=http_opts)
        return self._client

    def _pace_requests(self):
        if self.min_interval_s <= 0 or self._last_call_ts <= 0:
            return
        remaining = self.min_interval_s - (time.monotonic() - self._last_call_ts)
        if remaining > 0:
            time.sleep(remaining)

    def _ordered_models_for_call(self):
        persisted_exhausted = load_exhausted_models(self.quota_file)
        pre_skipped = []
        available = []

        for model_name in self.model_chain:
            if model_name in self._unavailable_models:
                entry = persisted_exhausted.get(model_name)
                reason = entry.get("reason", "marked unavailable earlier in run") if entry else "marked unavailable earlier in run"
                pre_skipped.append((model_name, reason))
                continue
            if model_name in persisted_exhausted:
                entry = persisted_exhausted[model_name]
                rem_mins = max(1, round((float(entry.get("expires_at", 0)) - time.time()) / 60))
                pre_skipped.append((model_name, f"daily quota exhausted, resets in ~{rem_mins}m"))
                continue
            available.append(model_name)

        healthy = [m for m in available if m not in self._transient_degraded_models]
        degraded = [m for m in available if m in self._transient_degraded_models]
        return healthy + degraded, pre_skipped

    def _log_switch(self, message):
        if self.on_event is not None:
            self.on_event(message)
            logger.debug(message)
        else:
            logger.warning(message)

    def _cache_key(self, prompt, system, json_mode):
        return {"prompt": prompt, "system": system, "json_mode": bool(json_mode)}

    def _read_cached_response(self, cache_payload):
        cache = get_cache()
        if not (self.use_cache and cache.enabled):
            return None
        cached = cache.get("llm", cache_payload)
        if isinstance(cached, dict) and isinstance(cached.get("text"), str) and cached["text"]:
            self.cache_hits += 1
            self._log_switch("[LLM] cache hit")
            if not self.last_model_used and cached.get("model"):
                self.last_model_used = str(cached["model"])
            return cached["text"]
        if isinstance(cached, str) and cached:
            self.cache_hits += 1
            self._log_switch("[LLM] cache hit")
            return cached
        return None

    def _store_cached_response(self, cache_payload, out_text, candidate_model, json_mode):
        cache = get_cache()
        if not (self.use_cache and cache.enabled):
            return
        if json_mode:
            try:
                repair_and_parse_json(out_text)
            except JSONRepairError:
                return
        cache.set("llm", cache_payload, {"text": out_text, "model": candidate_model})

    def _record_fallback(self, from_model, to_model, reason):
        if not to_model:
            return
        self.fallback_events.append(
            {
                "ts": datetime.now(timezone.utc).isoformat(),
                "from_model": from_model,
                "to_model": to_model,
                "reason": reason,
            }
        )

    def _check_budget(self):
        if self.max_llm_calls is not None and self.real_call_count >= self.max_llm_calls:
            raise LLMBudgetExceededError(
                f"LLM call budget exceeded ({self.real_call_count}/{self.max_llm_calls} real calls)."
            )

    def _handle_call_exception(self, exc, candidate_model, next_model, attempt, failures, raw_failures):
        kind, label = _classify_error(exc)

        if kind == "fatal":
            raise LLMError(f"Non-retryable Gemini error on '{candidate_model}' ({label}): {exc}") from exc

        if kind == "daily_quota":
            _, delay_s = detect_daily_quota_exhaustion(exc)
            mins = max(1, round(delay_s / 60))
            short_reason = f"daily quota exhausted, resets in ~{mins}m"
            self._unavailable_models.add(candidate_model)
            mark_model_daily_exhausted(
                candidate_model,
                retry_delay_s=delay_s,
                reason=short_reason,
                quota_file=self.quota_file,
            )
            failures.append((candidate_model, short_reason))
            raw_failures.append((candidate_model, str(exc)))
            self._log_switch(f"[LLM] {candidate_model} daily quota exhausted (resets in ~{mins}m), skipping")
            self._record_fallback(candidate_model, next_model, short_reason)
            return "next_model"

        if kind == "unavailable":
            short_reason = _summarize_short_error(exc, kind, label)
            self._unavailable_models.add(candidate_model)
            failures.append((candidate_model, short_reason))
            raw_failures.append((candidate_model, str(exc)))
            if next_model:
                self._log_switch(f"[LLM] switching model: {candidate_model} -> {next_model} (reason: {short_reason})")
                self._record_fallback(candidate_model, next_model, short_reason)
            return "next_model"

        if attempt < self.max_retries:
            raw_delay = self.base_backoff_s * (2**attempt)
            jitter = random.uniform(0.0, min(0.5, raw_delay * 0.25)) if raw_delay > 0 else 0.0
            delay = min(self.max_backoff_s, raw_delay + jitter)
            self._log_switch(
                f"[LLM] {candidate_model} -> {label} (attempt {attempt + 1}/{self.max_retries}), "
                f"backing off {delay:.1f}s"
            )
            if delay > 0:
                time.sleep(delay)
            return "retry"

        if candidate_model not in self._transient_degraded_models:
            self._transient_degraded_models.append(candidate_model)
        short_reason = _summarize_short_error(exc, kind, label)
        failures.append((candidate_model, short_reason))
        raw_failures.append((candidate_model, str(exc)))
        if next_model:
            self._log_switch(f"[LLM] switching model: {candidate_model} -> {next_model} (reason: {short_reason})")
            self._record_fallback(candidate_model, next_model, short_reason)
        return "next_model"

    def generate(
        self,
        prompt: str,
        system: str = "",
        json_mode: bool = False,
        temperature: float = 0.2,
    ) -> str:
        """Call Gemini generate_content across the fallback chain with caching, budget, and retries."""
        cache_payload = self._cache_key(prompt, system, json_mode)
        cached_text = self._read_cached_response(cache_payload)
        if cached_text is not None:
            return cached_text

        self._check_budget()
        client = self._get_sdk_client()
        config_kwargs: dict[str, Any] = {"temperature": temperature}
        if system:
            config_kwargs["system_instruction"] = system
        if json_mode:
            config_kwargs["response_mime_type"] = "application/json"
        config = types.GenerateContentConfig(**config_kwargs)

        candidates, pre_skipped = self._ordered_models_for_call()
        if not candidates:
            raise LLMUnavailableError(pre_skipped, pre_skipped)

        failures: list[tuple[str, str]] = list(pre_skipped)
        raw_failures: list[tuple[str, str]] = list(pre_skipped)

        for idx, candidate_model in enumerate(candidates):
            next_model = candidates[idx + 1] if idx + 1 < len(candidates) else None
            for attempt in range(self.max_retries + 1):
                self._check_budget()
                self._pace_requests()
                try:
                    self._last_call_ts = time.monotonic()
                    self.call_count += 1
                    self.real_call_count += 1
                    response = client.models.generate_content(model=candidate_model, contents=prompt, config=config)
                    text = getattr(response, "text", None)
                    if text is None or not str(text).strip():
                        raise LLMError("Gemini returned empty response text.")

                    out_text = str(text)
                    self._store_cached_response(cache_payload, out_text, candidate_model, json_mode)
                    self.model = candidate_model
                    self.last_model_used = candidate_model
                    if candidate_model not in self.models_used:
                        self.models_used.append(candidate_model)
                    if candidate_model in self._transient_degraded_models:
                        self._transient_degraded_models.remove(candidate_model)
                    return out_text
                except Exception as exc:
                    action = self._handle_call_exception(
                        exc, candidate_model, next_model, attempt, failures, raw_failures
                    )
                    if action == "next_model":
                        break

        raise LLMUnavailableError(failures, raw_failures)

    def generate_text(self, prompt: str, system: str = "", temperature: float = 0.2) -> str:
        """Generate a plain text response."""
        return self.generate(prompt=prompt, system=system, json_mode=False, temperature=temperature)

    def generate_json(self, prompt: str, system: str = "", temperature: float = 0.1) -> Any:
        """Generate and parse JSON output using Gemini JSON mode and repair fallback."""
        raw = self.generate(prompt=prompt, system=system, json_mode=True, temperature=temperature)
        return repair_and_parse_json(raw)


def ask_llm(prompt: str, system: str = "") -> str:
    """Convenience helper matching simple single-prompt usage."""
    return GeminiClient().generate_text(prompt=prompt, system=system)
