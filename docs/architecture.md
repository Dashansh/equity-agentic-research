# Architecture

## 1. Intent

Turn a raw earnings call transcript into a structured research packet where every claim is backed by a
quote, and make quality, cost and latency measurable on every run.

## 2. Request path

1. **Entry points**: `app.py` (Streamlit), `run.py` (CLI) and `evals/run.py` all call
   `pipeline.run_analysis()`, so the same code is exercised everywhere.
2. **Transcript**: `transcripts.get_transcript()` returns from the SQLite cache, or reads one Parquet row group
   from Hugging Face (HTTP range requests), falling back to the datasets-server filter API.
3. **Run record**: a `runs` row is created with status `running`.
4. **Graph** (`graph.py`): `ingest → signals → [risks ‖ catalysts] → synthesis → verify`.
5. **Persistence**: items, metrics and the packet are saved, and the run is marked `done` (or `failed` with
   the error text). Every LLM call has already been written to `llm_calls` by the client's sink.

## 3. Agents (`agents.py`)

| Node | Output | Notes |
|---|---|---|
| ingest | `transcript_chars` | Rejects empty input; refuses (rather than truncates) anything over ~900K tokens. |
| signals | summary + 5–10 signals | First call: writes the prompt cache. |
| risks | 3–8 risks | Runs in parallel with catalysts; reads the cache. |
| catalysts | 2–6 catalysts | Reads the cache. |
| synthesis | final summary, hypothesis, confidence | Reads the cache; builds and validates `ResearchPacket`. |
| verify | items with grounding + support, metrics | Deterministic grounding, then one batched judge call. |

**Prompt structure.** `system` = analyst rules + full transcript (cached). `user` = the task for that agent.
`tools` = the same four `submit_*` tools on every call; each agent is told which one to call. Keeping tools and
system byte-identical across agents is what makes the cache hit (see README).

**Prompt versions.** `v1` is the original rules. `v2` adds a citation-completeness rule (every figure in a
claim must be in one of its quotes), added after failure analysis on real transcripts. Selected with
`prompt_version`; recorded on each run.

## 4. LLM client (`llm.py`)

- `call_tool()`: agent calls; structured output via a named tool, validated with Pydantic.
- `call()`: judge and fact-matcher calls; structured output via `messages.parse`.
- Both produce a `CallRecord` (tokens incl. cache write/read, cost, latency, status, error, request id) and
  hand it to a `sink` (the DB), on success and on failure. Failures raise `LLMError`.
- SDK retries (3) cover 429/5xx; `refusal` and `max_tokens` stop reasons are treated as errors, not parsed.
- Cost uses the pricing table in `config.py`, including Haiku's long-prompt rate above 100K tokens and cache
  write (1.25×) / read (0.1×) multipliers.

## 5. Guardrails (`grounding.py`, `verify.py`)

- **Quote grounding**: normalize (case, curly quotes, dashes, whitespace), exact substring match, else
  RapidFuzz `partial_ratio` ≥ 0.90 → `fuzzy`, else `not_found`. Quotes with an ellipsis are split and every
  part must match. Item status: `grounded` / `partial` / `ungrounded` / `no_evidence`.
- **Claim support**: one batched judge call over all items → `supported` / `partial` / `unsupported` with a reason.

## 6. Storage (`db.py`, SQLite at `data/app.db`)

`transcripts`, `periods` (index with Parquet locations), `runs`, `llm_calls`, `items`, `reviews` (one row per
item, last decision wins), `eval_runs`, `eval_results`. WAL mode; one connection per thread in the eval runner.
Structured JSON logs go to `logs/app.log`.

## 7. Evals (`evals/`)

- `specs.py`: 8 planted-fact scenarios (5 gold facts + 1 trap each) and 4 real transcripts.
- `generate_cases.py`: Sonnet 5.5 writes each synthetic transcript; every gold and trap phrase is verified
  to appear verbatim before the case is saved.
- `run.py`: runs (model × prompt version × case set), 4 cases in parallel; judge and matcher fixed to Sonnet 5.5.
- `metrics.py`: fact recall, trap hits, nearest-rank percentiles.
- Reports: `evals/reports/*.md`; also browsable on the Evals page.

## 8. Testing

`tests/` uses a `FakeLLM` and monkeypatched HTTP. Covered: cost math, DB lifecycle and review upsert, LLM
error recording, quote grounding edge cases, full pipeline (happy path, no truncation, identical cached
prefix across agents, failure marking), transcript fetch, cache and fallbacks, eval metric math.
