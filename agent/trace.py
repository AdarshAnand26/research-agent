"""Visible console trace, structured logging with run_id, transcript, and JSONL writer."""

from __future__ import annotations

import json
import logging
import re
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agent.models import Plan, StepRecord


_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def _strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text)


def _supports_color() -> bool:
    return hasattr(sys.stdout, "isatty") and sys.stdout.isatty()


class RunTracer:
    """Manages console output, transcript.txt, trace.jsonl, and Python structured logging."""

    def __init__(
        self,
        out_dir: str | Path,
        verbose: bool = False,
        run_id: str | None = None,
        use_color: bool | None = None,
    ) -> None:
        self.out_dir = Path(out_dir)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.verbose = verbose
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        self.run_id = run_id or f"run_{ts}_{uuid.uuid4().hex[:6]}"
        self.use_color = _supports_color() if use_color is None else use_color

        self.trace_path = self.out_dir / "trace.jsonl"
        self.transcript_path = self.out_dir / "transcript.txt"

        # Reset output files for a fresh run
        self.trace_path.write_text("", encoding="utf-8")
        self.transcript_path.write_text("", encoding="utf-8")

        self.logger = self._configure_logger()

    def _configure_logger(self) -> logging.Logger:
        logger = logging.getLogger(f"research_agent.{self.run_id}")
        logger.setLevel(logging.DEBUG if self.verbose else logging.INFO)
        logger.propagate = False
        logger.handlers.clear()

        if self.verbose:
            handler = logging.StreamHandler(sys.stderr)
            formatter = logging.Formatter(
                f"%(asctime)s [%(levelname)s] [run_id={self.run_id}] %(name)s: %(message)s"
            )
            handler.setFormatter(formatter)
            logger.addHandler(handler)
        return logger

    def _color(self, text: str, code: str) -> str:
        if not self.use_color:
            return text
        return f"\x1b[{code}m{text}\x1b[0m"

    def emit(self, line: str) -> None:
        """Print a line to stdout and append clean text to transcript.txt."""
        print(line)
        with self.transcript_path.open("a", encoding="utf-8") as fh:
            fh.write(_strip_ansi(line) + "\n")

    def event(self, event_type: str, **payload: Any) -> None:
        """Append a structured JSONL event to trace.jsonl."""
        record = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "run_id": self.run_id,
            "event": event_type,
            **payload,
        }
        with self.trace_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        self.logger.debug("event=%s payload=%s", event_type, json.dumps(payload, ensure_ascii=False)[:400])

    def log_run_start(
        self,
        goal: str,
        simulate_failure: str | None = None,
        cache_enabled: bool = True,
        model_chain: list[str] | None = None,
    ) -> None:
        """Emit run header."""
        self.emit(self._color("=" * 72, "36"))
        self.emit(self._color(f"RUN START  | run_id={self.run_id}", "1;36"))
        self.emit(f"GOAL       | {goal}")
        if model_chain:
            self.emit(f"MODELS     | {' -> '.join(model_chain)}")
        if simulate_failure:
            self.emit(self._color(f"HOOK       | simulate_failure={simulate_failure}", "33"))
        self.emit(f"CACHE      | {'enabled' if cache_enabled else 'disabled'}")
        self.emit(self._color("=" * 72, "36"))
        self.event(
            "run_start",
            goal=goal,
            simulate_failure=simulate_failure,
            cache_enabled=cache_enabled,
            model_chain=model_chain or [],
        )

    def log_plan(self, plan: Plan) -> None:
        """Print the visible planning trace before any execution begins."""
        self.emit("")
        self.emit(self._color("PLAN", "1;34"))
        if plan.assumptions:
            self.emit("  Assumptions:")
            for assumption in plan.assumptions:
                self.emit(f"    - {assumption}")
        self.emit("  Steps:")
        for step in plan.steps:
            deps = f" (depends_on={step.depends_on})" if step.depends_on else ""
            self.emit(f"    [{step.id}] {step.tool}{deps}: {step.description}")
            if step.reasoning:
                self.emit(f"        Reasoning: {step.reasoning}")
            self.emit(f"        Args: {json.dumps(step.args, ensure_ascii=False)}")
            self.emit(f"        Success Criteria: {step.success_criteria}")
        self.emit("")
        self.event("plan_created", plan=plan.to_dict())

    def log_step_start(self, step_id: int, tool: str, args: dict[str, Any], description: str) -> None:
        """Log step start."""
        self.emit(
            self._color(f"STEP {step_id}", "1;35")
            + f" ({tool}) | {description}"
        )
        self.emit(f"  -> args: {json.dumps(args, ensure_ascii=False)}")
        self.event("step_start", step_id=step_id, tool=tool, args=args, description=description)

    def log_recovery(self, step_id: int, stage: str, detail: str) -> None:
        """Log retry / reformulation / fallback attempt."""
        self.emit(self._color(f"  [RETRY/RECOVER] ({stage}) {detail}", "33"))
        self.event("recovery_attempt", step_id=step_id, stage=stage, detail=detail)

    def log_step_end(self, record: StepRecord) -> None:
        """Log step completion summary."""
        color_code = "32" if record.status == "succeeded" else ("31" if record.status == "failed" else "33")
        self.emit(
            self._color(f"  RESULT: {record.status.upper()}", color_code)
            + f" (attempts={record.attempts}, duration={record.duration_s:.2f}s) | {record.result_summary}"
        )
        if record.error:
            self.emit(self._color(f"  ERROR : {record.error}", "31"))
        self.event("step_end", record=record.to_dict())

    def log_llm_event(self, message: str) -> None:
        """Emit an LLM retry or model-switch notice to console, transcript, and JSONL."""
        self.emit(self._color(f"  {message}", "33"))
        self.event("llm_event", message=message)

    def log_final_report(
        self,
        json_path: Path,
        md_path: Path,
        total_tool_calls: int,
        succeeded: int,
        total: int,
        llm_model_used: str | None = None,
        llm_fallbacks: list[dict[str, str]] | None = None,
        llm_calls: int | None = None,
        llm_cache_hits: int | None = None,
    ) -> None:
        """Log final report paths and run summary."""
        self.emit("")
        self.emit(self._color("=" * 72, "32"))
        self.emit(self._color("FINAL REPORT", "1;32"))
        self.emit(f"  JSON       : {json_path}")
        self.emit(f"  Markdown   : {md_path}")
        self.emit(f"  Trace JSONL: {self.trace_path}")
        self.emit(f"  Transcript : {self.transcript_path}")
        self.emit(f"  Steps      : {succeeded}/{total} succeeded | tool_calls={total_tool_calls}")
        if llm_model_used:
            self.emit(f"  LLM Model  : {llm_model_used} (fallbacks={len(llm_fallbacks or [])})")
        if llm_calls is not None:
            self.emit(f"  LLM Calls  : {llm_calls} real call(s) (cache_hits={llm_cache_hits or 0})")
        self.emit(self._color("=" * 72, "32"))
        self.event(
            "run_end",
            report_json=str(json_path),
            report_md=str(md_path),
            total_tool_calls=total_tool_calls,
            steps_succeeded=succeeded,
            steps_total=total,
            llm_model_used=llm_model_used,
            llm_fallbacks=llm_fallbacks or [],
            llm_calls=llm_calls,
            llm_cache_hits=llm_cache_hits,
        )
