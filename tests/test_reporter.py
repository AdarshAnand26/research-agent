"""Offline unit tests for Reporter and end-to-end CLI smoke test with mocked LLM & network."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from datetime import date

from agent.executor import ExecutionResult
from agent.llm import GeminiClient
from agent.models import Plan, Step, StepRecord
from agent.reporter import assess_data_freshness, build_report_payload, render_markdown_report, write_reports
from main import main


def test_reporter_output_has_required_keys_and_markdown(tmp_path):
    plan = Plan(
        goal="Produce a competitive-landscape brief for Zomato",
        assumptions=["Focus on India food delivery and quick commerce."],
        steps=[
            Step(id=1, description="Search Zomato competitors", tool="web_search", args={"query": "Zomato competitors"}, success_criteria="URLs"),
            Step(id=2, description="Synthesize brief", tool="llm_synthesize", args={}, depends_on=[1], success_criteria="Report"),
        ],
    )
    exec_result = ExecutionResult(
        plan=plan,
        records=[
            StepRecord(
                step_id=1,
                description="Search Zomato competitors",
                tool="web_search",
                args={"query": "Zomato competitors"},
                resolved_args={"query": "Zomato competitors"},
                result_summary="2 search results",
                attempts=2,
                status="succeeded",
                duration_s=0.5,
                recoveries=["Succeeded on retry 1 after transient failure."],
                sources=["https://example.com/zomato-swiggy"],
            ),
            StepRecord(
                step_id=2,
                description="Synthesize brief",
                tool="llm_synthesize",
                args={},
                resolved_args={},
                result_summary="Synthesized brief",
                attempts=1,
                status="succeeded",
                duration_s=0.3,
                sources=["https://example.com/zomato-swiggy"],
            ),
        ],
        step_outputs={
            1: {
                "ok": True,
                "data": [
                    {"title": "Zomato vs Swiggy", "url": "https://example.com/zomato-swiggy", "snippet": "Duopoly in India"}
                ],
                "error": None,
                "retryable": False,
            }
        },
        collected_urls=[
            {
                "url": "https://example.com/zomato-swiggy",
                "title": "Zomato vs Swiggy",
                "snippet": "Duopoly in India",
                "step_id": "1",
            }
        ],
        total_tool_calls=2,
    )

    synth_json = {
        "key_findings": {
            "overview": "Zomato and Swiggy lead food delivery in India.",
            "competitors": [
                {
                    "name": "Swiggy",
                    "positioning": "Direct duopoly rival in food delivery and Instamart quick commerce",
                    "strengths": ["Strong logistics"],
                    "weaknesses": ["Margin pressure"],
                    "citations": ["https://example.com/zomato-swiggy"],
                }
            ],
            "market_signals": [{"signal": "Duopoly competition", "citations": ["https://example.com/zomato-swiggy"]}],
            "strategic_takeaways": [{"takeaway": "Quick commerce drives growth", "citations": ["https://example.com/zomato-swiggy"]}],
        },
        "limitations": ["Single source fetched in unit test."],
        "confidence_note": {"level": "medium", "rationale": "Grounded in test fixture."},
    }

    mock_sdk = MagicMock()
    mock_sdk.models.generate_content.return_value = SimpleNamespace(text=json.dumps(synth_json))
    llm = GeminiClient(api_key="dummy", min_interval_s=0.0, max_retries=0, client=mock_sdk)

    report = build_report_payload(plan=plan, exec_result=exec_result, run_id="run_test_123", llm=llm)
    required_keys = {
        "run_id",
        "generated_at",
        "goal",
        "data_freshness",
        "assumptions",
        "plan",
        "execution_summary",
        "key_findings",
        "sources",
        "failures_and_recoveries",
        "limitations",
        "confidence_note",
    }
    assert required_keys.issubset(report.keys())
    assert len(report["failures_and_recoveries"]) == 1

    json_path, md_path = write_reports(tmp_path, report)
    assert json_path.exists()
    assert md_path.exists()

    md_text = render_markdown_report(report)
    assert "## Data Freshness" in md_text
    assert "## Assumptions" in md_text
    assert "## Key Findings" in md_text
    assert "## Failures & Recoveries" in md_text
    assert "https://example.com/zomato-swiggy" in md_text


def test_data_freshness_warns_when_stale_and_passes_when_recent():
    plan = Plan(goal="Zomato brief", steps=[])
    stale_exec = ExecutionResult(
        plan=plan,
        collected_urls=[
            {
                "url": "https://example.com/2024/03/old-report",
                "title": "Zomato 2024 Report",
                "snippet": "Published March 15, 2024.",
                "step_id": "1",
            }
        ],
    )
    stale = assess_data_freshness(stale_exec, reference_date=date(2026, 12, 1))
    assert stale["newest_source_date"] == "2024-03-15"
    assert stale["is_stale"] is True
    assert stale["warning"] is not None

    fresh_exec = ExecutionResult(
        plan=plan,
        collected_urls=[
            {
                "url": "https://example.com/2026/11/new-report",
                "title": "Eternal Q2 FY27 Results",
                "snippet": "Updated November 20, 2026.",
                "step_id": "1",
            }
        ],
    )
    fresh = assess_data_freshness(fresh_exec, reference_date=date(2026, 12, 1))
    assert fresh["newest_source_date"] == "2026-11-20"
    assert fresh["is_stale"] is False
    assert fresh["warning"] is None

    # Even if an unfetched search snippet mentions 2026, warn if the best fetched document is >12 months old
    old_doc_exec = ExecutionResult(
        plan=plan,
        collected_urls=[
            {
                "url": "https://example.com/blog-2026",
                "title": "Overview 2026",
                "snippet": "Updated 2026",
                "step_id": "1",
            }
        ],
        step_outputs={
            2: {
                "ok": True,
                "data": {
                    "url": "https://www.bseindia.com/q1-fy25.pdf",
                    "title": "Q1 FY25 Financial Results",
                    "text": "Quarterly results for Q1 FY25 ended June 2024.",
                },
            }
        },
    )
    old_doc_fresh = assess_data_freshness(old_doc_exec, reference_date=date(2026, 12, 1))
    assert old_doc_fresh["newest_document_date"] == "Q1 FY25"
    assert old_doc_fresh["is_stale"] is True
    assert "Best available fetched document" in old_doc_fresh["warning"]
    assert "> 12 months" in old_doc_fresh["warning"]


def test_reporter_formats_figures_with_units_period_and_flags_unspecified():
    plan = Plan(
        goal="Brief for Zomato",
        steps=[
            Step(id=1, description="Extract figures", tool="extract_figures", args={"source_step": 1, "targets": ["rev", "orders"]}, success_criteria="ok"),
            Step(id=2, description="Synthesize", tool="llm_synthesize", args={}, depends_on=[1], success_criteria="ok"),
        ],
    )
    exec_result = ExecutionResult(
        plan=plan,
        records=[
            StepRecord(
                step_id=1,
                description="Extract figures",
                tool="extract_figures",
                args={},
                resolved_args={},
                result_summary="Extracted 2 figures",
                attempts=1,
                status="succeeded",
                duration_s=0.2,
                sources=["https://example.com/filing"],
            )
        ],
        step_outputs={
            1: {
                "ok": True,
                "data": {
                    "figures": [
                        {
                            "name": "revenue",
                            "value": 20243,
                            "unit": "INR crore",
                            "period": "FY26",
                            "unit_unspecified": False,
                            "quote": "FY26 revenue of INR 20,243 crore",
                        },
                        {
                            "name": "orders",
                            "value": 95,
                            "unit": None,
                            "period": None,
                            "unit_unspecified": True,
                            "quote": "orders reached 95",
                        },
                    ],
                    "source_urls": ["https://example.com/filing"],
                },
                "error": None,
                "retryable": False,
            }
        },
        collected_urls=[{"url": "https://example.com/filing", "title": "Filing 2026", "snippet": "2026", "step_id": "1"}],
    )

    synth_json = {
        "key_findings": {
            "overview": "Revenue was 20243 INR crore (FY26).",
            "competitors": [],
            "market_signals": [],
            "strategic_takeaways": [],
        },
        "limitations": [],
        "confidence_note": {"level": "medium", "rationale": "Grounded"},
    }
    mock_sdk = MagicMock()
    mock_sdk.models.generate_content.return_value = SimpleNamespace(text=json.dumps(synth_json))
    llm = GeminiClient(api_key="dummy", min_interval_s=0.0, max_retries=0, client=mock_sdk)

    report = build_report_payload(plan=plan, exec_result=exec_result, run_id="run_units_test", llm=llm)
    assert len(report["extracted_figures"]) == 2
    assert report["extracted_figures"][0]["formatted"] == "20243 INR crore (FY26)"
    assert report["extracted_figures"][1]["unit"] is None
    assert report["extracted_figures"][1]["period"] is None
    assert report["extracted_figures"][1]["unit_unspecified"] is True
    assert any("unit unspecified" in lim.lower() for lim in report["limitations"])

    md = render_markdown_report(report)
    assert "### Extracted Figures" in md
    assert "20243 INR crore (FY26)" in md
    assert "95 unit unspecified (period unspecified)" in md


def test_cli_end_to_end_mocked_with_simulated_failure(tmp_path):
    plan_json = {
        "goal": "Produce a competitive-landscape brief for Zomato",
        "assumptions": ["India food delivery & quick commerce"],
        "steps": [
            {
                "id": 1,
                "description": "Search Zomato competitors",
                "reasoning": "Find rivals",
                "tool": "web_search",
                "args": {"query": "Zomato competitors India", "max_results": 3},
                "depends_on": [],
                "success_criteria": "URLs returned",
            },
            {
                "id": 2,
                "description": "Search Zomato financial growth",
                "reasoning": "Find metrics",
                "tool": "web_search",
                "args": {"query": "Zomato revenue growth 2025", "max_results": 3},
                "depends_on": [],
                "success_criteria": "Metrics snippets returned",
            },
            {
                "id": 3,
                "description": "Fetch competitor article",
                "reasoning": "Get details",
                "tool": "fetch_page",
                "args": {"url": "{{step_1.urls[0]}}", "max_chars": 2000},
                "depends_on": [1],
                "success_criteria": "Article text extracted",
            },
            {
                "id": 4,
                "description": "Synthesize brief",
                "reasoning": "Build final report",
                "tool": "llm_synthesize",
                "args": {"focus": "competitors"},
                "depends_on": [1, 2, 3],
                "success_criteria": "Grounded report",
            },
        ],
    }
    synth_json = {
        "key_findings": {
            "overview": "Zomato competes with Swiggy.",
            "competitors": [
                {
                    "name": "Swiggy",
                    "positioning": "Food delivery rival",
                    "strengths": ["Brand"],
                    "weaknesses": ["Costs"],
                    "citations": ["https://example.com/zomato"],
                }
            ],
            "market_signals": [{"signal": "Quick commerce growth", "citations": ["https://example.com/zomato"]}],
            "strategic_takeaways": [{"takeaway": "Focus on Blinkit", "citations": ["https://example.com/zomato"]}],
        },
        "limitations": [],
        "confidence_note": {"level": "medium", "rationale": "Mocked test run."},
    }

    mock_sdk = MagicMock()
    mock_sdk.models.generate_content.side_effect = [
        SimpleNamespace(text=json.dumps(plan_json)),
        SimpleNamespace(text=json.dumps(synth_json)),
    ]

    mock_resp = MagicMock(
        status_code=200,
        url="https://example.com/zomato",
        headers={"Content-Type": "text/html"},
        text="<html><body><p>" + ("Zomato competes with Swiggy and Zepto in India food delivery and quick commerce. " * 4) + "</p></body></html>",
    )

    out_dir = tmp_path / "cli_run"
    with (
        patch("main.GeminiClient", return_value=GeminiClient(api_key="dummy", min_interval_s=0.0, max_retries=0, client=mock_sdk)),
        patch("agent.tools.search.DDGS") as mock_ddgs,
        patch("agent.tools.fetch.requests.get", return_value=mock_resp),
        patch("agent.executor.time.sleep", return_value=None),
    ):
        mock_ddgs.return_value.text.return_value = [
            {"title": "Zomato Market", "href": "https://example.com/zomato", "body": "Zomato vs Swiggy"}
        ]
        exit_code = main(
            [
                "Produce a competitive-landscape brief for Zomato",
                "--simulate-failure",
                "web_search",
                "--out",
                str(out_dir),
                "--no-cache",
            ]
        )

    assert exit_code == 0
    assert (out_dir / "report.json").exists()
    assert (out_dir / "report.md").exists()
    assert (out_dir / "trace.jsonl").exists()
    assert (out_dir / "transcript.txt").exists()

    report = json.loads((out_dir / "report.json").read_text(encoding="utf-8"))
    assert report["metrics"]["steps_succeeded"] == 4
    assert len(report["failures_and_recoveries"]) == 1
