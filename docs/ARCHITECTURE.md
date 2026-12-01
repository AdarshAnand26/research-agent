# Architecture

## End-to-End Execution Flow

```mermaid
flowchart TD
    A[User Goal] --> B[Planner: GeminiClient JSON Mode]
    B --> C{Plan Valid?\n4-8 steps, DAG deps,\nfinal llm_synthesize}
    C -- No, retry once --> B
    C -- Yes --> D[Visible Plan Trace\nConsole + trace.jsonl]
    D --> E[Executor Loop\nTopological Step Order]
    E --> F[Argument Resolution\nSource Ranking + Templates + LLM Fallback]
    F --> G[Tool Dispatch\nweb_search / fetch_page HTML+PDF / extract_figures / calculate]
    G --> H[Result Checker\nProgrammatic Checks -> LLM Judge if needed]
    H -- Pass --> I[Record StepRecord + Collect URLs]
    H -- Fail --> J{Self-Correction Ladder}
    J -- Rung 1: retryable --> K[Exponential Backoff Retry]
    K --> G
    J -- Rung 2: reformulate --> L[LLM Argument Reformulation]
    L --> G
    J -- Rung 3: fallback --> M[Alternative Tool / Untried URL]
    M --> G
    J -- Rung 4: exhausted --> N[Mark Step Failed + Continue]
    I --> O{More Steps?}
    N --> O
    O -- Yes --> E
    O -- No --> P[Reporter: Grounded Synthesis\nCitations Restricted to Collected URLs]
    P --> Q[Outputs\nreport.json + report.md +\ntrace.jsonl + transcript.txt]

    subgraph LLM["LLM Wrapper (GeminiClient Fallback Chain)"]
        L1["Ordered Chain: primary + fallbacks"] --> L2{Error Type?}
        L2 -- "404 / 403" --> L3["Mark Unavailable for Run\nSwitch Immediately"]
        L2 -- "503 / 429 / Timeout" --> L4["Backoff Retry (max 3)\nThen Switch Model"]
        L2 -- "400 / 401" --> L5["Fail Fast"]
        L3 --> L1
        L4 --> L1
    end
```

### Plain-Text Diagram (Rendered-Friendly Fallback)

```text
User Goal
   │
   ▼
Planner (Gemini JSON) ──[invalid? re-prompt once]──▶ Validated Plan (4-8 steps)
                                                            │
                                                            ▼
                                                     Executor Loop
                                                            │
                    ┌───────────────────────────────────────┴───────────────────────────────────────┐
                    ▼                                                                               │
          Argument Resolution (templates + LLM fallback)                                            │
                    │                                                                               │
                    ▼                                                                               │
          Tools (web_search / fetch_page / calculate)                                               │
                    │                                                                               │
                    ▼                                                                               │
          Result Checker (programmatic -> LLM judge if borderline)                                  │
                    │                                                                               │
           ┌────────┴────────┐                                                                      │
           ▼                 ▼                                                                      │
         [Pass]           [Fail] ──▶ 1. Retry w/ backoff (if retryable)                             │
           │                         2. LLM reformulate args                                        │
           │                         3. Alternative tool / untried URL                              │
           │                         4. Mark failed, log gap, continue ─────────────────────────────┘
           │
           ▼
Reporter (Grounded LLM synthesis -> report.json + report.md + trace.jsonl + transcript.txt)
```

## Component Breakdown

- **`agent/llm.py` (`GeminiClient`)**: Single source of truth for model configuration (`GEMINI_MODEL`, default `gemini-3.5-flash-lite`; `GEMINI_FALLBACK_MODELS`, default `gemini-3.1-flash-lite,gemini-3.7-flash,gemini-3.8-flash`). Implements a stateful fallback chain per run (skipping `404`/`403` models permanently for the run, retrying `429`/`503`/`500`/timeouts up to 3 times with exponential backoff + jitter capped at 30s before switching and demoting transient failures to the tail on subsequent calls, and failing fast on `400`/`401`), plus inter-call pacing, `response_mime_type="application/json"`, and JSON repair.
- **`check_models.py`**: Startup model probe sending one minimal prompt per model in the chain (no retries) and printing status/latency before full runs.
- **`agent/planner.py`**: Converts a natural-language goal plus registered tool schemas into a strict JSON `Plan` (4-8 steps, acyclic `depends_on`, explicit `assumptions` for ambiguous goals, and final `llm_synthesize` step). Re-prompts once with exact validation errors if invalid.
- **`agent/tools/`**: Uniform non-raising tools returning `{"ok": bool, "data": ..., "error": str|None, "retryable": bool}`:
  - `web_search`: DuckDuckGo (`ddgs`) search with result normalization and disk caching.
  - `fetch_page`: `requests` + `BeautifulSoup` HTML cleaner (stripping `script`/`style`/`nav`/`footer`/`noscript`) plus `pypdf` PDF extraction (handling encrypted/scanned PDFs cleanly), 10s timeout, browser User-Agent, and retryable status classification.
  - `calculate`: Safe `ast`-only arithmetic evaluator (`+`, `-`, `*`, `/`, `//`, `%`, `**` with exponent bounds). Never calls `eval`/`exec`.
  - `base.py`: `ok()`/`fail()` constructors and one-shot `--simulate-failure` / `SIMULATE_FAILURE` timeout hook.
- **`agent/cache.py`**: Optional SHA-256-keyed on-disk JSON cache for `web_search`, `fetch_page`, and LLM responses (toggled via `--no-cache`), plus `.cache/model_quota.json` daily-quota cooldown tracking.
- **`agent/executor.py` (`PlanExecutor`)**: Runs steps in topological order, ranks search URLs programmatically (`rank_search_urls()` prioritizing official/IR/exchange domains and investor PDFs over news and SEO aggregators) when resolving `{{step_N.urls[k]}}`, runs a 3-stage `extract_figures` recovery ladder (up to 3 ranked sources -> LLM target reformulation -> fail cleanly) with strict verbatim grounding validation (`validate_expression_grounded()`), checks results programmatically before invoking an LLM judge, executes the 4-stage tool self-correction ladder, and enforces `max_tool_calls`, `max_retries_per_step`, and `wall_clock_timeout_s`.
- **`agent/reporter.py`**: Grounded final synthesis restricted to collected tool outputs and URLs, emitting both machine-readable `report.json` and human-readable `report.md`.
- **`agent/trace.py` (`RunTracer`)**: Assigns a unique `run_id`, emits colored console traces, strips ANSI codes into `transcript.txt`, writes structured events to `trace.jsonl`, and configures Python `logging`.
- **`evaluate.py`**: Multi-company evaluation harness checking plan validity, step completion, source breadth (`> 3`), report completeness, and URL citation grounding.
