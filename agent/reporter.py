"""Grounded final report synthesizer, data freshness checker, and JSON + Markdown writer."""

from __future__ import annotations

import calendar
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from agent.executor import ExecutionResult, parse_period_recency
from agent.llm import GeminiClient, LLMError
from agent.models import Plan


_MONTHS = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

_ISO_DATE_RE = re.compile(r"\b(20\d{2})[-/](0?[1-9]|1[0-2])[-/](0?[1-9]|[12]\d|3[01])\b")
_MONTH_DAY_YEAR_RE = re.compile(
    r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
    r"aug(?:ust)?|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
    r"\s+(\d{1,2}),?\s+(20\d{2})\b",
    re.IGNORECASE,
)
_DAY_MONTH_YEAR_RE = re.compile(
    r"\b(\d{1,2})\s+(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
    r"aug(?:ust)?|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
    r"\s+(20\d{2})\b",
    re.IGNORECASE,
)
_MONTH_YEAR_RE = re.compile(
    r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
    r"aug(?:ust)?|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
    r"[\s,]+(20\d{2})\b",
    re.IGNORECASE,
)
_URL_YEAR_MONTH_RE = re.compile(r"/(20\d{2})/(0[1-9]|1[0-2])(?:/|$)")
_YEAR_RE = re.compile(r"\b(20[1-3]\d)\b")

_REPORTER_SYSTEM_PROMPT = """You are an analytical competitive-intelligence writer.
Today's date is {today}.
Synthesize a competitive-landscape brief STRICTLY grounded in the provided tool outputs and source URLs.

STRICT GROUNDING RULES:
1. Do NOT invent facts, metrics, competitor names, or URLs not present in the provided tool outputs.
2. Every competitor claim, market signal, and strategic takeaway MUST include citations using ONLY exact URLs from the Allowed Source URLs list.
3. Prefer the most recent facts relative to today's date ({today}), and note any company renames/rebrands if found in the evidence.
4. ALWAYS include unit/currency and period (e.g. "INR crore, Q2 FY27") when citing any numeric figure; if unit or period is null/missing, explicitly write "unit unspecified" rather than a bare number.
5. If evidence is thin, incomplete, or a step failed (including failed figure extractions or skipped calculations), state that explicitly in limitations and confidence_note.
6. Return ONLY valid JSON matching the exact schema below.

Required JSON Schema:
{{
  "key_findings": {{
    "overview": "string (concise executive summary citing key sources)",
    "competitors": [
      {{
        "name": "string",
        "positioning": "string",
        "strengths": ["string"],
        "weaknesses": ["string"],
        "citations": ["https://..."]
      }}
    ],
    "market_signals": [
      {{
        "signal": "string",
        "citations": ["https://..."]
      }}
    ],
    "strategic_takeaways": [
      {{
        "takeaway": "string",
        "citations": ["https://..."]
      }}
    ]
  }},
  "limitations": ["string"],
  "confidence_note": {{
    "level": "high | medium | low",
    "rationale": "string"
  }}
}}"""


def _safe_date(year: int, month: int, day: int, max_date: date) -> date | None:
    try:
        candidate = date(year, month, day)
        return candidate if candidate <= max_date else None
    except ValueError:
        return None


def _extract_dates_from_text(text: str, max_date: date) -> list[tuple[date, str]]:
    """Extract (date_obj, display_str) pairs from text/URLs, bounded by max_date."""
    if not text:
        return []
    found: list[tuple[date, str]] = []

    p_dt, p_lbl = parse_period_recency(text, max_date=max_date)
    if p_dt and p_lbl:
        found.append((p_dt, p_lbl))

    for y, m, d in _ISO_DATE_RE.findall(text):
        dt = _safe_date(int(y), int(m), int(d), max_date)
        if dt:
            found.append((dt, dt.isoformat()))

    for m_str, d_str, y_str in _MONTH_DAY_YEAR_RE.findall(text):
        dt = _safe_date(int(y_str), _MONTHS[m_str.lower()], int(d_str), max_date)
        if dt:
            found.append((dt, dt.isoformat()))

    for d_str, m_str, y_str in _DAY_MONTH_YEAR_RE.findall(text):
        dt = _safe_date(int(y_str), _MONTHS[m_str.lower()], int(d_str), max_date)
        if dt:
            found.append((dt, dt.isoformat()))

    for m_str, y_str in _MONTH_YEAR_RE.findall(text):
        y_int, m_int = int(y_str), _MONTHS[m_str.lower()]
        dt = _safe_date(y_int, m_int, 1, max_date)
        if dt:
            found.append((dt, f"{y_int:04d}-{m_int:02d}"))

    for y_str, m_str in _URL_YEAR_MONTH_RE.findall(text):
        y_int, m_int = int(y_str), int(m_str)
        dt = _safe_date(y_int, m_int, 1, max_date)
        if dt:
            found.append((dt, f"{y_int:04d}-{m_int:02d}"))

    # Only fall back to standalone year mentions if no finer-grained date was extracted
    if not found:
        for y_str in _YEAR_RE.findall(text):
            y_int = int(y_str)
            if 2015 <= y_int <= max_date.year:
                dt = min(max_date, date(y_int, 12, 31))
                found.append((dt, str(y_int)))

    return found


def assess_data_freshness(
    exec_result: ExecutionResult,
    reference_date: date | None = None,
) -> dict[str, Any]:
    """Find the newest verifiable date across collected sources/documents and warn if > 12 months old."""
    ref_date = reference_date or datetime.now(timezone.utc).date()
    best_dt: date | None = None
    best_label: str | None = None
    best_url: str | None = None

    best_doc_dt: date | None = None
    best_doc_label: str | None = None
    best_doc_url: str | None = None

    candidates: list[tuple[str, str, bool]] = []
    for src in exec_result.collected_urls:
        url = str(src.get("url", ""))
        blob = " ".join([url, str(src.get("title", "")), str(src.get("snippet", ""))])
        candidates.append((url, blob, False))

    for out in exec_result.step_outputs.values():
        if not isinstance(out, dict) or not out.get("ok"):
            continue
        data = out.get("data")
        if isinstance(data, dict) and data.get("text"):
            doc_url = str(data.get("url", ""))
            doc_blob = " ".join([doc_url, str(data.get("title", "")), str(data["text"])[:4000]])
            candidates.append((doc_url, doc_blob, True))

    for url, blob, is_doc in candidates:
        for dt, label in _extract_dates_from_text(blob, ref_date):
            if best_dt is None or dt > best_dt:
                best_dt = dt
                best_label = label
                best_url = url or best_url
            if is_doc and (best_doc_dt is None or dt > best_doc_dt):
                best_doc_dt = dt
                best_doc_label = label
                best_doc_url = url or best_doc_url

    if best_dt is None:
        return {
            "reference_date": ref_date.isoformat(),
            "newest_source_date": None,
            "newest_source_url": None,
            "age_days": None,
            "is_stale": True,
            "warning": (
                "No publication or data dates could be extracted from collected sources; "
                "data freshness could not be verified."
            ),
        }

    age_days = (ref_date - best_dt).days
    doc_age_days = (ref_date - best_doc_dt).days if best_doc_dt is not None else None
    is_stale = age_days > 365 or (doc_age_days is not None and doc_age_days > 365)

    warnings: list[str] = []
    if age_days > 365:
        warnings.append(f"Newest verifiable source date ({best_label}) is {age_days} days old (> 12 months).")
    if doc_age_days is not None and doc_age_days > 365 and best_doc_label:
        warnings.append(
            f"Best available fetched document ({best_doc_label} at {best_doc_url}) is {doc_age_days} days old (> 12 months)."
        )

    return {
        "reference_date": ref_date.isoformat(),
        "newest_source_date": best_label,
        "newest_source_url": best_url,
        "newest_document_date": best_doc_label,
        "newest_document_url": best_doc_url,
        "age_days": age_days,
        "is_stale": is_stale,
        "warning": " ".join(warnings) if warnings else None,
    }


def _build_evidence_bundle(exec_result: ExecutionResult) -> tuple[list[dict[str, Any]], list[str]]:
    """Condense collected tool outputs and deduplicated source URLs for synthesis."""
    evidence_items: list[dict[str, Any]] = []
    allowed_urls: list[str] = [u["url"] for u in exec_result.collected_urls]

    for record in exec_result.records:
        if record.tool == "llm_synthesize":
            continue
        raw_out = exec_result.step_outputs.get(record.step_id, {})
        data = raw_out.get("data") if raw_out.get("ok") else None
        # Keep synthesis context compact by trimming duplicated source_text inside extract_figures
        if record.tool == "extract_figures" and isinstance(data, dict):
            data = {k: v for k, v in data.items() if k != "source_text"}
        evidence_items.append(
            {
                "step_id": record.step_id,
                "tool": record.tool,
                "status": record.status,
                "description": record.description,
                "data": data,
                "error": record.error,
            }
        )

    return evidence_items, allowed_urls


def synthesize_grounded_brief(
    plan: Plan,
    exec_result: ExecutionResult,
    llm: GeminiClient,
) -> dict[str, Any]:
    """Call Gemini to synthesize a grounded brief from collected tool outputs only."""
    today = datetime.now(timezone.utc).date().isoformat()
    evidence_items, allowed_urls = _build_evidence_bundle(exec_result)

    has_data = any(item.get("data") is not None for item in evidence_items)
    if not has_data:
        return {
            "key_findings": {
                "overview": (
                    "Insufficient evidence was gathered because all data-collection steps failed "
                    "or returned empty results. No competitive claims can be verified."
                ),
                "competitors": [],
                "market_signals": [],
                "strategic_takeaways": [],
            },
            "limitations": [
                "All upstream research tool steps failed; no external evidence was available for synthesis."
            ],
            "confidence_note": {
                "level": "low",
                "rationale": "Zero successful data-collection steps; findings cannot be grounded in sources.",
            },
        }

    system = _REPORTER_SYSTEM_PROMPT.format(today=today)
    prompt = (
        f"Today's Date: {today}\n"
        f"Goal: {plan.goal}\n"
        f"Assumptions: {json.dumps(plan.assumptions, ensure_ascii=False)}\n"
        f"Allowed Source URLs (cite ONLY from this list):\n{json.dumps(allowed_urls, ensure_ascii=False, indent=2)}\n\n"
        f"Collected Tool Outputs:\n{json.dumps(evidence_items, ensure_ascii=False)[:14000]}\n\n"
        "Synthesize the grounded competitive-landscape brief JSON."
    )

    try:
        parsed = llm.generate_json(prompt=prompt, system=system, temperature=0.1)
        if isinstance(parsed, dict) and "key_findings" in parsed:
            return parsed
    except LLMError as exc:
        return {
            "key_findings": {
                "overview": f"LLM synthesis failed ({exc}); partial tool evidence is preserved in execution summary.",
                "competitors": [],
                "market_signals": [],
                "strategic_takeaways": [],
            },
            "limitations": [f"Synthesis LLM error: {exc}"],
            "confidence_note": {
                "level": "low",
                "rationale": "Synthesis step failed; raw tool outputs remain available in execution_summary.",
            },
        }

    return {
        "key_findings": {
            "overview": "Synthesis returned unexpected structure; partial evidence preserved in sources.",
            "competitors": [],
            "market_signals": [],
            "strategic_takeaways": [],
        },
        "limitations": ["Synthesis response did not follow expected schema."],
        "confidence_note": {
            "level": "low",
            "rationale": "Fallback report generated due to malformed synthesis output.",
        },
    }


def collect_extracted_figures(exec_result: ExecutionResult) -> list[dict[str, Any]]:
    """Collect grounded extracted figures with explicit unit, period, and unit_unspecified flags."""
    collected: list[dict[str, Any]] = []
    for record in exec_result.records:
        if record.tool != "extract_figures" or record.status != "succeeded":
            continue
        raw_out = exec_result.step_outputs.get(record.step_id, {})
        data = raw_out.get("data") if raw_out.get("ok") else None
        if not isinstance(data, dict):
            continue
        src_urls = list(data.get("source_urls") or [])
        for fig in data.get("figures") or []:
            if not isinstance(fig, dict):
                continue
            unit = fig.get("unit")
            period = fig.get("period")
            is_unspecified = bool(fig.get("unit_unspecified")) or unit is None or period is None
            unit_disp = str(unit) if unit else "unit unspecified"
            period_disp = str(period) if period else "period unspecified"
            formatted = f"{fig.get('value')} {unit_disp} ({period_disp})"
            collected.append(
                {
                    "step_id": record.step_id,
                    "name": fig.get("name"),
                    "value": fig.get("value"),
                    "unit": unit,
                    "period": period,
                    "unit_unspecified": is_unspecified,
                    "formatted": formatted,
                    "quote": fig.get("quote"),
                    "source_urls": src_urls,
                }
            )
    return collected


def build_report_payload(
    plan: Plan,
    exec_result: ExecutionResult,
    run_id: str,
    llm: GeminiClient | None = None,
) -> dict[str, Any]:
    """Assemble the full structured report dictionary containing all required sections."""
    synthesis = exec_result.synthesis_data
    if synthesis is None and llm is not None:
        synthesis = synthesize_grounded_brief(plan, exec_result, llm)
    if synthesis is None:
        synthesis = {
            "key_findings": {
                "overview": "No synthesis data generated.",
                "competitors": [],
                "market_signals": [],
                "strategic_takeaways": [],
            },
            "limitations": [],
            "confidence_note": {"level": "low", "rationale": "No synthesis output available."},
        }

    data_freshness = assess_data_freshness(exec_result)

    execution_summary = [
        {
            "step_id": r.step_id,
            "description": r.description,
            "tool": r.tool,
            "status": r.status,
            "attempts": r.attempts,
            "duration_s": r.duration_s,
            "what_happened": r.result_summary,
            "error": r.error,
        }
        for r in exec_result.records
    ]

    failures_and_recoveries: list[dict[str, Any]] = []
    for r in exec_result.records:
        if r.recoveries or r.status in ("failed", "skipped"):
            failures_and_recoveries.append(
                {
                    "step_id": r.step_id,
                    "tool": r.tool,
                    "final_status": r.status,
                    "attempts": r.attempts,
                    "recoveries": list(r.recoveries),
                    "error": r.error,
                }
            )
    if exec_result.aborted_reason:
        failures_and_recoveries.append(
            {
                "step_id": None,
                "tool": "executor",
                "final_status": "aborted",
                "attempts": exec_result.total_tool_calls,
                "recoveries": [],
                "error": exec_result.aborted_reason,
            }
        )

    limitations = list(synthesis.get("limitations") or [])
    extracted_figures = collect_extracted_figures(exec_result)
    for fig in extracted_figures:
        if fig.get("unit_unspecified"):
            limitations.append(
                f"Figure '{fig.get('name')}' ({fig.get('formatted')}) flagged as 'unit unspecified' "
                "because unit/currency or period was missing in the quoted snippet."
            )

    failed_steps = [r for r in exec_result.records if r.status in ("failed", "skipped")]
    if failed_steps:
        limitations.append(
            f"{len(failed_steps)} step(s) did not complete cleanly: "
            + ", ".join(f"Step {r.step_id} ({r.status})" for r in failed_steps)
        )
    if len(exec_result.collected_urls) < 3:
        limitations.append(f"Limited source breadth ({len(exec_result.collected_urls)} unique URLs collected).")
    if data_freshness.get("warning"):
        limitations.append(str(data_freshness["warning"]))

    llm_model_used = getattr(llm, "last_model_used", None) or getattr(llm, "model", None)
    llm_models_used = list(getattr(llm, "models_used", []) or ([] if not llm_model_used else [llm_model_used]))
    llm_fallbacks = list(getattr(llm, "fallback_events", []) or [])
    llm_calls = int(getattr(llm, "real_call_count", getattr(llm, "call_count", 0)) or 0)
    llm_cache_hits = int(getattr(llm, "cache_hits", 0) or 0)
    llm_call_budget = getattr(llm, "max_llm_calls", None)

    return {
        "run_id": run_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "goal": plan.goal,
        "llm_model_used": llm_model_used,
        "llm_models_used": llm_models_used,
        "llm_fallbacks": llm_fallbacks,
        "data_freshness": data_freshness,
        "assumptions": list(plan.assumptions),
        "plan": plan.to_dict(),
        "execution_summary": execution_summary,
        "extracted_figures": extracted_figures,
        "key_findings": synthesis.get("key_findings", {}),
        "sources": list(exec_result.collected_urls),
        "failures_and_recoveries": failures_and_recoveries,
        "limitations": limitations,
        "confidence_note": synthesis.get(
            "confidence_note",
            {"level": "medium", "rationale": "Based on available live web search and fetched pages."},
        ),
        "metrics": {
            "total_tool_calls": exec_result.total_tool_calls,
            "llm_calls": llm_calls,
            "llm_cache_hits": llm_cache_hits,
            "llm_call_budget": llm_call_budget,
            "steps_total": len(exec_result.records),
            "steps_succeeded": sum(1 for r in exec_result.records if r.status == "succeeded"),
            "steps_failed": sum(1 for r in exec_result.records if r.status == "failed"),
            "steps_skipped": sum(1 for r in exec_result.records if r.status == "skipped"),
            "sources_count": len(exec_result.collected_urls),
        },
    }


def render_markdown_report(report: dict[str, Any]) -> str:
    """Render the structured report dictionary into a clean Markdown brief."""
    lines: list[str] = []
    lines.append("# Competitive-Landscape Brief")
    lines.append("")
    lines.append(f"- **Goal:** {report.get('goal', '')}")
    lines.append(f"- **Run ID:** `{report.get('run_id', '')}`")
    lines.append(f"- **Generated At:** {report.get('generated_at', '')}")
    if report.get("llm_model_used"):
        lines.append(f"- **LLM Model Used:** `{report['llm_model_used']}`")
    metrics = report.get("metrics") or {}
    if "llm_calls" in metrics:
        lines.append(
            f"- **LLM Calls:** {metrics['llm_calls']} real call(s) "
            f"(cache hits: {metrics.get('llm_cache_hits', 0)})"
        )
    if report.get("llm_fallbacks"):
        fb_desc = "; ".join(
            f"{fb.get('from_model')} -> {fb.get('to_model')} ({fb.get('reason')})"
            for fb in report["llm_fallbacks"]
        )
        lines.append(f"- **LLM Fallbacks:** {fb_desc}")
    lines.append("")

    # Data Freshness
    freshness = report.get("data_freshness") or {}
    if freshness:
        lines.append("## Data Freshness")
        lines.append(f"- **Reference Date:** {freshness.get('reference_date', '')}")
        lines.append(f"- **Newest Source Date:** {freshness.get('newest_source_date') or 'Unknown'}")
        if freshness.get("newest_source_url"):
            lines.append(f"- **Newest Source URL:** {freshness['newest_source_url']}")
        if freshness.get("warning"):
            lines.append(f"- **Freshness Warning:** {freshness['warning']}")
        lines.append("")

    # Assumptions
    lines.append("## Assumptions")
    assumptions = report.get("assumptions") or []
    if assumptions:
        for a in assumptions:
            lines.append(f"- {a}")
    else:
        lines.append("- None explicitly required.")
    lines.append("")

    # Plan
    lines.append("## Plan")
    plan_steps = (report.get("plan") or {}).get("steps") or []
    for s in plan_steps:
        deps = f" *(depends on: {s['depends_on']})*" if s.get("depends_on") else ""
        lines.append(f"{s['id']}. **{s['tool']}**{deps} — {s['description']}")
        if s.get("reasoning"):
            lines.append(f"   - *Reasoning:* {s['reasoning']}")
    lines.append("")

    # Execution Summary
    lines.append("## Execution Log Summary")
    lines.append("| Step | Tool | Status | Attempts | Duration (s) | What Happened |")
    lines.append("| --- | --- | --- | --- | --- | --- |")
    for item in report.get("execution_summary") or []:
        what = str(item.get("what_happened", "")).replace("|", "\\|")
        lines.append(
            f"| {item['step_id']} | `{item['tool']}` | {item['status']} | "
            f"{item['attempts']} | {item['duration_s']:.2f} | {what} |"
        )
    lines.append("")

    # Key Findings
    kf = report.get("key_findings") or {}
    lines.append("## Key Findings")
    if kf.get("overview"):
        lines.append("### Overview")
        lines.append(str(kf["overview"]))
        lines.append("")

    extracted_figures = report.get("extracted_figures") or []
    if extracted_figures:
        lines.append("### Extracted Figures")
        lines.append("| Metric | Value (with Unit & Period) | Status | Source Quote |")
        lines.append("| --- | --- | --- | --- |")
        for fig in extracted_figures:
            flag = "unit unspecified" if fig.get("unit_unspecified") else "grounded"
            quote = str(fig.get("quote", "")).replace("|", "\\|")
            lines.append(
                f"| {fig.get('name', '')} | {fig.get('formatted', '')} | {flag} | \"{quote}\" |"
            )
        lines.append("")

    competitors = kf.get("competitors") or []
    lines.append("### Competitors & Positioning")
    if competitors:
        for comp in competitors:
            lines.append(f"#### {comp.get('name', 'Unnamed Competitor')}")
            if comp.get("positioning"):
                lines.append(f"- **Positioning:** {comp['positioning']}")
            if comp.get("strengths"):
                lines.append("- **Strengths:** " + "; ".join(str(x) for x in comp["strengths"]))
            if comp.get("weaknesses"):
                lines.append("- **Weaknesses:** " + "; ".join(str(x) for x in comp["weaknesses"]))
            if comp.get("citations"):
                lines.append("- **Sources:** " + ", ".join(str(u) for u in comp["citations"]))
            lines.append("")
    else:
        lines.append("- No structured competitor profiles could be verified from available sources.")
        lines.append("")

    signals = kf.get("market_signals") or []
    lines.append("### Market Signals")
    if signals:
        for sig in signals:
            cites = ", ".join(sig.get("citations") or [])
            lines.append(f"- {sig.get('signal', '')}" + (f" *(Sources: {cites})*" if cites else ""))
    else:
        lines.append("- No verified market signals extracted.")
    lines.append("")

    takeaways = kf.get("strategic_takeaways") or []
    if takeaways:
        lines.append("### Strategic Takeaways")
        for tk in takeaways:
            cites = ", ".join(tk.get("citations") or [])
            lines.append(f"- {tk.get('takeaway', '')}" + (f" *(Sources: {cites})*" if cites else ""))
        lines.append("")

    # Failures & Recoveries
    lines.append("## Failures & Recoveries")
    f_and_r = report.get("failures_and_recoveries") or []
    if f_and_r:
        for entry in f_and_r:
            lines.append(
                f"- **Step {entry.get('step_id')} (`{entry.get('tool')}`)** -> `{entry.get('final_status')}` "
                f"(attempts={entry.get('attempts')})"
            )
            for rec in entry.get("recoveries") or []:
                lines.append(f"  - Recovery: {rec}")
            if entry.get("error"):
                lines.append(f"  - Error: {entry['error']}")
    else:
        lines.append("- All steps succeeded on initial execution without failures.")
    lines.append("")

    # Sources
    lines.append("## Sources")
    sources = report.get("sources") or []
    if sources:
        for idx, src in enumerate(sources, start=1):
            title = src.get("title") or src.get("url")
            lines.append(f"{idx}. [{title}]({src['url']}) *(found in step {src.get('step_id', '?')})*")
    else:
        lines.append("- No sources collected.")
    lines.append("")

    # Limitations & Confidence
    lines.append("## Limitations")
    limitations = report.get("limitations") or []
    if limitations:
        for lim in limitations:
            lines.append(f"- {lim}")
    else:
        lines.append("- None noted.")
    lines.append("")

    conf = report.get("confidence_note") or {}
    lines.append("## Confidence Note")
    lines.append(f"- **Confidence Level:** {str(conf.get('level', 'medium')).upper()}")
    lines.append(f"- **Rationale:** {conf.get('rationale', '')}")
    lines.append("")

    return "\n".join(lines)


def write_reports(
    out_dir: str | Path,
    report: dict[str, Any],
) -> tuple[Path, Path]:
    """Write report.json and report.md into out_dir and return their paths."""
    target = Path(out_dir)
    target.mkdir(parents=True, exist_ok=True)
    json_path = target / "report.json"
    md_path = target / "report.md"

    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(render_markdown_report(report), encoding="utf-8")
    return json_path, md_path
