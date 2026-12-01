"""Offline unit tests for evaluate.py scoring and hallucination checks."""

from __future__ import annotations

from evaluate import score_report


def _base_report() -> dict:
    return {
        "goal": "Produce a competitive-landscape brief for Zomato",
        "assumptions": ["India market"],
        "plan": {
            "goal": "Produce a competitive-landscape brief for Zomato",
            "assumptions": ["India market"],
            "steps": [
                {"id": 1, "description": "s1", "tool": "web_search", "args": {"query": "q1"}, "depends_on": [], "success_criteria": "ok"},
                {"id": 2, "description": "s2", "tool": "web_search", "args": {"query": "q2"}, "depends_on": [], "success_criteria": "ok"},
                {"id": 3, "description": "s3", "tool": "fetch_page", "args": {"url": "{{step_1.urls[0]}}"}, "depends_on": [1], "success_criteria": "ok"},
                {"id": 4, "description": "s4", "tool": "llm_synthesize", "args": {}, "depends_on": [1, 2, 3], "success_criteria": "ok"},
            ],
        },
        "execution_summary": [{"step_id": 1, "tool": "web_search", "status": "succeeded", "attempts": 1, "duration_s": 0.1, "what_happened": "ok"}],
        "key_findings": {
            "overview": "Zomato competes with Swiggy.",
            "competitors": [
                {
                    "name": "Swiggy",
                    "positioning": "Rival",
                    "strengths": ["Scale"],
                    "weaknesses": ["Burn"],
                    "citations": ["https://example.com/1"],
                }
            ],
            "market_signals": [{"signal": "Growth", "citations": ["https://example.com/2"]}],
            "strategic_takeaways": [{"takeaway": "Expand", "citations": ["https://example.com/3"]}],
        },
        "sources": [
            {"url": "https://example.com/1"},
            {"url": "https://example.com/2"},
            {"url": "https://example.com/3"},
            {"url": "https://example.com/4"},
        ],
        "failures_and_recoveries": [],
        "limitations": [],
        "confidence_note": {"level": "high", "rationale": "4 sources"},
        "metrics": {"steps_total": 4, "steps_succeeded": 4},
    }


def test_score_report_perfect_score():
    scored = score_report(_base_report())
    assert scored["score"] == "5/5"
    assert scored["no_hallucinated_urls"] is True
    assert scored["sources_gt_3"] is True


def test_score_report_flags_hallucinated_url():
    report = _base_report()
    report["key_findings"]["competitors"][0]["citations"].append("https://invented-url.example/fake")
    scored = score_report(report)
    assert scored["no_hallucinated_urls"] is False
    assert "https://invented-url.example/fake" in scored["hallucinated_urls"]
    assert scored["score"] == "4/5"
