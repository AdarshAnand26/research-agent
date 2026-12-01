"""Offline unit tests for PlanExecutor, self-correction ladder, and global limits."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from agent.cache import configure_cache
from agent.executor import PlanExecutor, rank_search_urls, validate_expression_grounded
from agent.llm import GeminiClient
from agent.models import Plan, Step
from agent.tools.base import reset_simulated_failure, set_simulated_failure


@pytest.fixture(autouse=True)
def _reset(tmp_path):
    reset_simulated_failure()
    configure_cache(enabled=False, cache_dir=tmp_path / "cache")
    yield
    reset_simulated_failure()


def _make_llm(responses: list[str] | None = None) -> GeminiClient:
    mock_sdk = MagicMock()
    if responses:
        mock_sdk.models.generate_content.side_effect = [SimpleNamespace(text=r) for r in responses]
    else:
        mock_sdk.models.generate_content.return_value = SimpleNamespace(
            text=json.dumps({"passed": True, "reason": "ok"})
        )
    return GeminiClient(api_key="dummy", min_interval_s=0.0, max_retries=0, client=mock_sdk)


def test_executor_retry_then_succeed_with_simulated_failure(monkeypatch):
    monkeypatch.setattr("agent.executor.time.sleep", lambda _s: None)
    set_simulated_failure("web_search")

    plan = Plan(
        goal="Competitive brief for Zomato",
        assumptions=["India market"],
        steps=[
            Step(
                id=1,
                description="Search Zomato competitors",
                tool="web_search",
                args={"query": "Zomato competitors", "max_results": 3},
                depends_on=[],
                success_criteria="At least 1 URL returned",
            ),
            Step(
                id=2,
                description="Synthesize brief",
                tool="llm_synthesize",
                args={},
                depends_on=[1],
                success_criteria="Brief produced",
            ),
        ],
    )

    llm = _make_llm()
    executor = PlanExecutor(llm=llm, retry_backoff_base_s=0.01, enable_llm_judge=False)

    with patch("agent.tools.search.DDGS") as mock_ddgs:
        mock_ddgs.return_value.text.return_value = [
            {"title": "Zomato vs Swiggy", "href": "https://example.com/zomato", "body": "Swiggy is main rival"}
        ]
        res = executor.execute(plan)

    assert res.records[0].status == "succeeded"
    assert res.records[0].attempts == 2
    assert any("retry 1" in r.lower() for r in res.records[0].recoveries)
    assert res.records[1].status == "succeeded"


def test_executor_reformulates_query_after_empty_results(monkeypatch):
    monkeypatch.setattr("agent.executor.time.sleep", lambda _s: None)

    plan = Plan(
        goal="Competitive brief for Zomato",
        steps=[
            Step(
                id=1,
                description="Search Zomato competitors",
                tool="web_search",
                args={"query": "very obscure zomato query xyz", "max_results": 3},
                depends_on=[],
                success_criteria="Competitor URLs returned",
            ),
            Step(
                id=2,
                description="Synthesize",
                tool="llm_synthesize",
                args={},
                depends_on=[1],
                success_criteria="Done",
            ),
        ],
    )

    # First LLM call is reformulation after retries return empty
    llm = _make_llm([json.dumps({"args": {"query": "Zomato competitors Swiggy", "max_results": 3}})])
    executor = PlanExecutor(
        llm=llm,
        max_retries_per_step=1,
        retry_backoff_base_s=0.0,
        enable_llm_judge=False,
    )

    def fake_ddgs_text(query, max_results=5):
        if "obscure" in query:
            return []
        return [{"title": "Zomato Rivals", "href": "https://example.com/rivals", "body": "Swiggy"}]

    with patch("agent.tools.search.DDGS") as mock_ddgs:
        mock_ddgs.return_value.text.side_effect = fake_ddgs_text
        res = executor.execute(plan)

    assert res.records[0].status == "succeeded"
    assert res.records[0].resolved_args["query"] == "Zomato competitors Swiggy"
    assert any("reformulation" in r.lower() for r in res.records[0].recoveries)


def test_executor_marks_step_failed_and_continues_without_crashing(monkeypatch):
    monkeypatch.setattr("agent.executor.time.sleep", lambda _s: None)

    plan = Plan(
        goal="Competitive brief for Zomato",
        steps=[
            Step(
                id=1,
                description="Calculate invalid metric",
                tool="calculate",
                args={"expression": "10 / 0"},
                depends_on=[],
                success_criteria="Numeric output",
            ),
            Step(
                id=2,
                description="Independent search for Zomato",
                tool="web_search",
                args={"query": "Zomato competitors", "max_results": 3},
                depends_on=[],
                success_criteria="URLs returned",
            ),
            Step(
                id=3,
                description="Fetch top result from step 2",
                tool="fetch_page",
                args={"url": "{{step_2.urls[0]}}"},
                depends_on=[2],
                success_criteria="Text extracted",
            ),
            Step(
                id=4,
                description="Synthesize brief",
                tool="llm_synthesize",
                args={},
                depends_on=[1, 2, 3],
                success_criteria="Brief produced with gaps noted",
            ),
        ],
    )

    # Step 1 reformulation returns invalid expression too -> fails cleanly
    llm = _make_llm([json.dumps({"args": {"expression": "5 / 0"}})])
    executor = PlanExecutor(llm=llm, max_retries_per_step=1, retry_backoff_base_s=0.0, enable_llm_judge=False)

    mock_resp = MagicMock(
        status_code=200,
        url="https://example.com/zomato",
        headers={"Content-Type": "text/html"},
        text="<html><body><p>" + ("Zomato competes with Swiggy and Blinkit in food and quick commerce. " * 4) + "</p></body></html>",
    )

    with patch("agent.tools.search.DDGS") as mock_ddgs, patch("agent.tools.fetch.requests.get", return_value=mock_resp):
        mock_ddgs.return_value.text.return_value = [
            {"title": "Zomato", "href": "https://example.com/zomato", "body": "Competitors"}
        ]
        res = executor.execute(plan)

    statuses = {r.step_id: r.status for r in res.records}
    assert statuses[1] == "failed"
    assert statuses[2] == "succeeded"
    assert statuses[3] == "succeeded"
    assert statuses[4] == "succeeded"


def test_executor_max_tool_calls_limit_stops_loop(monkeypatch):
    monkeypatch.setattr("agent.executor.time.sleep", lambda _s: None)

    plan = Plan(
        goal="Test tool limit",
        steps=[
            Step(id=1, description="Search 1", tool="web_search", args={"query": "q1"}, success_criteria="ok"),
            Step(id=2, description="Search 2", tool="web_search", args={"query": "q2"}, success_criteria="ok"),
            Step(id=3, description="Search 3", tool="web_search", args={"query": "q3"}, success_criteria="ok"),
            Step(id=4, description="Synthesize", tool="llm_synthesize", args={}, depends_on=[1, 2, 3], success_criteria="ok"),
        ],
    )

    llm = _make_llm()
    executor = PlanExecutor(
        llm=llm,
        max_tool_calls=2,
        max_retries_per_step=3,
        retry_backoff_base_s=0.0,
        enable_llm_judge=False,
    )

    with patch("agent.tools.search.DDGS") as mock_ddgs:
        mock_ddgs.return_value.text.return_value = []
        res = executor.execute(plan)

    assert res.total_tool_calls == 2
    assert res.aborted_reason is not None
    assert "max_tool_calls" in res.aborted_reason


def test_validate_expression_grounded_checks_all_numbers():
    src = "Eternal (formerly Zomato) reported FY26 revenue of Rs 20,243 crore vs Rs 12,114 crore prior year."
    ok_flag, missing = validate_expression_grounded("(20243 - 12114) / 12114", src)
    assert ok_flag is True
    assert missing == []

    bad_flag, bad_missing = validate_expression_grounded("(99999 - 12114) / 12114", src)
    assert bad_flag is False
    assert "99999" in bad_missing


def test_executor_extract_figures_and_grounded_calculate_succeeds(monkeypatch):
    monkeypatch.setattr("agent.executor.time.sleep", lambda _s: None)

    page_text = (
        "Eternal Limited (formerly Zomato) posted revenue of 20,243 crore in the latest fiscal year "
        "compared with 12,114 crore in the prior fiscal year across food delivery and Blinkit."
    )
    mock_resp = MagicMock(
        status_code=200,
        url="https://example.com/eternal",
        headers={"Content-Type": "text/html"},
        text=f"<html><body><p>{page_text}</p></body></html>",
    )

    plan = Plan(
        goal="Competitive brief for Zomato",
        steps=[
            Step(id=1, description="Fetch financial page", tool="fetch_page", args={"url": "https://example.com/eternal"}, success_criteria="text"),
            Step(
                id=2,
                description="Extract latest and prior revenue",
                tool="extract_figures",
                args={"source_step": 1, "targets": ["latest_rev", "prior_rev"]},
                depends_on=[1],
                success_criteria="figures",
            ),
            Step(
                id=3,
                description="Compute growth ratio",
                tool="calculate",
                args={"expression": "(latest_rev - prior_rev) / prior_rev"},
                depends_on=[2],
                success_criteria="ratio",
            ),
            Step(id=4, description="Synthesize", tool="llm_synthesize", args={}, depends_on=[1, 2, 3], success_criteria="done"),
        ],
    )

    extract_json = {
        "figures": [
            {
                "name": "latest_rev",
                "value": 20243,
                "raw_number": "20,243",
                "unit": "crore",
                "quote": "posted revenue of 20,243 crore in the latest fiscal year",
            },
            {
                "name": "prior_rev",
                "value": 12114,
                "raw_number": "12,114",
                "unit": "crore",
                "quote": "compared with 12,114 crore in the prior fiscal year",
            },
        ],
        "missing": [],
    }
    llm = _make_llm([json.dumps(extract_json)])
    executor = PlanExecutor(llm=llm, retry_backoff_base_s=0.0, enable_llm_judge=False)

    with patch("agent.tools.fetch.requests.get", return_value=mock_resp):
        res = executor.execute(plan)

    statuses = {r.step_id: r.status for r in res.records}
    assert statuses == {1: "succeeded", 2: "succeeded", 3: "succeeded", 4: "succeeded"}
    calc_data = res.step_outputs[3]["data"]
    assert calc_data["expression"] == "(20243 - 12114) / 12114"
    assert abs(calc_data["result"] - 0.671042) < 1e-4


def test_executor_extract_figures_fails_when_missing_or_ungrounded_and_skips_calculate(monkeypatch):
    monkeypatch.setattr("agent.executor.time.sleep", lambda _s: None)

    page_text = (
        "Zomato operates food delivery and Blinkit quick commerce in India with growing order volumes "
        "and expanding restaurant partnerships across tier-1 and tier-2 cities."
    )
    mock_resp = MagicMock(
        status_code=200,
        url="https://example.com/no-nums",
        headers={"Content-Type": "text/html"},
        text=f"<html><body><p>{page_text}</p></body></html>",
    )

    plan = Plan(
        goal="Competitive brief for Zomato",
        steps=[
            Step(id=1, description="Fetch page", tool="fetch_page", args={"url": "https://example.com/no-nums"}, success_criteria="text"),
            Step(
                id=2,
                description="Extract missing revenue",
                tool="extract_figures",
                args={"source_step": 1, "targets": ["latest_rev"]},
                depends_on=[1],
                success_criteria="figures",
            ),
            Step(
                id=3,
                description="Compute growth",
                tool="calculate",
                args={"expression": "latest_rev * 2"},
                depends_on=[2],
                success_criteria="ratio",
            ),
            Step(id=4, description="Synthesize", tool="llm_synthesize", args={}, depends_on=[1, 2, 3], success_criteria="done"),
        ],
    )

    # Even if LLM tried to hallucinate a number not in page_text, grounding check rejects it
    hallucinated_extract = {
        "figures": [
            {
                "name": "latest_rev",
                "value": 99999,
                "raw_number": "99,999",
                "unit": "crore",
                "quote": "Zomato had 99,999 crore revenue",
            }
        ],
        "missing": [],
    }
    llm = _make_llm([json.dumps(hallucinated_extract)])
    executor = PlanExecutor(llm=llm, retry_backoff_base_s=0.0, enable_llm_judge=False)

    with patch("agent.tools.fetch.requests.get", return_value=mock_resp):
        res = executor.execute(plan)

    statuses = {r.step_id: r.status for r in res.records}
    assert statuses[1] == "succeeded"
    assert statuses[2] == "failed"
    assert statuses[3] == "skipped"
    assert statuses[4] == "succeeded"


def test_rank_search_urls_ordering_and_configurable_domains():
    results = [
        {"url": "https://www.marketing91.com/zomato-competitors/", "title": "Zomato SEO blog", "snippet": "list"},
        {"url": "https://www.economictimes.indiatimes.com/zomato-q3", "title": "ET Financial Results", "snippet": "revenue"},
        {"url": "https://www.zomato.com/investor-relations", "title": "Zomato Investor Relations", "snippet": "annual report"},
        {"url": "https://www.bseindia.com/xml-data/corpfiling/zomato.pdf", "title": "BSE Filing", "snippet": "quarterly results"},
        {"url": "https://d123.cloudfront.net/reports/q4-investor-deck.pdf", "title": "Investor Deck PDF", "snippet": "revenue"},
        {"url": "https://randomsite.org/notes", "title": "Random notes", "snippet": "food"},
    ]
    ranked = rank_search_urls(results, goal="Competitive brief for Zomato")
    urls = [r["url"] for r in ranked]

    # Official exchange, company/IR, and investor PDF CDN rank above news, general web, and SEO/blog
    assert urls.index("https://www.bseindia.com/xml-data/corpfiling/zomato.pdf") < urls.index(
        "https://www.economictimes.indiatimes.com/zomato-q3"
    )
    assert urls.index("https://www.zomato.com/investor-relations") < urls.index(
        "https://www.economictimes.indiatimes.com/zomato-q3"
    )
    assert urls.index("https://d123.cloudfront.net/reports/q4-investor-deck.pdf") < urls.index(
        "https://www.economictimes.indiatimes.com/zomato-q3"
    )
    assert urls.index("https://www.economictimes.indiatimes.com/zomato-q3") < urls.index("https://randomsite.org/notes")
    assert urls.index("https://randomsite.org/notes") < urls.index("https://www.marketing91.com/zomato-competitors/")

    # Configurable custom domain list overrides priority cleanly
    custom_ranked = rank_search_urls(
        [
            {"url": "https://custom-ir.example.org/q1", "title": "Custom IR", "snippet": "revenue"},
            {"url": "https://www.reuters.com/article", "title": "Reuters", "snippet": "revenue"},
        ],
        goal="Brief",
        domain_config={"company_domains": ("custom-ir.example.org",)},
    )
    assert custom_ranked[0]["url"] == "https://custom-ir.example.org/q1"


def test_extract_figures_recovery_tries_next_ranked_url_and_enforces_grounding(monkeypatch):
    monkeypatch.setattr("agent.executor.time.sleep", lambda _s: None)

    plan = Plan(
        goal="Competitive brief for Zomato",
        steps=[
            Step(id=1, description="Search Zomato results", tool="web_search", args={"query": "Zomato results"}, success_criteria="urls"),
            Step(id=2, description="Fetch top ranked source", tool="fetch_page", args={"url": "{{step_1.urls[0]}}"}, depends_on=[1], success_criteria="text"),
            Step(
                id=3,
                description="Extract revenue figures",
                tool="extract_figures",
                args={"source_step": 2, "targets": ["latest_rev", "prior_rev"]},
                depends_on=[2],
                success_criteria="figures",
            ),
            Step(
                id=4,
                description="Compute growth ratio",
                tool="calculate",
                args={"expression": "(latest_rev - prior_rev) / prior_rev"},
                depends_on=[3],
                success_criteria="ratio",
            ),
            Step(id=5, description="Synthesize", tool="llm_synthesize", args={}, depends_on=[1, 2, 3, 4], success_criteria="done"),
        ],
    )

    search_results = [
        {"title": "SEO Blog", "href": "https://www.marketing91.com/zomato-blog", "body": "General overview"},
        {"title": "BSE Filing", "href": "https://www.bseindia.com/filing.html", "body": "Q4 financial results"},
        {"title": "ET News", "href": "https://www.economictimes.indiatimes.com/zomato-rev", "body": "Revenue report"},
    ]

    def fake_get(url, **kwargs):
        if "bseindia.com" in url:
            # Ranked #1 (exchange) but happens to lack exact figures
            return MagicMock(
                status_code=200,
                url=url,
                headers={"Content-Type": "text/html"},
                text="<html><body><p>" + ("BSE corporate governance notice without quarterly revenue tables. " * 3) + "</p></body></html>",
            )
        if "economictimes.indiatimes.com" in url:
            # Ranked #2 (news) has the actual figures
            return MagicMock(
                status_code=200,
                url=url,
                headers={"Content-Type": "text/html"},
                text="<html><body><p>Zomato reported latest_rev of 5100 crore compared with prior_rev of 3400 crore in strong food delivery and quick commerce expansion across India.</p></body></html>",
            )
        return MagicMock(status_code=404, headers={}, text="Not found")

    # LLM calls: (1) initial extract on BSE -> missing; (2) extract on ET -> succeeds with verbatim quotes
    llm = _make_llm(
        [
            json.dumps({"figures": [], "missing": ["latest_rev", "prior_rev"]}),
            json.dumps(
                {
                    "figures": [
                        {
                            "name": "latest_rev",
                            "value": 5100,
                            "raw_number": "5100",
                            "unit": "crore",
                            "quote": "reported latest_rev of 5100 crore",
                        },
                        {
                            "name": "prior_rev",
                            "value": 3400,
                            "raw_number": "3400",
                            "unit": "crore",
                            "quote": "prior_rev of 3400 crore",
                        },
                    ],
                    "missing": [],
                }
            ),
        ]
    )
    executor = PlanExecutor(llm=llm, retry_backoff_base_s=0.0, enable_llm_judge=False)

    with patch("agent.tools.search.DDGS") as mock_ddgs, patch("agent.tools.fetch.requests.get", side_effect=fake_get):
        mock_ddgs.return_value.text.return_value = search_results
        res = executor.execute(plan)

    statuses = {r.step_id: r.status for r in res.records}
    assert statuses == {1: "succeeded", 2: "succeeded", 3: "succeeded", 4: "succeeded", 5: "succeeded"}
    # Ranked #1 URL (BSE) chosen for step 2 despite SEO blog being first in DuckDuckGo output
    assert res.records[1].resolved_args["url"] == "https://www.bseindia.com/filing.html"
    # Step 3 recovered via ET URL and recorded recovery
    assert any("economictimes.indiatimes.com" in r for r in res.records[2].recoveries)
    assert res.step_outputs[4]["data"]["result"] == 0.5


def test_extract_figures_recovery_reformulates_targets_and_enforces_grounding(monkeypatch, tmp_path):
    monkeypatch.setattr("agent.executor.time.sleep", lambda _s: None)
    from agent.trace import RunTracer

    page_text = (
        "Annual performance summary: Zomato recorded FY26 annual revenue of 20,243 crore "
        "up from FY25 annual revenue of 12,114 crore across all segments."
    )
    mock_resp = MagicMock(
        status_code=200,
        url="https://www.reuters.com/zomato-annual",
        headers={"Content-Type": "text/html"},
        text=f"<html><body><p>{page_text}</p></body></html>",
    )

    plan = Plan(
        goal="Competitive brief for Zomato",
        steps=[
            Step(id=1, description="Fetch annual page", tool="fetch_page", args={"url": "https://www.reuters.com/zomato-annual"}, success_criteria="text"),
            Step(
                id=2,
                description="Extract QoQ revenue",
                tool="extract_figures",
                args={"source_step": 1, "targets": ["q3_revenue", "q2_revenue"]},
                depends_on=[1],
                success_criteria="figures",
            ),
            Step(
                id=3,
                description="Compute growth",
                tool="calculate",
                args={"expression": "(q3_revenue - q2_revenue) / q2_revenue"},
                depends_on=[2],
                success_criteria="ratio",
            ),
            Step(id=4, description="Synthesize", tool="llm_synthesize", args={}, depends_on=[1, 2, 3], success_criteria="done"),
        ],
    )

    # Call 1: initial extract -> missing QoQ targets
    # Call 2: target reformulation -> extracts annual FY26/FY25 figures with verbatim quotes
    # Call 3: calculate expression builder binds reformulated figure names
    llm = _make_llm(
        [
            json.dumps({"figures": [], "missing": ["q3_revenue", "q2_revenue"]}),
            json.dumps(
                {
                    "possible": True,
                    "reformulated_targets": ["fy26_annual_revenue", "fy25_annual_revenue"],
                    "reason": "Page contains annual FY revenue instead of quarterly revenue",
                    "figures": [
                        {
                            "name": "fy26_annual_revenue",
                            "value": 20243,
                            "raw_number": "20,243",
                            "unit": "INR crore",
                            "period": "FY26",
                            "quote": "FY26 annual revenue of 20,243 crore",
                        },
                        {
                            "name": "fy25_annual_revenue",
                            "value": 12114,
                            "raw_number": "12,114",
                            "unit": "INR crore",
                            "period": "FY25",
                            "quote": "FY25 annual revenue of 12,114 crore",
                        },
                    ],
                }
            ),
            json.dumps({"expression": "(20243 - 12114) / 12114"}),
        ]
    )
    tracer = RunTracer(out_dir=tmp_path / "trace_reform", use_color=False)
    executor = PlanExecutor(llm=llm, tracer=tracer, retry_backoff_base_s=0.0, enable_llm_judge=False)

    with patch("agent.tools.fetch.requests.get", return_value=mock_resp):
        res = executor.execute(plan)

    statuses = {r.step_id: r.status for r in res.records}
    assert statuses == {1: "succeeded", 2: "succeeded", 3: "succeeded", 4: "succeeded"}
    assert any("reformulated targets" in r.lower() for r in res.records[1].recoveries)
    assert abs(res.step_outputs[3]["data"]["result"] - 0.671042) < 1e-4

    transcript = tracer.transcript_path.read_text(encoding="utf-8")
    assert "re-examining already-fetched text" in transcript
    assert "['q3_revenue', 'q2_revenue'] -> ['fy26_annual_revenue', 'fy25_annual_revenue']" in transcript
    assert "checking https://" not in transcript


def test_extract_figures_returns_units_period_and_handles_nulls(monkeypatch):
    monkeypatch.setattr("agent.executor.time.sleep", lambda _s: None)

    page_text = (
        "In Q2 FY27, Eternal reported revenue of INR 5,400 crore while its active order count reached 95 million "
        "across quick commerce and food delivery operations."
    )
    mock_resp = MagicMock(
        status_code=200,
        url="https://www.bseindia.com/q2-fy27.html",
        headers={"Content-Type": "text/html"},
        text=f"<html><body><p>{page_text}</p></body></html>",
    )

    plan = Plan(
        goal="Brief for Zomato",
        steps=[
            Step(id=1, description="Fetch results", tool="fetch_page", args={"url": "https://www.bseindia.com/q2-fy27.html"}, success_criteria="text"),
            Step(
                id=2,
                description="Extract figures with units",
                tool="extract_figures",
                args={"source_step": 1, "targets": ["revenue", "orders"]},
                depends_on=[1],
                success_criteria="figures",
            ),
            Step(id=3, description="Synthesize", tool="llm_synthesize", args={}, depends_on=[1, 2], success_criteria="done"),
        ],
    )

    extract_json = {
        "figures": [
            {
                "name": "revenue",
                "value": 5400,
                "raw_number": "5,400",
                "unit": "INR crore",
                "period": "Q2 FY27",
                "quote": "In Q2 FY27, Eternal reported revenue of INR 5,400 crore",
            },
            {
                "name": "orders",
                "value": 95,
                "raw_number": "95",
                "unit": None,
                "period": None,
                "quote": "active order count reached 95 million",
            },
        ],
        "missing": [],
    }
    llm = _make_llm([json.dumps(extract_json)])
    executor = PlanExecutor(llm=llm, retry_backoff_base_s=0.0, enable_llm_judge=False)

    with patch("agent.tools.fetch.requests.get", return_value=mock_resp):
        res = executor.execute(plan)

    figs = res.step_outputs[2]["data"]["figures"]
    assert figs[0]["unit"] == "INR crore"
    assert figs[0]["period"] == "Q2 FY27"
    assert figs[0]["unit_unspecified"] is False

    assert figs[1]["unit"] is None
    assert figs[1]["period"] is None
    assert figs[1]["unit_unspecified"] is True
    assert "unit unspecified" in res.records[1].result_summary


def test_extract_figures_fails_after_max_3_sources_when_all_lack_figures(monkeypatch):
    monkeypatch.setattr("agent.executor.time.sleep", lambda _s: None)

    search_results = [
        {"title": f"Source {i}", "href": f"https://www.reuters.com/zomato-{i}", "body": "Overview"}
        for i in range(5)
    ]
    fetched_urls: list[str] = []

    def fake_get(url, **kwargs):
        fetched_urls.append(url)
        return MagicMock(
            status_code=200,
            url=url,
            headers={"Content-Type": "text/html"},
            text="<html><body><p>" + ("Qualitative discussion about Zomato food delivery and Blinkit quick commerce without revenue numbers. " * 3) + "</p></body></html>",
        )

    plan = Plan(
        goal="Competitive brief for Zomato",
        steps=[
            Step(id=1, description="Search", tool="web_search", args={"query": "Zomato"}, success_criteria="urls"),
            Step(id=2, description="Fetch", tool="fetch_page", args={"url": "{{step_1.urls[0]}}"}, depends_on=[1], success_criteria="text"),
            Step(
                id=3,
                description="Extract figures",
                tool="extract_figures",
                args={"source_step": 2, "targets": ["q3_revenue"]},
                depends_on=[2],
                success_criteria="figures",
            ),
            Step(
                id=4,
                description="Calc",
                tool="calculate",
                args={"expression": "q3_revenue * 2"},
                depends_on=[3],
                success_criteria="calc",
            ),
            Step(id=5, description="Synthesize", tool="llm_synthesize", args={}, depends_on=[1, 2, 3, 4], success_criteria="done"),
        ],
    )

    # 3 extract attempts (source 1 + 2 more ranked sources = max 3 sources) + 3 reformulation attempts (all impossible)
    llm = _make_llm(
        [
            json.dumps({"figures": [], "missing": ["q3_revenue"]}),
            json.dumps({"figures": [], "missing": ["q3_revenue"]}),
            json.dumps({"figures": [], "missing": ["q3_revenue"]}),
            json.dumps({"possible": False, "reason": "No financial figures present"}),
            json.dumps({"possible": False, "reason": "No financial figures present"}),
            json.dumps({"possible": False, "reason": "No financial figures present"}),
        ]
    )
    executor = PlanExecutor(llm=llm, retry_backoff_base_s=0.0, enable_llm_judge=False)

    with patch("agent.tools.search.DDGS") as mock_ddgs, patch("agent.tools.fetch.requests.get", side_effect=fake_get):
        mock_ddgs.return_value.text.return_value = search_results
        res = executor.execute(plan)

    statuses = {r.step_id: r.status for r in res.records}
    assert statuses[3] == "failed"
    assert statuses[4] == "skipped"
    assert statuses[5] == "succeeded"
    # Max 3 sources fetched in total (1 in step 2 + 2 in step 3 recovery)
    assert len(fetched_urls) == 3


def test_rank_search_urls_prefers_newer_period_within_same_tier_and_logs_period(tmp_path):
    from agent.trace import RunTracer

    results = [
        {
            "url": "https://www.bseindia.com/xml-data/corpfiling/zomato-Q1FY26-results.pdf",
            "title": "Zomato Q1 FY26 Financial Results",
            "snippet": "Quarterly results",
        },
        {
            "url": "https://www.bseindia.com/xml-data/corpfiling/zomato-FY2026-annual.pdf",
            "title": "Annual Report FY2026",
            "snippet": "Annual results",
        },
        {
            "url": "https://www.bseindia.com/xml-data/corpfiling/eternal-Q2FY27-results.pdf",
            "title": "Eternal Q2 FY27 Financial Results",
            "snippet": "Quarterly results",
        },
    ]
    ranked = rank_search_urls(results, goal="Competitive brief for Zomato")
    assert ranked[0]["url"].endswith("eternal-Q2FY27-results.pdf")
    assert ranked[0]["period"] == "Q2 FY27"
    assert ranked[1]["url"].endswith("zomato-FY2026-annual.pdf")
    assert ranked[2]["url"].endswith("zomato-Q1FY26-results.pdf")

    tracer = RunTracer(out_dir=tmp_path / "rank_trace", use_color=False)
    executor = PlanExecutor(llm=_make_llm(), tracer=tracer, enable_llm_judge=False)
    resolved = executor._resolve_args(
        Step(id=2, description="Fetch", tool="fetch_page", args={"url": "{{step_1.urls[0]}}"}, depends_on=[1]),
        step_outputs={1: {"ok": True, "data": results}},
        collected_urls=[],
        tried_urls=set(),
        goal="Competitive brief for Zomato",
    )
    assert resolved["url"].endswith("eternal-Q2FY27-results.pdf")
    transcript = tracer.transcript_path.read_text(encoding="utf-8")
    assert "period=Q2 FY27" in transcript


def test_adaptive_calculation_uses_extracted_ebitda_variables_and_rejects_unextracted_vars(monkeypatch):
    monkeypatch.setattr("agent.executor.time.sleep", lambda _s: None)

    page_text = (
        "Eternal reported Adjusted EBITDA of 220 crore in Q2 FY27 compared with Adjusted EBITDA of 180 crore in Q1 FY27."
    )
    mock_resp = MagicMock(
        status_code=200,
        url="https://www.bseindia.com/q2fy27.html",
        headers={"Content-Type": "text/html"},
        text=f"<html><body><p>{page_text}</p></body></html>",
    )

    plan = Plan(
        goal="Brief for Zomato",
        steps=[
            Step(id=1, description="Fetch results", tool="fetch_page", args={"url": "https://www.bseindia.com/q2fy27.html"}, success_criteria="text"),
            Step(
                id=2,
                description="Extract figures",
                tool="extract_figures",
                args={"source_step": 1, "targets": ["q2_revenue", "q1_revenue"]},
                depends_on=[1],
                success_criteria="figures",
            ),
            Step(
                id=3,
                description="Compute revenue QoQ growth",
                tool="calculate",
                args={"expression": "(q2_revenue - q1_revenue) / q1_revenue"},
                depends_on=[2],
                success_criteria="growth ratio",
            ),
            Step(id=4, description="Synthesize", tool="llm_synthesize", args={}, depends_on=[1, 2, 3], success_criteria="done"),
        ],
    )

    # Extract misses revenue, reformulates to Adjusted EBITDA for two periods, then calculate adapts using extracted variables
    llm = _make_llm(
        [
            json.dumps({"figures": [], "missing": ["q2_revenue", "q1_revenue"]}),
            json.dumps(
                {
                    "possible": True,
                    "reformulated_targets": ["adjusted_ebitda_q2_fy27", "adjusted_ebitda_q1_fy27"],
                    "reason": "Page reports Adjusted EBITDA across two quarters instead of revenue",
                    "figures": [
                        {
                            "name": "adjusted_ebitda_q2_fy27",
                            "value": 220,
                            "raw_number": "220",
                            "unit": "INR crore",
                            "period": "Q2 FY27",
                            "quote": "Adjusted EBITDA of 220 crore in Q2 FY27",
                        },
                        {
                            "name": "adjusted_ebitda_q1_fy27",
                            "value": 180,
                            "raw_number": "180",
                            "unit": "INR crore",
                            "period": "Q1 FY27",
                            "quote": "Adjusted EBITDA of 180 crore in Q1 FY27",
                        },
                    ],
                }
            ),
            json.dumps(
                {
                    "expression": "(adjusted_ebitda_q2_fy27 - adjusted_ebitda_q1_fy27) / adjusted_ebitda_q1_fy27",
                    "metric_label": "Adjusted EBITDA QoQ growth",
                }
            ),
        ]
    )
    executor = PlanExecutor(llm=llm, retry_backoff_base_s=0.0, enable_llm_judge=False)

    with patch("agent.tools.fetch.requests.get", return_value=mock_resp):
        res = executor.execute(plan)

    statuses = {r.step_id: r.status for r in res.records}
    assert statuses == {1: "succeeded", 2: "succeeded", 3: "succeeded", 4: "succeeded"}
    assert "Adjusted EBITDA QoQ growth" in res.records[2].result_summary
    assert res.step_outputs[3]["data"]["metric_label"] == "Adjusted EBITDA QoQ growth"
    assert abs(res.step_outputs[3]["data"]["result"] - 0.222222) < 1e-5

    # Grounding check: reject an unextracted variable name proposed by the LLM
    bad_llm = _make_llm(
        [
            json.dumps({"expression": "(adjusted_ebitda_q2_fy27 - invented_var) / invented_var", "metric_label": "Bad"})
        ]
    )
    bad_exec = PlanExecutor(llm=bad_llm, enable_llm_judge=False)
    expr, _lbl, err = bad_exec._build_grounded_calc_expression(
        plan.steps[2],
        res.step_outputs[2]["data"],
    )
    assert expr is None
    assert "unextracted variable" in err.lower()
