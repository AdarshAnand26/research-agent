"""CLI entry point for the Agentic Competitive-Landscape Brief Agent."""

from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from agent.cache import configure_cache
from agent.config import (
    DEFAULT_MAX_LLM_CALLS,
    DEFAULT_MAX_RETRIES_PER_STEP,
    DEFAULT_MAX_TOOL_CALLS,
    DEFAULT_WALL_CLOCK_TIMEOUT_S,
    MAX_PLAN_STEPS,
)
from agent.executor import ExecutionResult, PlanExecutor
from agent.llm import GeminiClient, LLMError, LLMUnavailableError
from agent.planner import PlanValidationError, create_plan
from agent.reporter import build_report_payload, synthesize_grounded_brief, write_reports
from agent.tools import TOOLS
from agent.tools.base import reset_simulated_failure, set_simulated_failure
from agent.trace import RunTracer
from check_models import run_model_check


def _slugify(text, max_len=32):
    slug = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return (slug[:max_len] or "run").strip("_")


def run_agent(
    goal: str,
    out_dir: str | Path | None = None,
    simulate_failure: str | None = None,
    max_steps: int = MAX_PLAN_STEPS,
    max_tool_calls: int = DEFAULT_MAX_TOOL_CALLS,
    max_llm_calls: int = DEFAULT_MAX_LLM_CALLS,
    max_retries: int = DEFAULT_MAX_RETRIES_PER_STEP,
    timeout_s: float = DEFAULT_WALL_CLOCK_TIMEOUT_S,
    use_cache: bool = True,
    verbose: bool = False,
    model: str | None = None,
    llm: GeminiClient | None = None,
) -> dict[str, Any]:
    """Run the full Plan -> Execute -> Report pipeline and return run metadata and report."""
    load_dotenv()

    if out_dir is None:
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        out_path = Path("runs") / f"{_slugify(goal)}_{ts}"
    else:
        out_path = Path(out_dir)

    configure_cache(enabled=use_cache)
    reset_simulated_failure()
    if simulate_failure:
        set_simulated_failure(simulate_failure)

    tracer = RunTracer(out_dir=out_path, verbose=verbose)
    client = llm or GeminiClient(
        model=model,
        max_llm_calls=max_llm_calls,
        use_cache=use_cache,
        on_event=tracer.log_llm_event,
    )
    if llm is not None and getattr(llm, "on_event", None) is None:
        llm.on_event = tracer.log_llm_event

    tracer.log_run_start(
        goal=goal,
        simulate_failure=simulate_failure,
        cache_enabled=use_cache,
        model_chain=getattr(client, "model_chain", None),
    )

    try:
        plan = create_plan(goal=goal, llm=client, max_steps=max_steps)
    except LLMUnavailableError as exc:
        tracer.emit(f"FATAL: Planning failed: {exc}")
        tracer.event("run_failed", stage="planner", error=str(exc), raw_errors=exc.raw_failures)
        raise
    except (PlanValidationError, LLMError) as exc:
        tracer.emit(f"FATAL: Planning failed: {exc}")
        tracer.event("run_failed", stage="planner", error=str(exc))
        raise

    tracer.log_plan(plan)

    executor = PlanExecutor(
        llm=client,
        tracer=tracer,
        max_tool_calls=max_tool_calls,
        max_retries_per_step=max_retries,
        wall_clock_timeout_s=timeout_s,
        use_cache=use_cache,
    )

    def _synthesize(current_plan, exec_res: ExecutionResult) -> dict[str, Any]:
        return synthesize_grounded_brief(current_plan, exec_res, client)

    exec_result = executor.execute(plan, synthesize_fn=_synthesize)
    report = build_report_payload(plan=plan, exec_result=exec_result, run_id=tracer.run_id, llm=client)
    json_path, md_path = write_reports(out_path, report)

    metrics = report["metrics"]
    tracer.log_final_report(
        json_path=json_path,
        md_path=md_path,
        total_tool_calls=exec_result.total_tool_calls,
        succeeded=metrics["steps_succeeded"],
        total=metrics["steps_total"],
        llm_model_used=report.get("llm_model_used"),
        llm_fallbacks=report.get("llm_fallbacks"),
        llm_calls=metrics.get("llm_calls"),
        llm_cache_hits=metrics.get("llm_cache_hits"),
    )

    reset_simulated_failure()
    return {
        "run_id": tracer.run_id,
        "out_dir": str(out_path),
        "report_json": str(json_path),
        "report_md": str(md_path),
        "trace_jsonl": str(tracer.trace_path),
        "transcript_txt": str(tracer.transcript_path),
        "report": report,
    }


def build_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="main.py",
        description="Agentic Competitive-Landscape Brief Agent powered by Google Gemini.",
    )
    parser.add_argument(
        "goal",
        nargs="?",
        default=None,
        help='Natural-language research goal, e.g. "Produce a competitive-landscape brief for Zomato"',
    )
    parser.add_argument(
        "--model",
        default=None,
        help="Override GEMINI_MODEL primary model for this run.",
    )
    parser.add_argument(
        "--check-models",
        action="store_true",
        help="Probe all models in the configured fallback chain once and exit.",
    )
    parser.add_argument(
        "--simulate-failure",
        choices=sorted(TOOLS.keys()),
        default=None,
        help="Arm a one-shot simulated timeout for the specified tool to demonstrate recovery.",
    )
    parser.add_argument(
        "--out",
        default=None,
        help="Output directory for report.json, report.md, trace.jsonl, and transcript.txt.",
    )
    parser.add_argument(
        "--max-steps",
        type=int,
        default=MAX_PLAN_STEPS,
        help="Maximum number of steps in the generated plan (4-8, default: 8).",
    )
    parser.add_argument(
        "--max-tool-calls",
        type=int,
        default=DEFAULT_MAX_TOOL_CALLS,
        help="Global maximum number of tool calls per run (default: 25).",
    )
    parser.add_argument(
        "--max-llm-calls",
        type=int,
        default=DEFAULT_MAX_LLM_CALLS,
        help=f"Maximum non-cached LLM calls per run (default: {DEFAULT_MAX_LLM_CALLS}).",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=DEFAULT_MAX_RETRIES_PER_STEP,
        help="Maximum retries per step on retryable errors (default: 3).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_WALL_CLOCK_TIMEOUT_S,
        help="Overall wall-clock timeout in seconds (default: 300).",
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="Disable the on-disk JSON cache for web_search and fetch_page.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable detailed debug logging on stderr.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint returning process exit code (non-zero only on total failure)."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.check_models:
        return run_model_check(primary_model=args.model)

    if not args.goal or not str(args.goal).strip():
        parser.error("goal is required unless --check-models is specified")

    try:
        result = run_agent(
            goal=args.goal,
            out_dir=args.out,
            simulate_failure=args.simulate_failure,
            max_steps=args.max_steps,
            max_tool_calls=args.max_tool_calls,
            max_llm_calls=args.max_llm_calls,
            max_retries=args.max_retries,
            timeout_s=args.timeout,
            use_cache=not args.no_cache,
            verbose=args.verbose,
            model=args.model,
        )
        return 1 if result["report"]["metrics"]["steps_succeeded"] == 0 else 0
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
