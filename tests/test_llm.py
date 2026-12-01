"""Offline unit tests for Gemini LLM wrapper, fallback chain, retries, and JSON repair."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from agent.cache import configure_cache, load_exhausted_models
from agent.llm import (
    DEFAULT_FALLBACK_MODELS,
    DEFAULT_MAX_LLM_CALLS,
    DEFAULT_MODEL,
    GeminiClient,
    LLMBudgetExceededError,
    LLMError,
    LLMUnavailableError,
    detect_daily_quota_exhaustion,
    repair_and_parse_json,
    resolve_model_chain,
)
from check_models import check_models
from main import main


def test_repair_and_parse_json_handles_fences_prose_and_trailing_commas():
    assert repair_and_parse_json('{"a": 1}') == {"a": 1}
    assert repair_and_parse_json("```json\n{\"a\": 1, \"b\": [2, 3,]}\n```") == {"a": 1, "b": [2, 3]}
    assert repair_and_parse_json("Here is the plan:\n{\"goal\": \"x\", \"steps\": [],}\nThanks!") == {
        "goal": "x",
        "steps": [],
    }


def test_repair_and_parse_json_raises_on_garbage():
    with pytest.raises(LLMError):
        repair_and_parse_json("not json at all")


def test_gemini_client_retries_on_429_and_503(monkeypatch):
    monkeypatch.setattr("agent.llm.time.sleep", lambda _s: None)

    mock_sdk = MagicMock()
    mock_sdk.models.generate_content.side_effect = [
        RuntimeError("429 RESOURCE_EXHAUSTED: rate limit"),
        RuntimeError("503 Service Unavailable"),
        SimpleNamespace(text='{"ok": true}'),
    ]

    llm = GeminiClient(
        api_key="dummy",
        model="model-a",
        fallback_models=["model-b"],
        min_interval_s=0.0,
        max_retries=3,
        base_backoff_s=0.1,
        client=mock_sdk,
    )
    result = llm.generate_json("Return JSON")
    assert result == {"ok": True}
    assert mock_sdk.models.generate_content.call_count == 3


def test_primary_404_skipped_immediately_without_retry_and_not_retried_later(monkeypatch):
    monkeypatch.setattr("agent.llm.time.sleep", lambda _s: None)

    called_models: list[str] = []

    def fake_generate(model, contents, config):
        called_models.append(model)
        if model == "model-404":
            raise RuntimeError("404 NOT_FOUND: This model is no longer available")
        return SimpleNamespace(text='{"status": "ok"}')

    mock_sdk = MagicMock()
    mock_sdk.models.generate_content.side_effect = fake_generate

    llm = GeminiClient(
        api_key="dummy",
        model="model-404",
        fallback_models=["model-ok"],
        min_interval_s=0.0,
        max_retries=3,
        client=mock_sdk,
    )

    first = llm.generate_json("Call 1")
    second = llm.generate_json("Call 2")

    assert first == {"status": "ok"}
    assert second == {"status": "ok"}
    assert llm.last_model_used == "model-ok"
    assert called_models == ["model-404", "model-ok", "model-ok"]
    assert len(llm.fallback_events) == 1


def test_primary_503_three_times_backs_off_grows_then_falls_over(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr("agent.llm.time.sleep", lambda s: sleeps.append(s))
    monkeypatch.setattr("agent.llm.random.uniform", lambda _a, _b: 0.0)

    called_models: list[str] = []

    def fake_generate(model, contents, config):
        called_models.append(model)
        if model == "model-busy":
            raise RuntimeError("503 UNAVAILABLE: high demand")
        return SimpleNamespace(text='{"ok": true}')

    mock_sdk = MagicMock()
    mock_sdk.models.generate_content.side_effect = fake_generate

    llm = GeminiClient(
        api_key="dummy",
        model="model-busy",
        fallback_models=["model-healthy"],
        min_interval_s=0.0,
        max_retries=3,
        base_backoff_s=2.0,
        client=mock_sdk,
    )

    res = llm.generate_json("Ping")
    assert res == {"ok": True}
    assert called_models == ["model-busy", "model-busy", "model-busy", "model-busy", "model-healthy"]
    assert sleeps == [2.0, 4.0, 8.0]
    assert sleeps[0] < sleeps[1] < sleeps[2]

    # On a subsequent call in the same run, previously 503'd model-busy moves to the end (not dropped permanently)
    assert llm._ordered_models_for_call()[0] == ["model-healthy", "model-busy"]


def test_all_models_fail_raises_llm_unavailable_error_with_details(monkeypatch):
    monkeypatch.setattr("agent.llm.time.sleep", lambda _s: None)

    def fake_generate(model, contents, config):
        if model == "m1":
            raise RuntimeError("404 NOT_FOUND")
        if model == "m2":
            raise RuntimeError("503 UNAVAILABLE")
        raise RuntimeError("429 RESOURCE_EXHAUSTED")

    mock_sdk = MagicMock()
    mock_sdk.models.generate_content.side_effect = fake_generate

    llm = GeminiClient(
        api_key="dummy",
        model="m1",
        fallback_models=["m2", "m3"],
        min_interval_s=0.0,
        max_retries=1,
        base_backoff_s=0.0,
        client=mock_sdk,
    )

    with pytest.raises(LLMUnavailableError) as exc_info:
        llm.generate_text("Hello")

    msg = str(exc_info.value)
    assert "m1" in msg and "m2" in msg and "m3" in msg
    assert "404" in msg and "503" in msg and "429" in msg


def test_invalid_api_key_401_or_400_fails_fast_without_fallback(monkeypatch):
    monkeypatch.setattr("agent.llm.time.sleep", lambda _s: None)

    mock_sdk = MagicMock()
    mock_sdk.models.generate_content.side_effect = ValueError("401 UNAUTHENTICATED: API_KEY_INVALID")

    llm = GeminiClient(
        api_key="bad-key",
        model="m1",
        fallback_models=["m2", "m3"],
        min_interval_s=0.0,
        max_retries=3,
        client=mock_sdk,
    )
    with pytest.raises(LLMError) as exc_info:
        llm.generate_text("Hello")
    assert not isinstance(exc_info.value, LLMUnavailableError)
    assert mock_sdk.models.generate_content.call_count == 1


def test_gemini_client_requires_api_key_when_no_mock_client(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    llm = GeminiClient(api_key="", min_interval_s=0.0)
    with pytest.raises(LLMError, match="GEMINI_API_KEY"):
        llm.generate_text("Hello")


def test_env_vars_and_cli_model_override_respected(monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL", "gemini-env-primary")
    monkeypatch.setenv("GEMINI_FALLBACK_MODELS", "gemini-fb-1, gemini-fb-2, gemini-env-primary")

    chain = resolve_model_chain()
    assert chain == ["gemini-env-primary", "gemini-fb-1", "gemini-fb-2"]

    override_chain = resolve_model_chain(primary_model="gemini-cli-override")
    assert override_chain == ["gemini-cli-override", "gemini-fb-1", "gemini-fb-2", "gemini-env-primary"]

    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_FALLBACK_MODELS", raising=False)
    with patch("agent.llm.load_dotenv"):
        default_chain = resolve_model_chain()
    assert default_chain[0] == DEFAULT_MODEL

    # Verify --model in main.py passes model override to run_agent
    with patch("main.run_agent") as mock_run:
        mock_run.return_value = {"report": {"metrics": {"steps_succeeded": 1}}}
        rc = main(["Competitive brief for Zomato", "--model", "gemini-cli-flag"])
    assert rc == 0
    assert mock_run.call_args.kwargs["model"] == "gemini-cli-flag"


def test_check_models_probe_and_cli_flag():
    def fake_probe(model, contents, config):
        if model == "m1":
            raise RuntimeError("404 NOT_FOUND")
        if model == "m2":
            return SimpleNamespace(text="OK")
        raise RuntimeError("503 UNAVAILABLE")

    mock_sdk = MagicMock()
    mock_sdk.models.generate_content.side_effect = fake_probe

    rows, code = check_models(primary_model="m1", fallback_models=["m2", "m3"], sdk_client=mock_sdk)
    assert code == 0
    assert [(r["model"], r["status"]) for r in rows] == [("m1", "404"), ("m2", "OK"), ("m3", "503")]

    with patch("main.run_model_check", return_value=0) as mock_check:
        rc = main(["--check-models", "--model", "m1"])
    assert rc == 0
    mock_check.assert_called_once_with(primary_model="m1")


def test_default_model_and_no_duplicate_logs_when_on_event_attached(caplog, monkeypatch):
    assert DEFAULT_MODEL == "gemini-3.1-flash-lite"
    assert DEFAULT_FALLBACK_MODELS == (
        "gemini-3.5-flash-lite",
        "gemini-3.5-flash",
        "gemini-3.6-flash",
        "gemini-3.7-flash",
        "gemini-3.8-flash",
    )

    monkeypatch.setattr("agent.llm.time.sleep", lambda _s: None)
    mock_sdk = MagicMock()
    mock_sdk.models.generate_content.side_effect = [
        RuntimeError("503 UNAVAILABLE"),
        SimpleNamespace(text='{"ok": true}'),
    ]

    emitted: list[str] = []
    with caplog.at_level("WARNING", logger="research_agent.llm"):
        llm = GeminiClient(
            api_key="dummy",
            model="m1",
            fallback_models=["m2"],
            min_interval_s=0.0,
            max_retries=1,
            base_backoff_s=0.0,
            client=mock_sdk,
            on_event=emitted.append,
        )
        res = llm.generate_json("Hi")

    assert res == {"ok": True}
    assert len(emitted) == 1
    assert "[LLM]" in emitted[0]
    assert caplog.records == []


def test_daily_quota_429_skips_immediately_and_persists_until_expiry(tmp_path, monkeypatch):
    monkeypatch.setattr("agent.llm.time.sleep", lambda _s: None)
    quota_file = tmp_path / "model_quota.json"

    daily_err = RuntimeError(
        "429 RESOURCE_EXHAUSTED: {'error': {'code': 429, 'details': ["
        "{'violations': [{'quotaId': 'GenerateRequestsPerDayPerProjectPerModel-FreeTier'}]},"
        "{'@type': 'type.googleapis.com/google.rpc.RetryInfo', 'retryDelay': '3900s'}"
        "]}}"
    )
    is_daily, delay_s = detect_daily_quota_exhaustion(daily_err)
    assert is_daily is True
    assert delay_s == 3900.0

    called_models: list[str] = []

    def fake_generate(model, contents, config):
        called_models.append(model)
        if model == "model-daily":
            raise daily_err
        return SimpleNamespace(text='{"ok": true}')

    mock_sdk = MagicMock()
    mock_sdk.models.generate_content.side_effect = fake_generate

    events: list[str] = []
    llm = GeminiClient(
        api_key="dummy",
        model="model-daily",
        fallback_models=["model-ok"],
        min_interval_s=0.0,
        max_retries=3,
        quota_file=quota_file,
        client=mock_sdk,
        on_event=events.append,
    )
    res = llm.generate_json("Plan")
    assert res == {"ok": True}
    # No retries on daily-quota model
    assert called_models == ["model-daily", "model-ok"]
    assert any("daily quota exhausted (resets in ~65m), skipping" in e for e in events)

    persisted = load_exhausted_models(quota_file)
    assert "model-daily" in persisted

    # A brand new client in a later run skips model-daily automatically without calling SDK on it
    called_models.clear()
    llm2 = GeminiClient(
        api_key="dummy",
        model="model-daily",
        fallback_models=["model-ok"],
        min_interval_s=0.0,
        quota_file=quota_file,
        client=mock_sdk,
    )
    res2 = llm2.generate_json("Plan 2")
    assert res2 == {"ok": True}
    assert called_models == ["model-ok"]


def test_short_per_minute_429_keeps_backoff_behavior(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr("agent.llm.time.sleep", lambda s: sleeps.append(s))
    monkeypatch.setattr("agent.llm.random.uniform", lambda _a, _b: 0.0)

    short_429 = RuntimeError(
        "429 RESOURCE_EXHAUSTED: {'quotaId': 'GenerateRequestsPerMinutePerProject', 'retryDelay': '5s'}"
    )
    is_daily, _ = detect_daily_quota_exhaustion(short_429)
    assert is_daily is False

    mock_sdk = MagicMock()
    mock_sdk.models.generate_content.side_effect = [
        short_429,
        SimpleNamespace(text='{"ok": true}'),
    ]

    llm = GeminiClient(
        api_key="dummy",
        model="m1",
        fallback_models=["m2"],
        min_interval_s=0.0,
        max_retries=2,
        base_backoff_s=2.0,
        client=mock_sdk,
    )
    assert llm.generate_json("Ping") == {"ok": True}
    assert sleeps == [2.0]
    assert mock_sdk.models.generate_content.call_count == 2


def test_llm_response_cache_hit_and_no_cache_and_never_caches_failures(tmp_path):
    configure_cache(enabled=True, cache_dir=tmp_path / "cache")

    mock_sdk = MagicMock()
    mock_sdk.models.generate_content.side_effect = [
        SimpleNamespace(text='{"plan": "cached"}'),
    ]

    events: list[str] = []
    llm1 = GeminiClient(
        api_key="dummy",
        model="model-a",
        fallback_models=[],
        min_interval_s=0.0,
        use_cache=True,
        quota_file=tmp_path / "cache" / "model_quota.json",
        client=mock_sdk,
        on_event=events.append,
    )
    assert llm1.generate_json("Same prompt", system="Same sys") == {"plan": "cached"}
    assert llm1.real_call_count == 1
    assert llm1.cache_hits == 0

    # Different model name, identical (prompt, system, json_mode) -> hits cache, costs 0 real calls
    llm2 = GeminiClient(
        api_key="dummy",
        model="model-b",
        fallback_models=[],
        min_interval_s=0.0,
        use_cache=True,
        quota_file=tmp_path / "cache" / "model_quota.json",
        client=mock_sdk,
        on_event=events.append,
    )
    assert llm2.generate_json("Same prompt", system="Same sys") == {"plan": "cached"}
    assert llm2.real_call_count == 0
    assert llm2.cache_hits == 1
    assert "[LLM] cache hit" in events
    assert mock_sdk.models.generate_content.call_count == 1

    # Failures are never cached
    mock_sdk.models.generate_content.side_effect = RuntimeError("503 UNAVAILABLE")
    llm3 = GeminiClient(
        api_key="dummy",
        model="model-a",
        fallback_models=[],
        min_interval_s=0.0,
        max_retries=0,
        use_cache=True,
        quota_file=tmp_path / "cache" / "model_quota.json",
        client=mock_sdk,
    )
    with pytest.raises(LLMUnavailableError):
        llm3.generate_json("Failing prompt")

    mock_sdk.models.generate_content.side_effect = None
    mock_sdk.models.generate_content.return_value = SimpleNamespace(text='{"recovered": true}')
    llm4 = GeminiClient(
        api_key="dummy",
        model="model-a",
        fallback_models=[],
        min_interval_s=0.0,
        use_cache=True,
        quota_file=tmp_path / "cache" / "model_quota.json",
        client=mock_sdk,
    )
    assert llm4.generate_json("Failing prompt") == {"recovered": True}

    # use_cache=False (--no-cache) bypasses the LLM cache even when disk cache is enabled
    mock_sdk.models.generate_content.return_value = SimpleNamespace(text='{"plan": "fresh"}')
    llm5 = GeminiClient(
        api_key="dummy",
        model="model-a",
        fallback_models=[],
        min_interval_s=0.0,
        use_cache=False,
        quota_file=tmp_path / "cache" / "model_quota.json",
        client=mock_sdk,
    )
    assert llm5.generate_json("Same prompt", system="Same sys") == {"plan": "fresh"}
    assert llm5.real_call_count == 1
    assert llm5.cache_hits == 0


def test_call_budget_counts_real_calls_not_cache_hits_and_cli_flag(tmp_path):
    configure_cache(enabled=True, cache_dir=tmp_path / "cache")
    mock_sdk = MagicMock()
    mock_sdk.models.generate_content.side_effect = [
        SimpleNamespace(text='{"n": 1}'),
        SimpleNamespace(text='{"n": 2}'),
        SimpleNamespace(text='{"n": 3}'),
    ]

    llm = GeminiClient(
        api_key="dummy",
        model="m1",
        fallback_models=[],
        min_interval_s=0.0,
        max_llm_calls=2,
        use_cache=True,
        quota_file=tmp_path / "cache" / "model_quota.json",
        client=mock_sdk,
    )
    assert llm.generate_json("P1") == {"n": 1}
    assert llm.generate_json("P1") == {"n": 1}  # cache hit -> does not consume budget
    assert llm.real_call_count == 1
    assert llm.cache_hits == 1
    assert llm.generate_json("P2") == {"n": 2}
    assert llm.real_call_count == 2

    with pytest.raises(LLMBudgetExceededError):
        llm.generate_json("P3")

    with patch("main.run_agent") as mock_run:
        mock_run.return_value = {"report": {"metrics": {"steps_succeeded": 1}}}
        rc = main(["Competitive brief for Zomato", "--max-llm-calls", "9"])
    assert rc == 0
    assert mock_run.call_args.kwargs["max_llm_calls"] == 9
    assert DEFAULT_MAX_LLM_CALLS == 15


def test_clean_failure_output_hides_raw_json_dump_and_preserves_raw_failures(monkeypatch):
    monkeypatch.setattr("agent.llm.time.sleep", lambda _s: None)
    raw_daily = (
        "429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'details': ["
        "{'quotaId': 'GenerateRequestsPerDayPerProjectPerModel-FreeTier'}, "
        "{'retryDelay': '3900s'}]}}"
    )
    raw_503 = "503 UNAVAILABLE. {'error': {'code': 503, 'message': 'high demand'}}"

    def fake_generate(model, contents, config):
        if model == "m1":
            raise RuntimeError(raw_daily)
        raise RuntimeError(raw_503)

    mock_sdk = MagicMock()
    mock_sdk.models.generate_content.side_effect = fake_generate

    llm = GeminiClient(
        api_key="dummy",
        model="m1",
        fallback_models=["m2"],
        min_interval_s=0.0,
        max_retries=0,
        client=mock_sdk,
    )
    with pytest.raises(LLMUnavailableError) as exc_info:
        llm.generate_text("Hi")

    summary = str(exc_info.value)
    assert "daily quota exhausted, resets in ~65m" in summary
    assert "503 unavailable" in summary
    assert "'@type'" not in summary
    assert "quotaId" not in summary
    assert len(exc_info.value.raw_failures) == 2
    assert "GenerateRequestsPerDay" in exc_info.value.raw_failures[0][1]
