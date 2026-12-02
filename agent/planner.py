"""Goal-to-plan generator with strict schema/dependency validation and single-retry repair."""

from __future__ import annotations

import ast
import json
from datetime import datetime, timezone
from typing import Any

from agent.config import MAX_PLAN_STEPS, MIN_PLAN_STEPS
from agent.llm import GeminiClient, JSONRepairError, LLMError
from agent.models import Plan, Step
from agent.tools import PLANNER_ALLOWED_TOOLS, get_tool_descriptions


class PlanValidationError(ValueError):
    """Raised when a generated plan fails validation even after re-prompting."""


_PLANNER_SYSTEM_PROMPT = """You are an expert competitive-intelligence research planner.
Today's date is {today}.
Given a user goal and a list of available tools, produce a rigorous, executable step-by-step plan in strict JSON.

Rules:
1. Return ONLY valid JSON matching the exact schema below.
2. Produce between 4 and {max_steps} steps (inclusive).
3. The LAST step MUST use tool "llm_synthesize" and depend on the earlier data-gathering steps. Earlier steps MUST NOT use "llm_synthesize".
4. Every step id must be a sequential integer starting at 1 (1, 2, 3, ...).
5. "depends_on" must only reference earlier step IDs (strictly < current step id).
6. For "fetch_page" steps that inspect URLs discovered by an earlier "web_search" step, set "depends_on" to include that search step ID and set "url" to a clear template like "{{{{step_1.urls[0]}}}}" (or "{{{{step_1.urls[1]}}}}").
7. FRESHNESS & REBRANDING:
   - NEVER hard-code specific years (e.g. 2023, 2024, 2025) in "web_search" queries unless the user's goal explicitly asked for a specific year. Use terms like "latest", "recent", or "current" instead, and prefer the most recent available data relative to today ({today}).
   - When the goal names a company that may have been renamed or rebranded, make Step 1 search for its current legal/corporate name first (e.g., "<company> formerly known as OR renamed OR rebranded") and use the current legal/brand identity in subsequent queries.
8. GROUNDED CALCULATIONS & FINANCIAL FETCHES:
   - NEVER invent or put raw numeric literals into "calculate" args before data has been fetched.
   - Any "fetch_page" step intended to obtain financial figures (including any "fetch_page" feeding an "extract_figures" step) MUST depend on a "web_search" step whose query specifically targets financial results or filings (e.g., "<company> quarterly results investor relations" or "<company> financial results annual report"), NOT a general market-positioning or competitor-list search.
   - If you include a calculation, you MUST use a two-stage flow:
     (a) First add an "extract_figures" step depending on a financial "fetch_page" step, with args {{"source_step": <id>, "targets": ["metric_a", "metric_b"]}}.
     (b) Then add a "calculate" step depending on that "extract_figures" step, with args {{"expression": "(metric_a - metric_b) / metric_b", "source_step": <extract_step_id>}} using ONLY symbolic variable names (zero numeric constants).
9. If the goal is ambiguous, broad, or underspecified (e.g. unclear geography, business line, or timeframe), explicitly list your assumptions in "assumptions" rather than silently guessing.
10. Include at least 2 distinct "web_search" steps and 1-2 "fetch_page" steps for primary evidence.
11. Every step must include "reasoning" (why this step is needed) and concrete, testable "success_criteria".

Required JSON Schema:
{{
  "goal": "string",
  "assumptions": ["string"],
  "steps": [
    {{
      "id": 1,
      "description": "string",
      "reasoning": "string",
      "tool": "web_search | fetch_page | extract_figures | calculate | llm_synthesize",
      "args": {{}},
      "depends_on": [0],
      "success_criteria": "string"
    }}
  ]
}}"""

_FINANCIAL_INTENT_KEYWORDS = (
    "financial",
    "revenue",
    "earnings",
    "quarter",
    "quarterly",
    "annual report",
    "filing",
    "ebitda",
    "profit",
    "income",
    "balance sheet",
    "investor",
    "results",
    "growth",
    "margin",
    "gmv",
    "arr",
    "valuation",
    "figures",
    "metrics",
)

_FINANCIAL_QUERY_KEYWORDS = (
    "financial",
    "revenue",
    "earnings",
    "quarter",
    "quarterly",
    "annual",
    "filing",
    "investor",
    "results",
    "ebitda",
    "profit",
    "income",
    "10-k",
    "10-q",
    "balance sheet",
    "annual report",
    "gmv",
    "arr",
    "valuation",
    "nse",
    "bse",
)


def _is_financial_intent_text(text):
    lower = text.lower()
    return any(kw in lower for kw in _FINANCIAL_INTENT_KEYWORDS)


def _is_financial_search_query(query):
    lower = query.lower()
    return any(kw in lower for kw in _FINANCIAL_QUERY_KEYWORDS)


def _expression_contains_numeric_literals(expression):
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and not isinstance(node.value, bool) and isinstance(node.value, (int, float)):
            return True
    return False


def _validate_step_dependencies(step_id, deps_raw, seen_ids):
    if deps_raw is None:
        return []
    if not isinstance(deps_raw, list):
        raise PlanValidationError(f"Step {step_id} 'depends_on' must be a list of step IDs.")

    deps = []
    for dep in deps_raw:
        if isinstance(dep, bool) or not isinstance(dep, int):
            raise PlanValidationError(f"Step {step_id} has non-integer dependency: {dep!r}.")
        if dep == step_id:
            raise PlanValidationError(f"Step {step_id} cannot depend on itself.")
        if dep not in seen_ids:
            raise PlanValidationError(f"Step {step_id} depends on step {dep}, which does not precede it.")
        if dep not in deps:
            deps.append(dep)
    return deps


def _validate_step_args(step_id, tool, args, deps, tool_by_id):
    if tool == "web_search" and not str(args.get("query", "")).strip():
        raise PlanValidationError(f"Step {step_id} (web_search) requires a non-empty 'query' arg.")
    if tool == "fetch_page" and not str(args.get("url", "")).strip():
        raise PlanValidationError(f"Step {step_id} (fetch_page) requires a non-empty 'url' arg.")
    if tool == "extract_figures":
        if not deps:
            raise PlanValidationError(
                f"Step {step_id} (extract_figures) must depend on an earlier fetch_page or web_search step."
            )
        if not any(tool_by_id.get(d) in ("fetch_page", "web_search") for d in deps):
            raise PlanValidationError(
                f"Step {step_id} (extract_figures) must depend on a preceding fetch_page or web_search step."
            )
        targets = args.get("targets")
        if not isinstance(targets, list) or not any(str(t).strip() for t in targets):
            raise PlanValidationError(f"Step {step_id} (extract_figures) requires a non-empty 'targets' list.")
    if tool == "calculate":
        expr = str(args.get("expression") or args.get("expression_template") or "").strip()
        if not expr:
            raise PlanValidationError(f"Step {step_id} (calculate) requires a non-empty 'expression' arg.")
        if not any(tool_by_id.get(d) == "extract_figures" for d in deps):
            raise PlanValidationError(
                f"Step {step_id} (calculate) must depend on an 'extract_figures' step rather than using hardcoded numbers."
            )
        if _expression_contains_numeric_literals(expr):
            raise PlanValidationError(
                f"Step {step_id} (calculate) must not pre-fill numeric literals ('{expr}'); "
                "use symbolic variable names resolved from extract_figures."
            )


def _validate_step_item(idx, item, total_steps, seen_ids, tool_by_id):
    if not isinstance(item, dict):
        raise PlanValidationError(f"Step at index {idx} must be a JSON object.")
    if "id" not in item or isinstance(item["id"], bool) or not isinstance(item["id"], int):
        raise PlanValidationError(f"Step at index {idx} must have an integer 'id'.")

    step_id = item["id"]
    if step_id <= 0 or step_id in seen_ids:
        raise PlanValidationError(f"Invalid or duplicate step id: {step_id}.")

    tool = str(item.get("tool", "")).strip()
    if tool not in PLANNER_ALLOWED_TOOLS:
        raise PlanValidationError(
            f"Step {step_id} has invalid tool '{tool}'. Allowed tools: {sorted(PLANNER_ALLOWED_TOOLS)}."
        )

    is_last = idx == total_steps - 1
    if is_last and tool != "llm_synthesize":
        raise PlanValidationError(f"Last step (step {step_id}) must use tool 'llm_synthesize', got '{tool}'.")
    if not is_last and tool == "llm_synthesize":
        raise PlanValidationError(f"Step {step_id} uses 'llm_synthesize' before the final step.")

    description = str(item.get("description", "")).strip()
    if not description:
        raise PlanValidationError(f"Step {step_id} must have a non-empty 'description'.")

    success_criteria = str(item.get("success_criteria", "")).strip()
    if not success_criteria:
        raise PlanValidationError(f"Step {step_id} must have non-empty 'success_criteria'.")

    args = {} if item.get("args") is None else item.get("args")
    if not isinstance(args, dict):
        raise PlanValidationError(f"Step {step_id} 'args' must be a JSON object.")

    deps = _validate_step_dependencies(step_id, item.get("depends_on"), seen_ids)
    _validate_step_args(step_id, tool, args, deps, tool_by_id)

    seen_ids.add(step_id)
    tool_by_id[step_id] = tool
    return Step(
        id=step_id,
        description=description,
        tool=tool,
        args=dict(args),
        depends_on=deps,
        success_criteria=success_criteria,
        reasoning=str(item.get("reasoning", "")).strip(),
    )


def _validate_financial_fetch_dependencies(validated_steps):
    steps_by_id = {s.id: s for s in validated_steps}
    fetch_ids_feeding_extract = set()
    for step in validated_steps:
        if step.tool != "extract_figures":
            continue
        src_arg = step.args.get("source_step")
        if isinstance(src_arg, int) and src_arg in steps_by_id and steps_by_id[src_arg].tool == "fetch_page":
            fetch_ids_feeding_extract.add(src_arg)
        for dep in step.depends_on:
            if dep in steps_by_id and steps_by_id[dep].tool == "fetch_page":
                fetch_ids_feeding_extract.add(dep)

    for step in validated_steps:
        if step.tool != "fetch_page":
            continue
        is_financial_fetch = (step.id in fetch_ids_feeding_extract) or _is_financial_intent_text(
            f"{step.description} {step.reasoning} {step.success_criteria}"
        )
        if not is_financial_fetch:
            continue
        search_deps = [
            steps_by_id[d]
            for d in step.depends_on
            if d in steps_by_id and steps_by_id[d].tool == "web_search"
        ]
        if not search_deps or not any(_is_financial_search_query(str(sd.args.get("query", ""))) for sd in search_deps):
            raise PlanValidationError(
                f"Step {step.id} (fetch_page) is intended to obtain financial figures, so it must depend on "
                "a web_search step whose query targets financial results/filings "
                "(e.g. '<company> quarterly results investor relations'), not a general market-positioning search."
            )


def validate_plan(raw: Any, max_steps: int = MAX_PLAN_STEPS) -> Plan:
    """Validate raw parsed JSON into a Plan object or raise PlanValidationError."""
    if not isinstance(raw, dict):
        raise PlanValidationError("Plan must be a JSON object.")

    goal = str(raw.get("goal", "")).strip()
    if not goal:
        raise PlanValidationError("Plan 'goal' must be a non-empty string.")

    raw_assumptions = raw.get("assumptions")
    if not isinstance(raw_assumptions, list):
        raise PlanValidationError("Plan 'assumptions' must be a list of strings.")
    assumptions = [str(a).strip() for a in raw_assumptions if str(a).strip()]

    raw_steps = raw.get("steps")
    if not isinstance(raw_steps, list):
        raise PlanValidationError("Plan 'steps' must be a list.")

    effective_max = max(MIN_PLAN_STEPS, min(int(max_steps), MAX_PLAN_STEPS))
    if not (MIN_PLAN_STEPS <= len(raw_steps) <= effective_max):
        raise PlanValidationError(f"Plan must contain between 4 and {effective_max} steps; got {len(raw_steps)}.")

    seen_ids: set[int] = set()
    tool_by_id: dict[int, str] = {}
    validated_steps = [
        _validate_step_item(idx, item, len(raw_steps), seen_ids, tool_by_id)
        for idx, item in enumerate(raw_steps)
    ]
    _validate_financial_fetch_dependencies(validated_steps)
    return Plan(goal=goal, assumptions=assumptions, steps=validated_steps)


def create_plan(goal: str, llm: GeminiClient, max_steps: int = MAX_PLAN_STEPS) -> Plan:
    """Generate and validate a step-by-step Plan, re-prompting once on validation errors."""
    if not isinstance(goal, str) or not goal.strip():
        raise PlanValidationError("Goal must be a non-empty string.")

    today = datetime.now(timezone.utc).date().isoformat()
    effective_max = max(MIN_PLAN_STEPS, min(int(max_steps), MAX_PLAN_STEPS))
    system = _PLANNER_SYSTEM_PROMPT.format(max_steps=effective_max, today=today)
    tools_block = get_tool_descriptions()

    base_prompt = (
        f"Today's Date: {today}\n"
        f"User Goal:\n{goal.strip()}\n\n"
        f"Available Tools:\n{tools_block}\n\n"
        "Generate the competitive-landscape research plan in JSON."
    )

    last_error: Exception | None = None
    last_raw: Any = None

    for attempt in range(2):
        if attempt == 0:
            prompt = base_prompt
        else:
            prev_text = (
                json.dumps(last_raw, ensure_ascii=False, indent=2)
                if isinstance(last_raw, (dict, list))
                else str(last_raw or "<invalid JSON>")
            )
            prompt = (
                f"{base_prompt}\n\n"
                f"Your previous plan was INVALID.\n"
                f"Validation error: {last_error}\n"
                f"Previous output:\n{prev_text}\n\n"
                "Fix the validation error and return a valid JSON plan."
            )

        try:
            last_raw = llm.generate_json(prompt=prompt, system=system, temperature=0.1)
            return validate_plan(last_raw, max_steps=effective_max)
        except (PlanValidationError, JSONRepairError) as exc:
            last_error = exc
            continue
        except LLMError:
            raise

    raise PlanValidationError(f"Planner failed to produce a valid plan after retry: {last_error}")
