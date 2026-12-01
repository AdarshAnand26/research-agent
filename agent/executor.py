"""Plan executor with dependency ordering, grounded extraction/calculation, and 4-stage recovery."""

from __future__ import annotations

import ast
import json
import re
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Callable
from urllib.parse import urlparse

from agent.llm import GeminiClient, LLMError
from agent.models import Plan, Step, StepRecord
from agent.tools import call_tool
from agent.trace import RunTracer


_TEMPLATE_URL_RE = re.compile(r"\{\{\s*step_(\d+)\.(?:urls|results)\[(\d+)\](?:\.url)?\s*\}\}")
_ANY_PLACEHOLDER_RE = re.compile(r"\{\{.*?\}\}|<[^>]+>")

DEFAULT_SOURCE_DOMAIN_CONFIG: dict[str, tuple[str, ...]] = {
    "exchange_ir_domains": (
        "nseindia.com",
        "bseindia.com",
        "sec.gov",
        "screener.in",
        "trendlyne.com",
    ),
    "investor_cdn_domains": (
        "cloudfront.net",
        "amazonaws.com",
        "storage.googleapis.com",
        "azureedge.net",
    ),
    "news_financial_domains": (
        "reuters.com",
        "bloomberg.com",
        "ft.com",
        "wsj.com",
        "cnbc.com",
        "economictimes.indiatimes.com",
        "indiatimes.com",
        "livemint.com",
        "moneycontrol.com",
        "business-standard.com",
        "financialexpress.com",
        "thehindubusinessline.com",
        "techcrunch.com",
        "forbes.com",
        "fortune.com",
        "spglobal.com",
        "inc42.com",
        "entrackr.com",
        "yourstory.com",
        "barrons.com",
        "finance.yahoo.com",
    ),
    "low_priority_domains": (
        "marketing91.com",
        "semrush.com",
        "similarweb.com",
        "apistemic.com",
        "cbinsights.com",
        "tracxn.com",
        "pitchbook.com",
        "owler.com",
        "crunchbase.com",
        "scribd.com",
        "slideshare.net",
        "medium.com",
        "quora.com",
        "reddit.com",
        "wikipedia.org",
        "balancedscorecardexamples.com",
        "g2.com",
        "capterra.com",
    ),
    "company_domains": (),
}

_GOAL_STOPWORDS = frozenset(
    {
        "produce",
        "competitive",
        "landscape",
        "brief",
        "company",
        "market",
        "about",
        "report",
        "analysis",
        "overview",
        "competitors",
        "financial",
        "share",
        "india",
    }
)


def _host_matches_domain(host: str, domain: str) -> bool:
    d = domain.lower().lstrip(".")
    return host == d or host.endswith("." + d)


_FISCAL_QUARTER_RE = re.compile(r"\bQ([1-4])\s*[-_ ]?FY\s*['\"]?(\d{2,4})\b", re.IGNORECASE)
_FISCAL_YEAR_RE = re.compile(r"\bFY\s*['\"]?(\d{2,4})\b", re.IGNORECASE)
_PERIOD_ISO_DATE_RE = re.compile(r"\b(20\d{2})[-/](0?[1-9]|1[0-2])[-/](0?[1-9]|[12]\d|3[01])\b")
_PERIOD_URL_YM_RE = re.compile(r"/(20\d{2})/(0[1-9]|1[0-2])(?:/|$)")
_PERIOD_MONTH_YEAR_RE = re.compile(
    r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
    r"aug(?:ust)?|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
    r"[\s,_-]+(20\d{2})\b",
    re.IGNORECASE,
)
_PERIOD_YEAR_RE = re.compile(r"\b(20[1-3]\d)\b")
_PERIOD_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}


def _normalize_fy_year(fy_raw: str) -> int:
    y = int(fy_raw)
    return 2000 + y if y < 100 else y


def parse_period_recency(text: str, max_date: date | None = None) -> tuple[date | None, str | None]:
    """Parse the newest fiscal period or calendar date hint from a URL or title."""
    if not text:
        return None, None

    candidates: list[tuple[date, str]] = []

    for q_str, fy_str in _FISCAL_QUARTER_RE.findall(text):
        q = int(q_str)
        fy = _normalize_fy_year(fy_str)
        fy_short = str(fy)[-2:]
        # Map Indian/standard FY quarters monotonically: Q1->Jun(fy-1), Q2->Sep(fy-1), Q3->Dec(fy-1), Q4->Mar(fy)
        q_dates = {
            1: date(fy - 1, 6, 30),
            2: date(fy - 1, 9, 30),
            3: date(fy - 1, 12, 31),
            4: date(fy, 3, 31),
        }
        candidates.append((q_dates[q], f"Q{q} FY{fy_short}"))

    text_no_q = _FISCAL_QUARTER_RE.sub(" ", text)
    for fy_str in _FISCAL_YEAR_RE.findall(text_no_q):
        fy = _normalize_fy_year(fy_str)
        candidates.append((date(fy, 3, 31), f"FY{fy}"))

    for y_str, m_str, d_str in _PERIOD_ISO_DATE_RE.findall(text):
        try:
            dt = date(int(y_str), int(m_str), int(d_str))
            candidates.append((dt, dt.isoformat()))
        except ValueError:
            pass

    for y_str, m_str in _PERIOD_URL_YM_RE.findall(text):
        try:
            dt = date(int(y_str), int(m_str), 1)
            candidates.append((dt, f"{int(y_str):04d}-{int(m_str):02d}"))
        except ValueError:
            pass

    for m_str, y_str in _PERIOD_MONTH_YEAR_RE.findall(text):
        try:
            dt = date(int(y_str), _PERIOD_MONTHS[m_str.lower()], 1)
            candidates.append((dt, f"{int(y_str):04d}-{dt.month:02d}"))
        except (ValueError, KeyError):
            pass

    if not candidates:
        for y_str in _PERIOD_YEAR_RE.findall(text):
            y_int = int(y_str)
            if 2015 <= y_int <= 2035:
                candidates.append((date(y_int, 12, 31), str(y_int)))

    if max_date is not None:
        candidates = [(dt, lbl) for dt, lbl in candidates if dt <= max_date]
    if not candidates:
        return None, None

    best_dt, best_lbl = max(candidates, key=lambda item: item[0])
    return best_dt, best_lbl


def rank_search_urls(
    results: list[dict[str, Any]],
    goal: str = "",
    domain_config: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Score and rank search result URLs from highest authority (official/IR/exchange) to lowest (SEO/blogs)."""
    cfg = {**DEFAULT_SOURCE_DOMAIN_CONFIG, **(domain_config or {})}
    exchange_domains = tuple(str(d).lower() for d in cfg.get("exchange_ir_domains", ()))
    cdn_domains = tuple(str(d).lower() for d in cfg.get("investor_cdn_domains", ()))
    news_domains = tuple(str(d).lower() for d in cfg.get("news_financial_domains", ()))
    low_domains = tuple(str(d).lower() for d in cfg.get("low_priority_domains", ()))
    company_domains = tuple(str(d).lower() for d in cfg.get("company_domains", ()))

    company_tokens = [
        tok for tok in re.findall(r"[a-z0-9]{3,}", goal.lower()) if tok not in _GOAL_STOPWORDS
    ]

    ranked: list[dict[str, Any]] = []
    for idx, item in enumerate(results):
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or item.get("href") or "").strip()
        if not url:
            continue
        parsed = urlparse(url)
        host = (parsed.netloc or "").lower().split(":")[0]
        if host.startswith("www."):
            host = host[4:]
        path = (parsed.path or "").lower()
        title = str(item.get("title", "")).strip()
        snippet = str(item.get("snippet") or item.get("body") or "").strip()
        text_blob = f"{title} {snippet} {path}".lower()

        is_pdf = path.endswith(".pdf")
        has_ir_hint = (
            host.startswith(("ir.", "investor.", "investors."))
            or "/investor" in path
            or "annual-report" in path
            or "quarterly" in path
            or "financial-results" in path
        )
        matches_company_domain = any(_host_matches_domain(host, d) for d in company_domains) or any(
            host == f"{tok}.com"
            or host == f"{tok}.in"
            or host.startswith(f"ir.{tok}.")
            or host.startswith(f"investor.{tok}.")
            or host.startswith(f"investors.{tok}.")
            for tok in company_tokens
        )

        if any(_host_matches_domain(host, d) for d in exchange_domains):
            base_score = 100.0
            reason = "official exchange/regulatory domain"
        elif matches_company_domain or has_ir_hint:
            base_score = 95.0
            reason = "official company / investor-relations domain"
        elif is_pdf and (
            any(_host_matches_domain(host, d) for d in cdn_domains)
            or any(k in text_blob for k in ("investor", "annual", "quarter", "financial", "results", "filing"))
        ):
            base_score = 90.0
            reason = "investor/financial PDF source"
        elif any(_host_matches_domain(host, d) for d in news_domains):
            base_score = 60.0
            reason = "established news/financial publication"
        elif any(_host_matches_domain(host, d) for d in low_domains) or "/blog/" in path:
            base_score = 10.0
            reason = "aggregator/blog/SEO site"
        else:
            base_score = 30.0
            reason = "general web source"

        fin_keywords = ("revenue", "quarter", "annual report", "financial", "results", "ebitda", "filing")
        kw_hits = sum(1 for kw in fin_keywords if kw in text_blob)
        kw_bonus = min(0.8, kw_hits * 0.1) + (0.1 if is_pdf and base_score < 90.0 else 0.0)

        # Recency tie-breaker parsed from URL and title (0.0 .. 4.0, so newer periods win within any tier)
        period_dt, period_label = parse_period_recency(f"{url} {title}")
        recency_bonus = 0.0
        if period_dt is not None:
            days_since_epoch = max(0, (period_dt - date(2020, 1, 1)).days)
            recency_bonus = min(4.0, (days_since_epoch / 3000.0) * 4.0)

        score = round(base_score + kw_bonus + recency_bonus - idx * 0.001, 3)

        ranked.append(
            {
                "url": url,
                "title": title,
                "snippet": snippet,
                "score": score,
                "reason": reason,
                "period": period_label,
                "period_date": period_dt.isoformat() if period_dt else None,
            }
        )

    ranked.sort(key=lambda r: r["score"], reverse=True)
    return ranked


@dataclass
class ExecutionResult:
    """Complete output of executing a Plan."""

    plan: Plan
    records: list[StepRecord] = field(default_factory=list)
    step_outputs: dict[int, dict[str, Any]] = field(default_factory=dict)
    collected_urls: list[dict[str, str]] = field(default_factory=list)
    total_tool_calls: int = 0
    aborted_reason: str | None = None
    synthesis_data: dict[str, Any] | None = None


def number_appears_in_text(value: float | int, raw_number: str | None, text: str) -> bool:
    """Return True if a numeric value (or its raw representation) appears verbatim in text."""
    if not text:
        return False

    norm_text = re.sub(r"\s+", " ", text)
    compact_text = norm_text.replace(",", "")

    candidates: list[str] = []
    if raw_number is not None:
        raw_clean = str(raw_number).strip().lstrip("$€£₹").rstrip("%")
        if raw_clean:
            candidates.append(raw_clean)
            candidates.append(raw_clean.replace(",", ""))

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        fval = float(value)
        if fval.is_integer():
            ival = int(fval)
            candidates.extend([str(ival), f"{ival:,}", f"{ival}.0"])
        else:
            s_val = f"{fval:g}"
            candidates.extend([str(value), s_val, s_val.rstrip("0").rstrip(".")])
            # Also try comma-grouped integer part if >= 1000
            int_part, _, dec_part = str(value).partition(".")
            if int_part.lstrip("-").isdigit() and len(int_part.lstrip("-")) >= 4:
                candidates.append(f"{int(int_part):,}.{dec_part}" if dec_part else f"{int(int_part):,}")

    seen: set[str] = set()
    for cand in candidates:
        c = cand.strip()
        if not c or c in seen:
            continue
        seen.add(c)
        pattern = rf"(?<!\d){re.escape(c)}(?!\d)"
        if re.search(pattern, norm_text) or re.search(pattern, compact_text):
            return True
    return False


def validate_expression_grounded(expression: str, source_text: str) -> tuple[bool, list[str]]:
    """Validate that every numeric literal in an arithmetic expression appears in source_text."""
    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except SyntaxError as exc:
        return False, [f"syntax error: {exc}"]

    ungrounded: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and not isinstance(node.value, bool) and isinstance(node.value, (int, float)):
            if not number_appears_in_text(node.value, None, source_text):
                ungrounded.append(str(node.value))
    return len(ungrounded) == 0, ungrounded


def _topological_order(steps: list[Step]) -> list[Step]:
    """Order steps respecting depends_on (preserving plan order when ties occur)."""
    by_id = {s.id: s for s in steps}
    remaining = list(steps)
    done: set[int] = set()
    ordered: list[Step] = []

    while remaining:
        progressed = False
        for step in list(remaining):
            if all(dep in done or dep not in by_id for dep in step.depends_on):
                ordered.append(step)
                done.add(step.id)
                remaining.remove(step)
                progressed = True
                break
        if not progressed:
            ordered.extend(remaining)
            break
    return ordered


def _summarize_tool_output(tool: str, result: dict[str, Any]) -> str:
    """Create a concise human-readable summary of a tool result."""
    if not result.get("ok"):
        return f"FAILED: {result.get('error', 'unknown error')}"
    data = result.get("data")
    if tool == "web_search" and isinstance(data, list):
        titles = [item.get("title", "")[:40] for item in data[:2] if isinstance(item, dict)]
        return f"{len(data)} search results ({'; '.join(titles)})"
    if tool == "fetch_page" and isinstance(data, dict):
        return f"Fetched {data.get('char_count', len(data.get('text', '')))} chars from {data.get('url', '')}"
    if tool == "extract_figures" and isinstance(data, dict):
        figs = data.get("figures") or []
        parts = []
        for f in figs[:4]:
            unit_lbl = f.get("unit") or "unit unspecified"
            period_lbl = f.get("period") or "period unspecified"
            parts.append(f"{f.get('name')}={f.get('value')} [{unit_lbl}, {period_lbl}]")
        return f"Extracted {len(figs)} grounded figure(s): {', '.join(parts)}"
    if tool == "calculate" and isinstance(data, dict):
        return f"{data.get('expression')} = {data.get('result')}"
    if tool == "llm_synthesize":
        return "Synthesized grounded competitive-landscape brief"
    return "Completed"


def _extract_urls_from_result(tool: str, result: dict[str, Any], step_id: int) -> list[dict[str, str]]:
    """Extract normalized source metadata from successful search or fetch outputs."""
    if not result.get("ok"):
        return []
    data = result.get("data")
    found: list[dict[str, str]] = []
    if tool == "web_search" and isinstance(data, list):
        for item in data:
            if isinstance(item, dict) and item.get("url"):
                found.append(
                    {
                        "url": str(item["url"]),
                        "title": str(item.get("title", "")),
                        "snippet": str(item.get("snippet", "")),
                        "step_id": str(step_id),
                    }
                )
    elif tool == "fetch_page" and isinstance(data, dict) and data.get("url"):
        found.append(
            {
                "url": str(data["url"]),
                "title": str(data.get("title", "")),
                "snippet": str(data.get("text", ""))[:240],
                "step_id": str(step_id),
            }
        )
    return found


class PlanExecutor:
    """Executes a validated Plan with argument resolution, grounded math, and 4-stage self-correction."""

    def __init__(
        self,
        llm: GeminiClient,
        tracer: RunTracer | None = None,
        max_tool_calls: int = 25,
        max_retries_per_step: int = 3,
        wall_clock_timeout_s: float = 300.0,
        retry_backoff_base_s: float = 1.0,
        use_cache: bool = True,
        enable_llm_judge: bool = True,
        domain_config: dict[str, Any] | None = None,
    ) -> None:
        self.llm = llm
        self.tracer = tracer
        self.max_tool_calls = max(1, int(max_tool_calls))
        self.max_retries_per_step = max(0, int(max_retries_per_step))
        self.wall_clock_timeout_s = max(1.0, float(wall_clock_timeout_s))
        self.retry_backoff_base_s = max(0.0, float(retry_backoff_base_s))
        self.use_cache = use_cache
        self.enable_llm_judge = enable_llm_judge
        self.domain_config = domain_config

    def _time_remaining(self, start_ts: float) -> float:
        return self.wall_clock_timeout_s - (time.monotonic() - start_ts)

    def _dispatch_tool(
        self,
        tool_name: str,
        args: dict[str, Any],
        exec_state: ExecutionResult,
        start_ts: float,
    ) -> dict[str, Any]:
        """Enforce global limits and invoke a tool safely."""
        if exec_state.total_tool_calls >= self.max_tool_calls:
            exec_state.aborted_reason = f"Global max_tool_calls limit ({self.max_tool_calls}) reached."
            return {
                "ok": False,
                "data": None,
                "error": exec_state.aborted_reason,
                "retryable": False,
            }
        if self._time_remaining(start_ts) <= 0:
            exec_state.aborted_reason = f"Wall-clock timeout ({self.wall_clock_timeout_s}s) exceeded."
            return {
                "ok": False,
                "data": None,
                "error": exec_state.aborted_reason,
                "retryable": False,
            }

        exec_state.total_tool_calls += 1
        call_args = dict(args)
        if tool_name in ("web_search", "fetch_page"):
            call_args["use_cache"] = self.use_cache
        return call_tool(tool_name, call_args)

    def _gather_source_text_for_step(
        self,
        step: Step,
        step_outputs: dict[int, dict[str, Any]],
    ) -> tuple[str, list[str], int | None]:
        """Collect text and source URLs from the step referenced by source_step or depends_on."""
        candidate_ids: list[int] = []
        raw_src = step.args.get("source_step")
        if isinstance(raw_src, int) and not isinstance(raw_src, bool):
            candidate_ids.append(raw_src)
        for dep in step.depends_on:
            if dep not in candidate_ids:
                candidate_ids.append(dep)

        texts: list[str] = []
        urls: list[str] = []
        primary_src_id: int | None = None

        for cid in candidate_ids:
            out = step_outputs.get(cid, {})
            if not out.get("ok"):
                continue
            data = out.get("data")
            if isinstance(data, dict) and data.get("text"):
                if primary_src_id is None:
                    primary_src_id = cid
                texts.append(str(data["text"]))
                if data.get("url"):
                    urls.append(str(data["url"]))
            elif isinstance(data, list):
                if primary_src_id is None:
                    primary_src_id = cid
                for item in data:
                    if isinstance(item, dict):
                        snippet = f"{item.get('title', '')}: {item.get('snippet', '')}".strip(": ")
                        if snippet:
                            texts.append(snippet)
                        if item.get("url"):
                            urls.append(str(item["url"]))

        return "\n".join(texts).strip(), urls, primary_src_id

    def _normalize_optional_meta(self, val: Any) -> str | None:
        """Normalize unit/currency or period strings, returning None if absent or unspecified."""
        if val is None:
            return None
        text = str(val).strip()
        if not text or text.lower() in {"null", "none", "n/a", "na", "unknown", "unspecified", "unit unspecified"}:
            return None
        return text

    def _verify_extracted_figures(
        self,
        raw_figures: Any,
        source_text: str,
    ) -> tuple[list[dict[str, Any]], list[str]]:
        """Verify that every extracted figure's quote and number appear verbatim in source_text."""
        norm_source = re.sub(r"\s+", " ", source_text)
        verified_figures: list[dict[str, Any]] = []
        rejected: list[str] = []

        if isinstance(raw_figures, list):
            for fig in raw_figures:
                if not isinstance(fig, dict):
                    continue
                name = str(fig.get("name", "")).strip()
                quote = re.sub(r"\s+", " ", str(fig.get("quote", "")).strip())
                raw_num = str(fig.get("raw_number", "")).strip() or None
                val = fig.get("value")
                if not name or not quote or isinstance(val, bool) or not isinstance(val, (int, float)):
                    rejected.append(name or "<unnamed>")
                    continue
                if quote not in norm_source:
                    rejected.append(f"{name} (quote not verbatim in source text)")
                    continue
                if not number_appears_in_text(val, raw_num, quote) or not number_appears_in_text(val, raw_num, source_text):
                    rejected.append(f"{name}={val} (number not found in quote/source)")
                    continue
                unit = self._normalize_optional_meta(fig.get("unit"))
                period = self._normalize_optional_meta(fig.get("period"))
                verified_figures.append(
                    {
                        "name": name,
                        "value": val,
                        "raw_number": raw_num or str(val),
                        "unit": unit,
                        "period": period,
                        "unit_unspecified": (unit is None or period is None),
                        "quote": quote,
                    }
                )
        return verified_figures, rejected

    def _extract_and_verify_from_text(
        self,
        step: Step,
        source_text: str,
        targets: list[str],
    ) -> tuple[list[dict[str, Any]], list[str], list[str], str | None]:
        """Run LLM extraction on source_text and verify verbatim grounding."""
        prompt = (
            "Extract ONLY numbers explicitly present in the Source Text below.\n"
            "STRICT RULES:\n"
            "1. NEVER invent, estimate, or pull numbers from memory.\n"
            "2. For every extracted figure, provide 'quote': the EXACT verbatim substring from Source Text containing that number.\n"
            "3. Include 'unit' (currency/unit, e.g. 'INR crore', 'USD million', '%') and 'period' (e.g. 'Q2 FY27', 'FY26'). "
            "If currency/unit or period is NOT stated in the quoted snippet, set that field to null (never guess).\n"
            "4. If a requested target is NOT present in Source Text, put its name in 'missing' and omit it from 'figures'.\n\n"
            f"Requested Targets: {json.dumps(targets, ensure_ascii=False)}\n"
            f"Step Description: {step.description}\n"
            f"Source Text:\n{source_text[:8000]}\n\n"
            'Return ONLY JSON: {"figures": [{"name": "string", "value": 0.0, "raw_number": "string", '
            '"unit": "string or null", "period": "string or null", "quote": "exact quote"}], "missing": ["string"]}'
        )
        try:
            extracted = self.llm.generate_json(prompt=prompt, temperature=0.0)
        except LLMError as exc:
            return [], list(targets), [], f"extract_figures LLM call failed: {exc}"

        raw_figures = extracted.get("figures") if isinstance(extracted, dict) else None
        missing = [str(m) for m in (extracted.get("missing") or [])] if isinstance(extracted, dict) else list(targets)
        verified_figures, rejected = self._verify_extracted_figures(raw_figures, source_text)

        if not verified_figures or missing or rejected:
            reasons: list[str] = []
            if missing:
                reasons.append(f"missing targets: {missing}")
            if rejected:
                reasons.append(f"ungrounded figures rejected: {rejected}")
            if not verified_figures and not reasons:
                reasons.append("no figures found in fetched source text")
            return verified_figures, missing, rejected, "Figure extraction incomplete/ungrounded (" + "; ".join(reasons) + ")"

        return verified_figures, [], [], None

    def _ranked_search_candidates_for_extract(
        self,
        step: Step,
        src_step_id: int | None,
        exec_state: ExecutionResult,
    ) -> list[dict[str, Any]]:
        """Find and rank search URLs from the same search step that produced the fetched source."""
        steps_by_id = {s.id: s for s in exec_state.plan.steps}
        search_step_ids: list[int] = []

        if src_step_id is not None and src_step_id in steps_by_id:
            src_step = steps_by_id[src_step_id]
            if src_step.tool == "web_search":
                search_step_ids.append(src_step_id)
            else:
                for dep in src_step.depends_on:
                    if dep in steps_by_id and steps_by_id[dep].tool == "web_search":
                        search_step_ids.append(dep)

        for dep in step.depends_on:
            if dep in steps_by_id and steps_by_id[dep].tool == "web_search" and dep not in search_step_ids:
                search_step_ids.append(dep)

        raw_items: list[dict[str, Any]] = []
        seen_urls: set[str] = set()
        for sid in search_step_ids:
            out = exec_state.step_outputs.get(sid, {})
            if out.get("ok") and isinstance(out.get("data"), list):
                for item in out["data"]:
                    if isinstance(item, dict) and item.get("url") and item["url"] not in seen_urls:
                        raw_items.append(item)
                        seen_urls.add(str(item["url"]))

        if not raw_items:
            raw_items = list(exec_state.collected_urls)

        return rank_search_urls(raw_items, goal=exec_state.plan.goal, domain_config=self.domain_config)

    def _execute_extract_figures(
        self,
        step: Step,
        exec_state: ExecutionResult,
        status_by_id: dict[int, str],
        step_start: float,
        start_ts: float,
        tried_urls: set[str],
    ) -> tuple[StepRecord, dict[str, Any]]:
        """Extract numeric figures with a 3-stage recovery ladder: next ranked URL -> reformulate targets -> fail."""
        failed_deps = [d for d in step.depends_on if status_by_id.get(d) in ("failed", "skipped")]
        source_text, source_urls, src_step_id = self._gather_source_text_for_step(step, exec_state.step_outputs)

        if not source_text:
            status = "skipped" if failed_deps else "failed"
            err_msg = "No fetched source text available for figure extraction."
            record = StepRecord(
                step_id=step.id,
                description=step.description,
                tool=step.tool,
                args=dict(step.args),
                resolved_args=dict(step.args),
                result_summary=err_msg,
                attempts=0,
                status=status,
                duration_s=round(time.monotonic() - step_start, 3),
                error=err_msg,
            )
            return record, {"ok": False, "data": None, "error": err_msg, "retryable": False}

        targets = [str(t).strip() for t in (step.args.get("targets") or []) if str(t).strip()]
        attempts = 1
        recoveries: list[str] = []
        attempted_urls: list[str] = list(source_urls)
        fetched_candidates: list[tuple[str, list[str]]] = [(source_text, list(source_urls))]

        verified, missing, rejected, err_msg = self._extract_and_verify_from_text(step, source_text, targets)
        if not err_msg and verified:
            payload = {
                "figures": verified,
                "missing": [],
                "source_text": source_text,
                "source_urls": source_urls,
                "source_step": src_step_id,
            }
            res = {"ok": True, "data": payload, "error": None, "retryable": False}
            record = StepRecord(
                step_id=step.id,
                description=step.description,
                tool=step.tool,
                args=dict(step.args),
                resolved_args={"source_step": src_step_id, "targets": targets},
                result_summary=_summarize_tool_output("extract_figures", res),
                attempts=attempts,
                status="succeeded",
                duration_s=round(time.monotonic() - step_start, 3),
                sources=source_urls,
            )
            return record, res

        # Recovery (a): Try next-best ranked URLs from the same search step (max 3 sources total)
        max_sources = 3
        sources_tried = 1
        ranked_candidates = self._ranked_search_candidates_for_extract(step, src_step_id, exec_state)
        already_tried = set(tried_urls) | set(source_urls)

        for cand in ranked_candidates:
            cand_url = cand["url"]
            if cand_url in already_tried:
                continue
            if sources_tried >= max_sources:
                break
            if exec_state.total_tool_calls >= self.max_tool_calls or self._time_remaining(start_ts) <= 0:
                break

            already_tried.add(cand_url)
            tried_urls.add(cand_url)
            sources_tried += 1
            attempts += 1

            detail = (
                f"Source {sources_tried - 1} failed ({err_msg}); trying next-best ranked URL "
                f"(score={cand['score']}, {cand['reason']}): {cand_url}"
            )
            if self.tracer:
                self.tracer.log_recovery(step.id, "extract_next_source", detail)

            fetch_res = self._dispatch_tool("fetch_page", {"url": cand_url, "max_chars": 4000}, exec_state, start_ts)
            if not fetch_res.get("ok"):
                fetch_err = str(fetch_res.get("error") or "fetch failed")
                recoveries.append(f"Tried ranked source {cand_url} -> fetch failed: {fetch_err}")
                if self.tracer:
                    self.tracer.log_recovery(step.id, "extract_next_source", f"Fetch failed for {cand_url}: {fetch_err}")
                continue

            new_sources = _extract_urls_from_result("fetch_page", fetch_res, step.id)
            existing_urls = {u["url"] for u in exec_state.collected_urls}
            for src in new_sources:
                if src["url"] not in existing_urls:
                    exec_state.collected_urls.append(src)
                    existing_urls.add(src["url"])

            new_text = str((fetch_res.get("data") or {}).get("text", "")).strip()
            new_url = str((fetch_res.get("data") or {}).get("url") or cand_url)
            if new_url not in attempted_urls:
                attempted_urls.append(new_url)
            if not new_text:
                continue

            fetched_candidates.append((new_text, [new_url]))
            cand_verified, cand_missing, cand_rejected, cand_err = self._extract_and_verify_from_text(
                step, new_text, targets
            )
            if not cand_err and cand_verified:
                recoveries.append(f"Recovered extraction from ranked source {new_url} ({cand['reason']})")
                payload = {
                    "figures": cand_verified,
                    "missing": [],
                    "source_text": new_text,
                    "source_urls": [new_url],
                    "source_step": src_step_id,
                }
                res = {"ok": True, "data": payload, "error": None, "retryable": False}
                record = StepRecord(
                    step_id=step.id,
                    description=step.description,
                    tool=step.tool,
                    args=dict(step.args),
                    resolved_args={"source_step": src_step_id, "targets": targets, "recovered_url": new_url},
                    result_summary=_summarize_tool_output("extract_figures", res),
                    attempts=attempts,
                    status="succeeded",
                    duration_s=round(time.monotonic() - step_start, 3),
                    recoveries=recoveries,
                    sources=attempted_urls,
                )
                return record, res

            err_msg = cand_err
            recoveries.append(f"Tried ranked source {new_url} -> {cand_err}")

        # Recovery (b): Ask LLM to reformulate targets (e.g., QoQ -> YoY or annual figures) on already-fetched text
        for cand_idx, (cand_text, cand_urls) in enumerate(fetched_candidates, start=1):
            if self._time_remaining(start_ts) <= 0:
                break
            attempts += 1
            src_label = cand_urls[0] if cand_urls else "fetched source"
            if self.tracer:
                self.tracer.log_recovery(
                    step.id,
                    "reformulate_targets",
                    f"Targets {targets} not found across {sources_tried} source(s); "
                    f"re-examining already-fetched text #{cand_idx} from {src_label} ({len(cand_text)} chars) for alternative comparable metrics.",
                )

            reform_prompt = (
                "The requested financial targets were NOT found verbatim in the fetched text.\n"
                "Check if the Source Text clearly contains alternative comparable financial figures "
                "(e.g., year-over-year or annual revenue instead of quarterly revenue, or segment/market-share metrics).\n"
                "STRICT RULES:\n"
                "1. NEVER invent or pull numbers from model memory.\n"
                "2. Every extracted figure MUST have a 'quote' that is an EXACT verbatim substring of Source Text containing that number.\n"
                "3. Include 'unit' (currency/unit) and 'period' (e.g. Q2 FY27, FY26); set to null if not stated in the quoted snippet.\n"
                "4. If no suitable numeric figures exist in Source Text, return {\"possible\": false, \"reason\": \"...\"}.\n\n"
                f"Original Targets: {json.dumps(targets, ensure_ascii=False)}\n"
                f"Step Description: {step.description}\n"
                f"Source Text:\n{cand_text[:8000]}\n\n"
                'Return ONLY JSON: {"possible": true/false, "reformulated_targets": ["string"], "reason": "string", '
                '"figures": [{"name": "string", "value": 0.0, "raw_number": "string", "unit": "string or null", "period": "string or null", "quote": "exact quote"}]}'
            )
            try:
                resp = self.llm.generate_json(prompt=reform_prompt, temperature=0.0)
            except LLMError as exc:
                recoveries.append(f"Target reformulation LLM call failed on fetched text from {src_label}: {exc}")
                continue

            if not isinstance(resp, dict) or not resp.get("possible"):
                reason_txt = str((resp or {}).get("reason", "no alternative figures found")) if isinstance(resp, dict) else "invalid response"
                if self.tracer:
                    self.tracer.log_recovery(
                        step.id,
                        "reformulate_targets",
                        f"No reformulated targets found in fetched text #{cand_idx} ({src_label}): {reason_txt}",
                    )
                recoveries.append(f"Target reformulation unsuccessful on {src_label}: {reason_txt}")
                continue

            ref_verified, ref_rejected = self._verify_extracted_figures(resp.get("figures"), cand_text)
            if ref_verified and not ref_rejected:
                ref_reason = str(resp.get("reason") or "reformulated targets")
                new_targets = resp.get("reformulated_targets") or [f["name"] for f in ref_verified]
                change_msg = (
                    f"Reformulated targets: {targets} -> {new_targets} "
                    f"on fetched text #{cand_idx} ({src_label}; reason: {ref_reason})"
                )
                if self.tracer:
                    self.tracer.log_recovery(step.id, "reformulate_targets", change_msg)
                recoveries.append(change_msg)
                payload = {
                    "figures": ref_verified,
                    "missing": [],
                    "reformulated_targets": new_targets,
                    "source_text": cand_text,
                    "source_urls": cand_urls,
                    "source_step": src_step_id,
                }
                res = {"ok": True, "data": payload, "error": None, "retryable": False}
                record = StepRecord(
                    step_id=step.id,
                    description=step.description,
                    tool=step.tool,
                    args=dict(step.args),
                    resolved_args={
                        "source_step": src_step_id,
                        "targets": payload["reformulated_targets"],
                        "recovered_url": src_label,
                    },
                    result_summary=_summarize_tool_output("extract_figures", res),
                    attempts=attempts,
                    status="succeeded",
                    duration_s=round(time.monotonic() - step_start, 3),
                    recoveries=recoveries,
                    sources=attempted_urls,
                )
                return record, res

            recoveries.append(f"Reformulated targets on {src_label} failed grounding check: {ref_rejected}")

        # Recovery (c): Mark failed
        final_err = (
            f"Extraction failed after trying {sources_tried} source(s) and target reformulation: "
            f"{err_msg or 'targets not found in fetched sources'}"
        )
        payload = {
            "figures": [],
            "missing": missing or targets,
            "rejected": rejected,
            "source_text": source_text,
            "source_urls": attempted_urls,
        }
        record = StepRecord(
            step_id=step.id,
            description=step.description,
            tool=step.tool,
            args=dict(step.args),
            resolved_args={"source_step": src_step_id, "targets": targets},
            result_summary=final_err,
            attempts=attempts,
            status="failed",
            duration_s=round(time.monotonic() - step_start, 3),
            error=final_err,
            recoveries=recoveries,
            sources=attempted_urls,
        )
        return record, {"ok": False, "data": payload, "error": final_err, "retryable": False}

    def _build_grounded_calc_expression(
        self,
        step: Step,
        extract_data: dict[str, Any],
    ) -> tuple[str | None, str | None, str | None]:
        """Build a concrete arithmetic expression strictly from extract_figures output.

        Returns (concrete_expression, metric_label, error_message).
        """
        figures = extract_data.get("figures") or []
        if not figures:
            return None, None, "No verified extracted figures available."

        raw_expr = str(step.args.get("expression") or step.args.get("expression_template") or "").strip()
        if not raw_expr:
            return None, None, "Missing symbolic calculation expression."

        # Map normalized figure names -> numeric literal string and exact figure metadata
        val_map: dict[str, str] = {}
        extracted_numeric_values: set[float] = set()
        for fig in figures:
            norm_key = re.sub(r"[^a-z0-9]+", "_", str(fig.get("name", "")).lower()).strip("_")
            if norm_key:
                val_map[norm_key] = str(fig["value"])
            if isinstance(fig.get("value"), (int, float)) and not isinstance(fig.get("value"), bool):
                extracted_numeric_values.add(float(fig["value"]))

        # Deterministic identifier replacement via AST Name inspection when exact targets match
        try:
            tree = ast.parse(raw_expr, mode="eval")
            var_names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
            if var_names:
                substituted = raw_expr
                all_matched = True
                for var in sorted(var_names, key=len, reverse=True):
                    norm_var = re.sub(r"[^a-z0-9]+", "_", var.lower()).strip("_")
                    if norm_var in val_map:
                        substituted = re.sub(rf"\b{re.escape(var)}\b", val_map[norm_var], substituted)
                    else:
                        all_matched = False
                if all_matched:
                    return substituted, step.description, None
        except SyntaxError:
            pass

        # Adaptive LLM expression binding when extracted metrics differ from planned targets
        prompt = (
            "The extracted figures may differ from the original planned variable names.\n"
            "Propose a meaningful growth rate, difference, or ratio expression using ONLY the Extracted Figures below.\n"
            "STRICT RULES:\n"
            "1. Use ONLY variable names from Extracted Figures (preferred) or their exact extracted numeric values.\n"
            "2. NEVER introduce any number or variable name not present in Extracted Figures.\n"
            "3. Label the comparison clearly with the metric's real name in 'metric_label' "
            "(e.g. 'Adjusted EBITDA QoQ growth').\n"
            "4. If no valid comparison exists among the Extracted Figures (e.g. single value or incompatible metrics), "
            'return {"unsolvable": true, "reason": "..."}.\n\n'
            f"Original Planned Formula: {raw_expr}\n"
            f"Step Description: {step.description}\n"
            f"Extracted Figures:\n{json.dumps(figures, ensure_ascii=False)}\n\n"
            'Return ONLY JSON: {"expression": "arithmetic expression using extracted variable names", '
            '"metric_label": "human-readable metric name"} or {"unsolvable": true, "reason": "..."}'
        )
        try:
            resp = self.llm.generate_json(prompt=prompt, temperature=0.0)
        except LLMError as exc:
            return None, None, f"LLM expression builder failed: {exc}"

        if not isinstance(resp, dict):
            return None, None, "Could not bind extracted figures to calculation expression."
        if resp.get("unsolvable"):
            return None, None, str(resp.get("reason") or "Figures insufficient for expression.")

        proposed_expr = str(resp.get("expression", "")).strip()
        if not proposed_expr:
            return None, None, "Adaptive calculation returned an empty expression."

        metric_label = str(resp.get("metric_label") or step.description).strip()
        try:
            prop_tree = ast.parse(proposed_expr, mode="eval")
        except SyntaxError as exc:
            return None, None, f"Adaptive calculation syntax error: {exc}"

        # Grounding rule: every Name must be an extracted variable, and every Constant must be an extracted value
        prop_vars = {node.id for node in ast.walk(prop_tree) if isinstance(node, ast.Name)}
        unknown_vars: list[str] = []
        bound_expr = proposed_expr
        for var in sorted(prop_vars, key=len, reverse=True):
            norm_var = re.sub(r"[^a-z0-9]+", "_", var.lower()).strip("_")
            if norm_var in val_map:
                bound_expr = re.sub(rf"\b{re.escape(var)}\b", val_map[norm_var], bound_expr)
            else:
                unknown_vars.append(var)

        if unknown_vars:
            return (
                None,
                None,
                f"Adaptive calculation used unextracted variable(s): {unknown_vars}.",
            )

        for node in ast.walk(prop_tree):
            if isinstance(node, ast.Constant) and not isinstance(node.value, bool) and isinstance(node.value, (int, float)):
                if float(node.value) not in extracted_numeric_values:
                    return (
                        None,
                        None,
                        f"Adaptive calculation introduced unextracted number {node.value}.",
                    )

        return bound_expr, metric_label, None

    def _resolve_args(
        self,
        step: Step,
        step_outputs: dict[int, dict[str, Any]],
        collected_urls: list[dict[str, str]],
        tried_urls: set[str],
        goal: str = "",
    ) -> dict[str, Any]:
        """Resolve template placeholders with source ranking, falling back to LLM argument resolution."""
        args = dict(step.args)
        needs_llm = False

        for key, val in list(args.items()):
            if not isinstance(val, str):
                continue

            # 1. Deterministic template resolution with programmatic URL ranking: {{step_1.urls[0]}}
            match = _TEMPLATE_URL_RE.search(val)
            if match:
                dep_id = int(match.group(1))
                idx = int(match.group(2))
                dep_res = step_outputs.get(dep_id, {})
                dep_data = dep_res.get("data") if dep_res.get("ok") else None
                if isinstance(dep_data, list) and dep_data:
                    ranked = rank_search_urls(dep_data, goal=goal, domain_config=self.domain_config)
                    if ranked:
                        # Pick idx-th ranked item if untried, else highest-ranked untried URL, else idx-th
                        chosen = ranked[idx] if 0 <= idx < len(ranked) else ranked[0]
                        if chosen["url"] in tried_urls:
                            untried_ranked = [r for r in ranked if r["url"] not in tried_urls]
                            if untried_ranked:
                                chosen = untried_ranked[0]
                        args[key] = chosen["url"]
                        period_str = f", period={chosen['period']}" if chosen.get("period") else ""
                        msg = (
                            f"Selected URL for step {step.id} from step {dep_id} "
                            f"(score={chosen['score']}, reason={chosen['reason']}{period_str}): {chosen['url']}"
                        )
                        if self.tracer:
                            self.tracer.emit(f"  [SOURCE RANK] {msg}")
                            self.tracer.event(
                                "source_ranked",
                                step_id=step.id,
                                source_step=dep_id,
                                chosen=chosen,
                                candidates_count=len(ranked),
                            )
                        continue
                untried = [u["url"] for u in collected_urls if u["url"] not in tried_urls]
                if untried:
                    args[key] = untried[0]
                    continue
                needs_llm = True
            elif _ANY_PLACEHOLDER_RE.search(val) or (
                step.tool == "fetch_page"
                and key == "url"
                and not val.startswith(("http://", "https://"))
            ):
                needs_llm = True

        if not needs_llm or not step.depends_on:
            return args

        # 2. LLM argument resolution fallback for complex or symbolic placeholders
        dep_context = {
            str(dep_id): step_outputs.get(dep_id, {})
            for dep_id in step.depends_on
            if dep_id in step_outputs
        }
        prompt = (
            "Resolve concrete tool arguments for the upcoming step using the prior step outputs.\n"
            f"Step ID: {step.id}\n"
            f"Tool: {step.tool}\n"
            f"Description: {step.description}\n"
            f"Original Args: {json.dumps(args, ensure_ascii=False)}\n"
            f"Prior Step Outputs:\n{json.dumps(dep_context, ensure_ascii=False)[:3500]}\n"
            f"Available Discovered URLs: {json.dumps([u['url'] for u in collected_urls[:10]])}\n\n"
            'Return ONLY JSON: {"args": { ... }}'
        )
        try:
            resolved = self.llm.generate_json(prompt=prompt, temperature=0.0)
            if isinstance(resolved, dict) and isinstance(resolved.get("args"), dict) and resolved["args"]:
                merged = dict(args)
                merged.update(resolved["args"])
                return merged
        except LLMError:
            pass
        return args

    def _check_step_result(
        self,
        step: Step,
        result: dict[str, Any],
        goal: str,
    ) -> tuple[bool, str]:
        """Verify step result against success criteria: programmatic checks first, LLM judge when needed."""
        if not result.get("ok"):
            return False, str(result.get("error") or "Tool returned ok=False")

        data = result.get("data")
        if step.tool == "web_search":
            if not isinstance(data, list) or len(data) == 0:
                return False, "web_search returned empty list"
            if not any(isinstance(item, dict) and item.get("url") for item in data):
                return False, "web_search results lacked valid URLs"
        elif step.tool == "fetch_page":
            if not isinstance(data, dict) or len(str(data.get("text", ""))) < 100:
                return False, "fetch_page returned insufficient text (<100 chars)"
            text_lower = str(data.get("text", "")).lower()
            bot_markers = ("enable javascript and cookies to continue", "access denied", "captcha")
            if len(text_lower) < 400 and any(m in text_lower for m in bot_markers):
                return False, "fetch_page returned an access-denied or JS-gate page"
        elif step.tool == "calculate":
            if not isinstance(data, dict) or isinstance(data.get("result"), bool) or not isinstance(
                data.get("result"), (int, float)
            ):
                return False, "calculate did not return a numeric result"
            return True, "Programmatic numeric check passed"

        if self.enable_llm_judge and step.tool in ("web_search", "fetch_page"):
            # Skip LLM judge when budget is tight (reserve remaining budget for synthesis)
            rem = self.llm.remaining_budget() if hasattr(self.llm, "remaining_budget") else None
            if rem is not None and rem <= 1:
                return True, "Programmatic success criteria met (LLM judge skipped to preserve call budget)"

            context_text = " ".join(
                [goal, step.description, str(step.args.get("query", ""))]
            ).lower()
            query_tokens = [
                tok for tok in re.findall(r"[a-zA-Z0-9]{4,}", context_text)
                if tok not in {"produce", "competitive", "landscape", "brief", "company", "market", "about", "search", "fetch"}
            ]
            blob = json.dumps(data, ensure_ascii=False).lower()[:2500]
            if query_tokens and not any(tok in blob for tok in query_tokens):
                judge_prompt = (
                    "Evaluate whether this tool output satisfies the step's success criteria.\n"
                    f"Goal: {goal}\n"
                    f"Step Description: {step.description}\n"
                    f"Success Criteria: {step.success_criteria}\n"
                    f"Tool Output Preview:\n{blob[:1500]}\n\n"
                    'Return ONLY JSON: {"passed": true/false, "reason": "short explanation"}'
                )
                try:
                    verdict = self.llm.generate_json(prompt=judge_prompt, temperature=0.0)
                    if isinstance(verdict, dict) and "passed" in verdict:
                        return bool(verdict["passed"]), str(verdict.get("reason", "LLM judge verdict"))
                except LLMError:
                    pass

        return True, "Programmatic success criteria met"

    def _reformulate_args_with_llm(
        self,
        step: Step,
        current_args: dict[str, Any],
        failure_reason: str,
        collected_urls: list[dict[str, str]],
        tried_urls: set[str],
    ) -> dict[str, Any] | None:
        """Ask the LLM to reformulate tool arguments after a failure or bad result."""
        untried_urls = [u["url"] for u in collected_urls if u["url"] not in tried_urls]
        prompt = (
            "A plan step failed or returned insufficient results. Reformulate ONLY the tool arguments "
            "to recover.\n"
            f"Tool: {step.tool}\n"
            f"Step Description: {step.description}\n"
            f"Success Criteria: {step.success_criteria}\n"
            f"Previous Args: {json.dumps(current_args, ensure_ascii=False)}\n"
            f"Failure Reason: {failure_reason}\n"
            f"Untried Discovered URLs: {json.dumps(untried_urls[:8])}\n"
            "Rules:\n"
            "- For web_search: write a cleaner, broader or differently phrased search query.\n"
            "- For fetch_page: pick one of the Untried Discovered URLs if available.\n"
            "- For calculate: fix the arithmetic expression.\n"
            'Return ONLY JSON: {"args": { ... }}'
        )
        try:
            resp = self.llm.generate_json(prompt=prompt, temperature=0.2)
            if isinstance(resp, dict) and isinstance(resp.get("args"), dict) and resp["args"]:
                new_args = dict(current_args)
                new_args.update(resp["args"])
                if new_args != current_args:
                    return new_args
        except LLMError:
            pass
        return None

    def _try_alternative_tool_or_source(
        self,
        step: Step,
        current_args: dict[str, Any],
        goal: str,
        collected_urls: list[dict[str, str]],
        tried_urls: set[str],
        exec_state: ExecutionResult,
        start_ts: float,
    ) -> tuple[str, dict[str, Any], dict[str, Any]] | None:
        """Stage 3 recovery: try an untried URL or fall back to an alternative tool."""
        if step.tool == "fetch_page":
            for item in collected_urls:
                alt_url = item["url"]
                if alt_url not in tried_urls:
                    tried_urls.add(alt_url)
                    alt_args = {"url": alt_url, "max_chars": current_args.get("max_chars", 4000)}
                    res = self._dispatch_tool("fetch_page", alt_args, exec_state, start_ts)
                    ok_flag, _ = self._check_step_result(step, res, goal)
                    if ok_flag:
                        return "fetch_page", alt_args, res

            fallback_query = f"{step.description} {goal}".strip()[:120]
            alt_args = {"query": fallback_query, "max_results": 5}
            res = self._dispatch_tool("web_search", alt_args, exec_state, start_ts)
            if res.get("ok") and res.get("data"):
                return "web_search", alt_args, res
            return None

        if step.tool == "web_search":
            orig_query = str(current_args.get("query", "")).strip()
            words = re.findall(r"[A-Za-z0-9\-]+", orig_query)
            simplified = " ".join(words[:5]) if words else goal[:80]
            if simplified and simplified != orig_query:
                alt_args = {"query": simplified, "max_results": current_args.get("max_results", 5)}
                res = self._dispatch_tool("web_search", alt_args, exec_state, start_ts)
                if res.get("ok") and res.get("data"):
                    return "web_search", alt_args, res

            for item in collected_urls:
                if item["url"] not in tried_urls:
                    tried_urls.add(item["url"])
                    alt_args = {"url": item["url"], "max_chars": 4000}
                    res = self._dispatch_tool("fetch_page", alt_args, exec_state, start_ts)
                    if res.get("ok"):
                        return "fetch_page", alt_args, res
            return None

        return None

    def execute(
        self,
        plan: Plan,
        synthesize_fn: Callable[[Plan, ExecutionResult], dict[str, Any]] | None = None,
    ) -> ExecutionResult:
        """Execute all steps in dependency order with self-correction and safety limits."""
        start_ts = time.monotonic()
        exec_state = ExecutionResult(plan=plan)
        ordered_steps = _topological_order(plan.steps)
        step_tool_by_id = {s.id: s.tool for s in plan.steps}
        status_by_id: dict[int, str] = {}
        tried_urls: set[str] = set()

        for step in ordered_steps:
            step_start = time.monotonic()

            if self._time_remaining(start_ts) <= 0 and step.tool != "llm_synthesize":
                exec_state.aborted_reason = f"Wall-clock timeout ({self.wall_clock_timeout_s}s) exceeded."
                record = StepRecord(
                    step_id=step.id,
                    description=step.description,
                    tool=step.tool,
                    args=dict(step.args),
                    resolved_args={},
                    result_summary="Skipped due to wall-clock timeout",
                    attempts=0,
                    status="skipped",
                    duration_s=0.0,
                    error=exec_state.aborted_reason,
                )
                exec_state.records.append(record)
                status_by_id[step.id] = "skipped"
                if self.tracer:
                    self.tracer.log_step_end(record)
                continue

            if step.tool == "llm_synthesize":
                if self.tracer:
                    self.tracer.log_step_start(step.id, step.tool, step.args, step.description)
                try:
                    synthesis_payload = (
                        synthesize_fn(plan, exec_state)
                        if synthesize_fn is not None
                        else {"summary": "Collected evidence synthesized.", "sources_count": len(exec_state.collected_urls)}
                    )
                    exec_state.synthesis_data = synthesis_payload
                    exec_state.step_outputs[step.id] = {"ok": True, "data": synthesis_payload, "error": None, "retryable": False}
                    record = StepRecord(
                        step_id=step.id,
                        description=step.description,
                        tool=step.tool,
                        args=dict(step.args),
                        resolved_args=dict(step.args),
                        result_summary="Synthesized grounded competitive-landscape brief",
                        attempts=1,
                        status="succeeded",
                        duration_s=round(time.monotonic() - step_start, 3),
                        sources=[u["url"] for u in exec_state.collected_urls],
                    )
                    status_by_id[step.id] = "succeeded"
                except Exception as exc:
                    record = StepRecord(
                        step_id=step.id,
                        description=step.description,
                        tool=step.tool,
                        args=dict(step.args),
                        resolved_args=dict(step.args),
                        result_summary="Synthesis failed",
                        attempts=1,
                        status="failed",
                        duration_s=round(time.monotonic() - step_start, 3),
                        error=f"{type(exc).__name__}: {exc}",
                    )
                    status_by_id[step.id] = "failed"
                exec_state.records.append(record)
                if self.tracer:
                    self.tracer.log_step_end(record)
                continue

            if step.tool == "extract_figures":
                if self.tracer:
                    self.tracer.log_step_start(step.id, step.tool, step.args, step.description)
                record, out_res = self._execute_extract_figures(
                    step, exec_state, status_by_id, step_start, start_ts, tried_urls
                )
                exec_state.step_outputs[step.id] = out_res
                exec_state.records.append(record)
                status_by_id[step.id] = record.status
                if self.tracer:
                    self.tracer.log_step_end(record)
                continue

            # Grounded calculate two-stage binding when depending on extract_figures
            extract_deps = [d for d in step.depends_on if step_tool_by_id.get(d) == "extract_figures"]
            if step.tool == "calculate" and extract_deps:
                ext_id = extract_deps[0]
                if status_by_id.get(ext_id) != "succeeded":
                    err_msg = f"Skipped because extract_figures step {ext_id} failed or had missing figures."
                    record = StepRecord(
                        step_id=step.id,
                        description=step.description,
                        tool=step.tool,
                        args=dict(step.args),
                        resolved_args={},
                        result_summary=err_msg,
                        attempts=0,
                        status="skipped",
                        duration_s=round(time.monotonic() - step_start, 3),
                        error=err_msg,
                    )
                    exec_state.records.append(record)
                    status_by_id[step.id] = "skipped"
                    if self.tracer:
                        self.tracer.log_step_start(step.id, step.tool, step.args, step.description)
                        self.tracer.log_step_end(record)
                    continue

                ext_data = (exec_state.step_outputs.get(ext_id) or {}).get("data") or {}
                concrete_expr, calc_metric_label, bind_err = self._build_grounded_calc_expression(step, ext_data)
                if not concrete_expr:
                    err_msg = f"Grounded calculation could not be constructed: {bind_err}"
                    record = StepRecord(
                        step_id=step.id,
                        description=step.description,
                        tool=step.tool,
                        args=dict(step.args),
                        resolved_args={},
                        result_summary=err_msg,
                        attempts=0,
                        status="failed",
                        duration_s=round(time.monotonic() - step_start, 3),
                        error=err_msg,
                    )
                    exec_state.step_outputs[step.id] = {"ok": False, "data": None, "error": err_msg, "retryable": False}
                    exec_state.records.append(record)
                    status_by_id[step.id] = "failed"
                    if self.tracer:
                        self.tracer.log_step_start(step.id, step.tool, step.args, step.description)
                        self.tracer.log_step_end(record)
                    continue

                source_text = str(ext_data.get("source_text", ""))
                is_grounded, missing_nums = validate_expression_grounded(concrete_expr, source_text)
                if not is_grounded:
                    err_msg = (
                        f"Grounded calculation validation failed: number(s) {missing_nums} "
                        f"in '{concrete_expr}' do not appear in fetched source text."
                    )
                    record = StepRecord(
                        step_id=step.id,
                        description=step.description,
                        tool=step.tool,
                        args=dict(step.args),
                        resolved_args={"expression": concrete_expr},
                        result_summary=err_msg,
                        attempts=0,
                        status="failed",
                        duration_s=round(time.monotonic() - step_start, 3),
                        error=err_msg,
                    )
                    exec_state.step_outputs[step.id] = {"ok": False, "data": None, "error": err_msg, "retryable": False}
                    exec_state.records.append(record)
                    status_by_id[step.id] = "failed"
                    if self.tracer:
                        self.tracer.log_step_start(step.id, step.tool, {"expression": concrete_expr}, step.description)
                        self.tracer.log_step_end(record)
                    continue

                resolved_args = {"expression": concrete_expr}
                if calc_metric_label and calc_metric_label != step.description:
                    resolved_args["metric_label"] = calc_metric_label
            else:
                calc_metric_label = None
                failed_deps = [d for d in step.depends_on if status_by_id.get(d) in ("failed", "skipped")]
                resolved_args = self._resolve_args(
                    step,
                    exec_state.step_outputs,
                    exec_state.collected_urls,
                    tried_urls,
                    goal=plan.goal,
                )

                unresolved_template = any(
                    isinstance(v, str) and _ANY_PLACEHOLDER_RE.search(v)
                    for v in resolved_args.values()
                )
                if failed_deps and (
                    unresolved_template
                    or (step.tool == "fetch_page" and not str(resolved_args.get("url", "")).startswith(("http://", "https://")))
                ):
                    err_msg = f"Skipped because dependency step(s) {failed_deps} failed and no concrete args could be resolved."
                    record = StepRecord(
                        step_id=step.id,
                        description=step.description,
                        tool=step.tool,
                        args=dict(step.args),
                        resolved_args=resolved_args,
                        result_summary=err_msg,
                        attempts=0,
                        status="skipped",
                        duration_s=round(time.monotonic() - step_start, 3),
                        error=err_msg,
                    )
                    exec_state.records.append(record)
                    status_by_id[step.id] = "skipped"
                    if self.tracer:
                        self.tracer.log_step_start(step.id, step.tool, resolved_args, step.description)
                        self.tracer.log_step_end(record)
                    continue

            if self.tracer:
                self.tracer.log_step_start(step.id, step.tool, resolved_args, step.description)

            if step.tool == "fetch_page" and isinstance(resolved_args.get("url"), str):
                tried_urls.add(resolved_args["url"])

            attempts = 0
            recoveries: list[str] = []
            active_tool = step.tool
            active_args = dict(resolved_args)

            attempts += 1
            result = self._dispatch_tool(active_tool, active_args, exec_state, start_ts)
            passed, reason = self._check_step_result(step, result, plan.goal)

            # Rung 1: Exponential-backoff retries if retryable
            retry_idx = 0
            while not passed and result.get("retryable") and retry_idx < self.max_retries_per_step:
                if exec_state.total_tool_calls >= self.max_tool_calls or self._time_remaining(start_ts) <= 0:
                    break
                delay = self.retry_backoff_base_s * (2 ** retry_idx)
                retry_idx += 1
                if self.tracer:
                    self.tracer.log_recovery(
                        step.id,
                        "retry_backoff",
                        f"Attempt {retry_idx}/{self.max_retries_per_step} after error: {reason} (sleep {delay:.2f}s)",
                    )
                if delay > 0:
                    time.sleep(min(delay, max(0.0, self._time_remaining(start_ts))))
                attempts += 1
                result = self._dispatch_tool(active_tool, active_args, exec_state, start_ts)
                passed, reason = self._check_step_result(step, result, plan.goal)
                if passed:
                    recoveries.append(f"Succeeded on retry {retry_idx} after transient failure.")

            # Rung 2: Ask LLM to reformulate arguments (skip reformulating grounded calculate numbers)
            if (
                not passed
                and not (step.tool == "calculate" and extract_deps)
                and exec_state.total_tool_calls < self.max_tool_calls
                and self._time_remaining(start_ts) > 0
            ):
                reformulated = self._reformulate_args_with_llm(
                    step=step,
                    current_args=active_args,
                    failure_reason=reason,
                    collected_urls=exec_state.collected_urls,
                    tried_urls=tried_urls,
                )
                if reformulated:
                    if self.tracer:
                        self.tracer.log_recovery(
                            step.id,
                            "reformulate_args",
                            f"Trying LLM-reformulated args: {json.dumps(reformulated, ensure_ascii=False)}",
                        )
                    active_args = reformulated
                    if active_tool == "fetch_page" and isinstance(active_args.get("url"), str):
                        tried_urls.add(active_args["url"])
                    attempts += 1
                    result = self._dispatch_tool(active_tool, active_args, exec_state, start_ts)
                    passed, reason = self._check_step_result(step, result, plan.goal)
                    if passed:
                        recoveries.append(f"Recovered via LLM argument reformulation: {json.dumps(active_args, ensure_ascii=False)}")

            # Rung 3: Alternative tool or source
            if (
                not passed
                and not (step.tool == "calculate" and extract_deps)
                and exec_state.total_tool_calls < self.max_tool_calls
                and self._time_remaining(start_ts) > 0
            ):
                if self.tracer:
                    self.tracer.log_recovery(
                        step.id,
                        "alternative_source",
                        f"Attempting alternative tool/source after: {reason}",
                    )
                alt = self._try_alternative_tool_or_source(
                    step=step,
                    current_args=active_args,
                    goal=plan.goal,
                    collected_urls=exec_state.collected_urls,
                    tried_urls=tried_urls,
                    exec_state=exec_state,
                    start_ts=start_ts,
                )
                attempts += 1
                if alt is not None:
                    alt_tool, alt_args, alt_res = alt
                    active_tool = alt_tool
                    active_args = alt_args
                    result = alt_res
                    passed = True
                    reason = "Recovered using alternative tool/source"
                    recoveries.append(f"Recovered via fallback {alt_tool} with {json.dumps(alt_args, ensure_ascii=False)}")

            # Rung 4: Record outcome (succeeded or failed) and continue
            if active_tool == "calculate" and passed and isinstance(result.get("data"), dict) and calc_metric_label:
                result["data"]["metric_label"] = calc_metric_label
            exec_state.step_outputs[step.id] = result
            new_sources = _extract_urls_from_result(active_tool, result, step.id)
            existing_urls = {u["url"] for u in exec_state.collected_urls}
            for src in new_sources:
                if src["url"] not in existing_urls:
                    exec_state.collected_urls.append(src)
                    existing_urls.add(src["url"])

            status = "succeeded" if passed else "failed"
            status_by_id[step.id] = status
            summary = _summarize_tool_output(active_tool, result) if passed else f"Failed after {attempts} attempt(s): {reason}"
            if passed and active_tool == "calculate" and calc_metric_label and calc_metric_label != step.description:
                summary = f"{calc_metric_label}: {summary}"
            record = StepRecord(
                step_id=step.id,
                description=step.description,
                tool=active_tool,
                args=dict(step.args),
                resolved_args=active_args,
                result_summary=summary,
                attempts=attempts,
                status=status,
                duration_s=round(time.monotonic() - step_start, 3),
                error=None if passed else reason,
                recoveries=recoveries,
                sources=[s["url"] for s in new_sources],
            )
            exec_state.records.append(record)
            if self.tracer:
                self.tracer.log_step_end(record)

        return exec_state
