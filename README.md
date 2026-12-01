# Agentic Competitive-Landscape Brief Agent

An autonomous, fault-tolerant competitive-intelligence agent built with Python and Google Gemini (`google-genai`). Given a natural-language goal such as `"Produce a competitive-landscape brief for Zomato"`, the agent decomposes the objective into a validated step-by-step plan, executes live web research and safe arithmetic steps, self-corrects on failures, and produces a strictly grounded competitive-landscape brief in JSON and Markdown.

## Features

- **Visible Upfront Planning (`agent/planner.py`)**: Generates a 4-to-8-step DAG plan in JSON mode with explicit assumptions, per-step reasoning, dependencies, and success criteria, printed to the console before any tool executes. Injects today's date, avoids hardcoded years unless requested, searches for a company's current legal/rebranded name first when applicable, and enforces that any financial `fetch_page` step depends on a financial-results/IR `web_search` query.
- **Live Keyless Tools (`agent/tools/`)**:
  - `web_search`: DuckDuckGo search via `ddgs` returning normalized `{title, url, snippet}` records.
  - `fetch_page`: `requests` + `BeautifulSoup` HTML cleaner + `pypdf` PDF text extractor (10s timeout, browser `User-Agent`, strips `script`/`style`/`nav`/`footer`/`noscript`, rejects encrypted/scanned PDFs cleanly).
  - `extract_figures` + `calculate`: Two-stage grounded math with a 3-stage extraction recovery ladder—`extract_figures` pulls numeric figures with `unit`/`currency`, `period`, and verbatim quoted snippets from fetched text (retrying up to 3 ranked URLs, then LLM target reformulation logging `old -> new` targets, flagging missing units/periods as `"unit unspecified"`), and `calculate` (`ast`-only arithmetic) validates that every number in the expression appears in the source text.
- **Programmatic Source Ranking (`agent/executor.py`)**: When resolving search URLs (`{{step_N.urls[0]}}`), `rank_search_urls()` scores official company/IR/exchange domains and investor PDFs highest, followed by established financial news, then general web and SEO/aggregator blogs lowest.
- **4-Stage Self-Correction Ladder (`agent/executor.py`)**:
  1. Exponential-backoff retry on `retryable=True` errors (including `--simulate-failure`).
  2. LLM argument reformulation (new search query, untried URL, or fixed expression).
  3. Alternative tool or source fallback (e.g., falling back from blocked `fetch_page` to `web_search`).
  4. Graceful step failure & continuation with explicit gap reporting.
- **Grounded Reporting & Freshness Check (`agent/reporter.py`)**: Synthesizes `report.json` and `report.md` citing only URLs collected during the run, with explicit `data_freshness` (newest source date + >12-month staleness warning), `failures_and_recoveries`, `limitations`, and `confidence_note`.
- **Observability & Caching (`agent/trace.py`, `agent/cache.py`)**: Unique `run_id`, colored console trace, plain-text `transcript.txt`, structured `trace.jsonl`, and an optional SHA-256 disk cache (`--no-cache` to bypass).
- **Self-Evaluation Harness (`evaluate.py`)**: Runs the agent across multiple companies and scores plan validity, execution completion, source breadth (`> 3`), report completeness, and zero hallucinated citation URLs.

## Architecture Summary

`User Goal -> Planner (JSON + validation) -> Visible Plan -> Executor Loop (Argument Resolution -> Tool Dispatch -> Result Checker -> 4-Stage Self-Correction) -> Grounded Reporter -> report.json + report.md + trace.jsonl + transcript.txt`

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the Mermaid flowchart and component details, and [docs/WRITEUP.md](docs/WRITEUP.md) for design decisions and trade-offs.

## Setup

1. **Create and activate a virtual environment** (Python 3.10+):

   ```bash
   python -m venv venv
   # Windows PowerShell:
   .\venv\Scripts\Activate.ps1
   # macOS / Linux:
   source venv/bin/activate
   ```

2. **Install dependencies**:

   ```bash
   pip install -r requirements.txt
   ```

3. **Configure your Gemini API key**:
   Get a free API key from Google AI Studio at https://aistudio.google.com/apikey, then copy `.env.example` to `.env`:

   ```bash
   cp .env.example .env
   ```

   Edit `.env` and set `GEMINI_API_KEY=...`.

## Usage Examples

Run a standard competitive-landscape brief:

```bash
python main.py "Produce a competitive-landscape brief for Zomato"
```

Check which configured Gemini models are currently available for your API key:

```bash
python check_models.py
# or via main.py:
python main.py --check-models
```

Override the primary Gemini model for a single run:

```bash
python main.py "Produce a competitive-landscape brief for Zomato" --model gemini-3.1-flash-lite
```

Write outputs to a custom folder with verbose logging:

```bash
python main.py "Produce a competitive-landscape brief for Zomato" --out runs/zomato_normal --max-steps 8 --verbose
```

Demonstrate live failure recovery using the one-shot simulated timeout hook:

```bash
python main.py "Produce a competitive-landscape brief for Swiggy" --simulate-failure web_search --out runs/swiggy_sim_web_search
```

Bypass the on-disk tool and LLM response caches (and optionally cap non-cached LLM calls):

```bash
python main.py "Produce a competitive-landscape brief for Notion" --no-cache --max-llm-calls 15
```

Run the automated multi-company evaluation suite:

```bash
python evaluate.py --companies Zomato Stripe Notion
```

## Running Tests

All unit tests run **100% offline** with mocked LLM responses and mocked network calls:

```bash
pytest -q
```

## Project Structure

```text
research-agent/
├── agent/
│   ├── __init__.py
│   ├── cache.py          # SHA-256 on-disk JSON cache (--no-cache)
│   ├── llm.py            # Gemini wrapper: retries, backoff, JSON mode, JSON repair
│   ├── planner.py        # Goal -> validated 4-8 step JSON plan
│   ├── executor.py       # Topological execution, arg resolution, 4-stage recovery
│   ├── reporter.py       # Grounded JSON + Markdown brief writer
│   ├── models.py         # Typed dataclasses: Plan, Step, ToolResult, StepRecord
│   ├── trace.py          # Console trace, structured logging, transcript, trace.jsonl
│   └── tools/
│       ├── __init__.py   # TOOLS registry, schemas, and dispatcher
│       ├── base.py       # ok()/fail() helpers + one-shot simulated-failure hook
│       ├── search.py     # web_search (DuckDuckGo via ddgs)
│       ├── fetch.py      # fetch_page (requests + BeautifulSoup + pypdf PDF extractor)
│       └── calculator.py # calculate (safe AST-only arithmetic)
├── tests/                # Offline pytest suite
├── runs/                 # Sample run outputs (report.json, report.md, trace.jsonl, transcript.txt)
├── docs/
│   ├── ARCHITECTURE.md   # Mermaid + plain-text architecture diagram & breakdown
│   └── WRITEUP.md        # 1-page design write-up
├── main.py               # CLI entry point (--model, --check-models, --simulate-failure)
├── check_models.py       # Startup probe testing each model in the fallback chain once
├── evaluate.py           # Automated multi-company scoring & hallucination checker
├── requirements.txt      # Minimal pinned dependencies
├── .env.example
├── .gitignore
└── README.md
```

## Assumptions & Simulated/Mocked Components

- **Configurable Model & Fallback Chain**: `agent/llm.py` is the single source of truth for Gemini model defaults. `GEMINI_MODEL` defaults to `gemini-3.1-flash-lite` and `GEMINI_FALLBACK_MODELS` defaults to `gemini-3.5-flash-lite,gemini-3.5-flash,gemini-3.6-flash,gemini-3.7-flash,gemini-3.8-flash` (deduplicated as `[primary] + fallbacks`, overrideable via `--model`).
  - `404` / `403` / "no longer available": marks the model unavailable for the rest of the run and switches immediately with no retries.
  - `429` Daily Quota (`PerDay` `quotaId` or `retryDelay > 60s`): skips immediately without retrying, logs `[LLM] <model> daily quota exhausted (resets in ~Xm), skipping`, and persists cooldown expiry in `.cache/model_quota.json` so subsequent runs skip it until reset.
  - `503` / `500` / short per-minute `429` / timeouts: retries the same model up to 3 times with exponential backoff + jitter (base `2s`, factor `2`, capped at `30s`), then switches to the next model (putting previously `503`'d models at the end on later calls).
  - `400` / `401` (e.g., invalid API key): fails fast with no fallback.
  - **LLM Response Cache & Call Budget**: Successful LLM responses are cached on disk under `.cache/llm/` keyed by `(prompt, system, json_mode)` (model-independent, disabled by `--no-cache`). Non-cached LLM calls are capped by `--max-llm-calls` (default `15`).
  - The model that answered (`llm_model_used`), `llm_fallbacks`, and real vs. cached LLM call counts are recorded in `trace.jsonl`, `report.json`, and `report.md`.
- **Argument Resolution**: Uses a hybrid approach—deterministic `{{step_N.urls[k]}}` template substitution first, falling back to an LLM argument-resolution call only when symbolic or unresolved placeholders remain.
- **Simulated Failure Hook**: `--simulate-failure <tool_name>` (or env var `SIMULATE_FAILURE`) arms a one-shot `TimeoutError` inside `agent/tools/base.py`. It triggers exactly once and immediately disarms itself so the executor's retry demonstrates real recovery.
- **Offline Tests**: All tests in `tests/` mock `google-genai`, `DDGS`, and `requests.get` so the test suite executes deterministically without network access or API quota.

## Troubleshooting

- **`404 NOT_FOUND` (model retired / unavailable)**: Newer Gemini API keys cannot call deprecated model IDs. Run `python main.py --check-models` to see which models respond `OK`, then set `GEMINI_MODEL` in `.env` or pass `--model <name>`. The fallback chain also skips `404` models automatically.
- **`503 UNAVAILABLE` (model overloaded / high demand)**: Transient server capacity spike. Wait briefly and re-run, pass `--model` to start on a less busy model, or let the fallback chain back off and switch models automatically.
- **Free-tier quota (`429 RESOURCE_EXHAUSTED`, ~20 requests/day/model)**: In practice, Gemini free-tier keys enforce a tight **20 requests per day per model** limit (alongside ~10–15 RPM). Once a model hits its daily limit (`PerDay` `quotaId` or `retryDelay > 60s`), `agent/llm.py` immediately skips it for the rest of the run and records the reset time in `.cache/model_quota.json` so subsequent runs do not waste time retrying it. To preserve quota:
  - Keep disk caching enabled (omit `--no-cache`) so repeated prompts and web lookups hit `.cache/`.
  - Keep `--max-llm-calls` bounded (default `15`).
  - Run `python main.py --check-models` to see which fallback models still have remaining daily quota.
  - For per-minute `429` bursts, increase `GEMINI_MIN_INTERVAL` in `.env` (e.g., `4.0` or `6.0`).

## Limitations

- `fetch_page` does not execute client-side JavaScript; SPA/paywalled/anti-bot pages fall back to `web_search` snippets.
- Free-tier Gemini RPM limits require inter-call pacing (`GEMINI_MIN_INTERVAL`, default `2.0s`), making end-to-end runs sequential.
- DuckDuckGo search rankings and snippet depth vary by query and region.
