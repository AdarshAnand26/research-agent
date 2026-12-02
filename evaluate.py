"""Automated self-evaluation harness running the agent across multiple companies."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from agent.config import DEFAULT_EVAL_COMPANIES, DEFAULT_EVAL_OUT_DIR
from agent.llm import GeminiClient
from agent.planner import validate_plan
from main import run_agent

DEFAULT_COMPANIES = DEFAULT_EVAL_COMPANIES

_REQUIRED_REPORT_KEYS = {
    "goal",
    "assumptions",
    "plan",
    "execution_summary",
    "key_findings",
    "sources",
    "failures_and_recoveries",
    "limitations",
    "confidence_note",
}


def _extract_cited_urls(report):
    kf = report.get("key_findings") or {}
    cited = []
    for section in ("competitors", "market_signals", "strategic_takeaways"):
        for item in kf.get(section) or []:
            if isinstance(item, dict):
                cited.extend(str(u).strip() for u in (item.get("citations") or []) if str(u).strip())
    return cited


def score_report(report: dict[str, Any]) -> dict[str, Any]:
    """Score a single run report across validity, execution, breadth, completeness, and grounding."""
    try:
        validate_plan(report.get("plan"))
        plan_valid = True
    except Exception:
        plan_valid = False

    metrics = report.get("metrics") or {}
    all_succeeded = (
        int(metrics.get("steps_total", 0)) > 0
        and int(metrics.get("steps_succeeded", 0)) == int(metrics.get("steps_total", 0))
    )

    sources = report.get("sources") or []
    collected_urls = {str(s.get("url", "")).strip() for s in sources if isinstance(s, dict)}
    sources_gt_3 = len(collected_urls) > 3

    kf = report.get("key_findings") or {}
    sections_complete = (
        _REQUIRED_REPORT_KEYS.issubset(report.keys())
        and bool(str(kf.get("overview", "")).strip())
        and bool(kf.get("competitors"))
        and bool(kf.get("market_signals"))
    )

    cited_urls = _extract_cited_urls(report)
    hallucinated_urls = [u for u in cited_urls if u not in collected_urls]
    no_hallucinated_urls = len(hallucinated_urls) == 0

    total_score = sum(
        1 for passed in (plan_valid, all_succeeded, sources_gt_3, sections_complete, no_hallucinated_urls) if passed
    )
    return {
        "plan_valid": plan_valid,
        "all_steps_succeeded": all_succeeded,
        "sources_count": len(collected_urls),
        "sources_gt_3": sources_gt_3,
        "sections_complete": sections_complete,
        "cited_urls_count": len(cited_urls),
        "hallucinated_urls": hallucinated_urls,
        "no_hallucinated_urls": no_hallucinated_urls,
        "score": f"{total_score}/5",
        "score_numeric": total_score,
    }


def _failed_eval_record(company, out_dir, exc):
    return {
        "company": company,
        "status": f"error: {exc}",
        "out_dir": str(out_dir),
        "plan_valid": False,
        "all_steps_succeeded": False,
        "sources_count": 0,
        "sources_gt_3": False,
        "sections_complete": False,
        "cited_urls_count": 0,
        "hallucinated_urls": [],
        "no_hallucinated_urls": False,
        "score": "0/5",
        "score_numeric": 0,
    }


def evaluate_companies(
    companies: list[str],
    out_root: str | Path = DEFAULT_EVAL_OUT_DIR,
    use_cache: bool = True,
    llm: GeminiClient | None = None,
) -> list[dict[str, Any]]:
    """Run the agent on each company and return scored evaluation records."""
    root = Path(out_root)
    root.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []

    for company in companies:
        slug = "".join(ch.lower() if ch.isalnum() else "_" for ch in company).strip("_") or "company"
        out_dir = root / slug
        try:
            run_out = run_agent(
                goal=f"Produce a competitive-landscape brief for {company}",
                out_dir=out_dir,
                use_cache=use_cache,
                llm=llm,
            )
            scores = score_report(run_out["report"])
            results.append({"company": company, "status": "completed", "out_dir": str(out_dir), **scores})
        except Exception as exc:
            results.append(_failed_eval_record(company, out_dir, exc))

    (root / "evaluation_summary.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    return results


def print_summary_table(results: list[dict[str, Any]]) -> None:
    """Print a compact summary table of evaluation scores."""
    header = (
        f"{'Company':<16} | {'Plan':<5} | {'AllOK':<5} | {'Src>3':<8} | "
        f"{'Complete':<8} | {'Grounded':<8} | {'Score':<5}"
    )
    print("\n" + "=" * len(header))
    print("EVALUATION SUMMARY")
    print("=" * len(header))
    print(header)
    print("-" * len(header))
    for row in results:
        src_str = f"{'Y' if row['sources_gt_3'] else 'N'} ({row['sources_count']})"
        print(
            f"{row['company']:<16} | "
            f"{'Y' if row['plan_valid'] else 'N':<5} | "
            f"{'Y' if row['all_steps_succeeded'] else 'N':<5} | "
            f"{src_str:<8} | "
            f"{'Y' if row['sections_complete'] else 'N':<8} | "
            f"{'Y' if row['no_hallucinated_urls'] else 'N':<8} | "
            f"{row['score']:<5}"
        )
    print("=" * len(header))


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for multi-company evaluation."""
    parser = argparse.ArgumentParser(description="Evaluate the research agent on multiple companies.")
    parser.add_argument(
        "--companies",
        nargs="+",
        default=DEFAULT_COMPANIES,
        help="List of company names to evaluate (default: Zomato Stripe Notion).",
    )
    parser.add_argument(
        "--out",
        default=DEFAULT_EVAL_OUT_DIR,
        help="Root directory for evaluation outputs (default: runs/eval).",
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="Disable disk caching during evaluation.",
    )
    args = parser.parse_args(argv)

    results = evaluate_companies(companies=args.companies, out_root=args.out, use_cache=not args.no_cache)
    print_summary_table(results)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
