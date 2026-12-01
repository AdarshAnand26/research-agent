"""Offline unit tests for planner validation and re-prompting."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from agent.llm import GeminiClient
from agent.planner import PlanValidationError, create_plan, validate_plan


def _valid_plan_dict() -> dict:
    return {
        "goal": "Produce a competitive-landscape brief for Zomato",
        "assumptions": ["Focus on India food delivery and quick commerce segments."],
        "steps": [
            {
                "id": 1,
                "description": "Search for Zomato primary competitors in India",
                "reasoning": "Identify key rivals before deep-diving.",
                "tool": "web_search",
                "args": {"query": "Zomato main competitors India food delivery quick commerce", "max_results": 5},
                "depends_on": [],
                "success_criteria": "At least 3 relevant URLs returned.",
            },
            {
                "id": 2,
                "description": "Search for Zomato and Swiggy market share and revenue",
                "reasoning": "Gather quantitative positioning metrics.",
                "tool": "web_search",
                "args": {"query": "Zomato vs Swiggy market share revenue 2025 2026", "max_results": 5},
                "depends_on": [],
                "success_criteria": "Relevant financial or market share snippets returned.",
            },
            {
                "id": 3,
                "description": "Fetch top competitor analysis article",
                "reasoning": "Extract detailed strengths and weaknesses.",
                "tool": "fetch_page",
                "args": {"url": "{{step_1.urls[0]}}", "max_chars": 4000},
                "depends_on": [1],
                "success_criteria": "Cleaned article text > 200 chars mentioning competitors.",
            },
            {
                "id": 4,
                "description": "Synthesize competitive-landscape brief",
                "reasoning": "Combine collected evidence into final brief.",
                "tool": "llm_synthesize",
                "args": {"focus": "competitors, positioning, strengths, weaknesses"},
                "depends_on": [1, 2, 3],
                "success_criteria": "Grounded brief citing collected URLs.",
            },
        ],
    }


def test_validate_plan_accepts_valid_plan():
    plan = validate_plan(_valid_plan_dict())
    assert len(plan.steps) == 4
    assert plan.steps[-1].tool == "llm_synthesize"


def test_validate_plan_rejects_bad_tool_name():
    bad = _valid_plan_dict()
    bad["steps"][0]["tool"] = "magic_wand"
    with pytest.raises(PlanValidationError, match="invalid tool"):
        validate_plan(bad)


def test_validate_plan_rejects_bad_dependency():
    bad = _valid_plan_dict()
    bad["steps"][0]["depends_on"] = [2]  # forward dependency
    with pytest.raises(PlanValidationError, match="does not precede"):
        validate_plan(bad)

    bad_self = _valid_plan_dict()
    bad_self["steps"][1]["depends_on"] = [2]
    with pytest.raises(PlanValidationError, match="cannot depend on itself"):
        validate_plan(bad_self)


def test_validate_plan_rejects_too_few_steps_and_missing_synthesis():
    too_short = _valid_plan_dict()
    too_short["steps"] = too_short["steps"][:3]
    with pytest.raises(PlanValidationError, match="between 4 and 8"):
        validate_plan(too_short)

    no_synth = _valid_plan_dict()
    no_synth["steps"][-1]["tool"] = "web_search"
    no_synth["steps"][-1]["args"] = {"query": "extra"}
    with pytest.raises(PlanValidationError, match="llm_synthesize"):
        validate_plan(no_synth)


def test_create_plan_retries_once_on_invalid_json_or_validation_error():
    mock_sdk = MagicMock()
    mock_sdk.models.generate_content.side_effect = [
        SimpleNamespace(text="not valid json {{{"),
        SimpleNamespace(text=json.dumps(_valid_plan_dict())),
    ]
    llm = GeminiClient(api_key="dummy", min_interval_s=0.0, max_retries=0, client=mock_sdk)
    plan = create_plan("Produce a competitive-landscape brief for Zomato", llm=llm)
    assert len(plan.steps) == 4
    assert mock_sdk.models.generate_content.call_count == 2


def test_create_plan_raises_if_retry_also_invalid():
    bad = _valid_plan_dict()
    bad["steps"][0]["tool"] = "unknown_tool"

    mock_sdk = MagicMock()
    mock_sdk.models.generate_content.side_effect = [
        SimpleNamespace(text=json.dumps(bad)),
        SimpleNamespace(text=json.dumps(bad)),
    ]
    llm = GeminiClient(api_key="dummy", min_interval_s=0.0, max_retries=0, client=mock_sdk)
    with pytest.raises(PlanValidationError):
        create_plan("Zomato brief", llm=llm)
    assert mock_sdk.models.generate_content.call_count == 2


def test_planner_injects_today_date_and_freshness_rebrand_rules():
    mock_sdk = MagicMock()
    mock_sdk.models.generate_content.return_value = SimpleNamespace(text=json.dumps(_valid_plan_dict()))
    llm = GeminiClient(api_key="dummy", min_interval_s=0.0, max_retries=0, client=mock_sdk)

    create_plan("Produce a competitive-landscape brief for Zomato", llm=llm)
    call_kwargs = mock_sdk.models.generate_content.call_args.kwargs
    prompt_text = call_kwargs["contents"]
    system_text = call_kwargs["config"].system_instruction

    from datetime import datetime, timezone
    today = datetime.now(timezone.utc).date().isoformat()
    assert today in prompt_text
    assert today in system_text
    assert "never hard-code" in system_text.lower()
    assert "rebranded" in system_text.lower() or "renamed" in system_text.lower()


def test_planner_rejects_hardcoded_calculate_and_accepts_extract_figures_flow():
    hardcoded_calc = _valid_plan_dict()
    hardcoded_calc["steps"].insert(
        3,
        {
            "id": 4,
            "description": "Compute growth",
            "reasoning": "Math",
            "tool": "calculate",
            "args": {"expression": "(12000 - 8500) / 8500"},
            "depends_on": [3],
            "success_criteria": "Numeric output",
        },
    )
    hardcoded_calc["steps"][4]["id"] = 5
    hardcoded_calc["steps"][4]["depends_on"] = [1, 2, 3, 4]

    with pytest.raises(PlanValidationError, match="extract_figures"):
        validate_plan(hardcoded_calc)

    # Valid two-stage extract_figures -> calculate flow (fetch depends on financial search step 2)
    two_stage = _valid_plan_dict()
    two_stage["steps"][2]["depends_on"] = [2]
    two_stage["steps"][2]["args"]["url"] = "{{step_2.urls[0]}}"
    two_stage["steps"].insert(
        3,
        {
            "id": 4,
            "description": "Extract latest and prior revenue",
            "reasoning": "Ground figures in fetched text",
            "tool": "extract_figures",
            "args": {"source_step": 3, "targets": ["latest_rev", "prior_rev"]},
            "depends_on": [3],
            "success_criteria": "Verbatim figures extracted",
        },
    )
    two_stage["steps"].insert(
        4,
        {
            "id": 5,
            "description": "Compute revenue growth ratio",
            "reasoning": "Quantify growth",
            "tool": "calculate",
            "args": {"expression": "(latest_rev - prior_rev) / prior_rev"},
            "depends_on": [4],
            "success_criteria": "Growth ratio computed",
        },
    )
    two_stage["steps"][5]["id"] = 6
    two_stage["steps"][5]["depends_on"] = [1, 2, 3, 4, 5]

    plan = validate_plan(two_stage)
    assert [s.tool for s in plan.steps] == [
        "web_search",
        "web_search",
        "fetch_page",
        "extract_figures",
        "calculate",
        "llm_synthesize",
    ]

    # Even with extract_figures dependency, reject pre-filled numeric literals
    two_stage["steps"][4]["args"]["expression"] = "(12000 - prior_rev) / prior_rev"
    with pytest.raises(PlanValidationError, match="numeric literals"):
        validate_plan(two_stage)


def test_planner_rejects_financial_fetch_without_financial_search_and_reprompts():
    bad_plan = _valid_plan_dict()
    # Step 3 claims to fetch financial results, but depends only on Step 1 (general competitor search)
    bad_plan["steps"][2]["description"] = "Fetch Zomato latest financial results and revenue"
    bad_plan["steps"][2]["success_criteria"] = "Quarterly revenue figures extracted"

    with pytest.raises(PlanValidationError, match="quarterly results investor relations"):
        validate_plan(bad_plan)

    fixed_plan = _valid_plan_dict()
    fixed_plan["steps"][1]["args"]["query"] = "Zomato Eternal quarterly results investor relations"
    fixed_plan["steps"][2]["description"] = "Fetch Zomato latest financial results and revenue"
    fixed_plan["steps"][2]["success_criteria"] = "Quarterly revenue figures extracted"
    fixed_plan["steps"][2]["depends_on"] = [2]
    fixed_plan["steps"][2]["args"]["url"] = "{{step_2.urls[0]}}"

    mock_sdk = MagicMock()
    mock_sdk.models.generate_content.side_effect = [
        SimpleNamespace(text=json.dumps(bad_plan)),
        SimpleNamespace(text=json.dumps(fixed_plan)),
    ]
    llm = GeminiClient(api_key="dummy", min_interval_s=0.0, max_retries=0, client=mock_sdk)
    plan = create_plan("Produce a competitive-landscape brief for Zomato", llm=llm)
    assert mock_sdk.models.generate_content.call_count == 2
    assert plan.steps[2].depends_on == [2]
    # Second prompt should explain the financial search validation failure
    retry_prompt = mock_sdk.models.generate_content.call_args_list[1].kwargs["contents"]
    assert "financial results/filings" in retry_prompt
