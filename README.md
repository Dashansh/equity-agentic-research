# Equity Agentic Research

An LLM pipeline that reads a full earnings call transcript and produces an evidence-backed research
packet: summary, signals, risks, catalysts and a trade hypothesis, where every claim cites quotes from the call.

The interesting parts aren't the extraction itself. They are what sits around it:

- **Guardrails on every run**: each quote is checked against the transcript (deterministic string match), and
  an LLM judge checks whether the quotes actually support each claim.
- **Observability**: every LLM call is logged to SQLite with tokens, cache hits, cost, latency and errors.
- **An eval framework**: synthetic transcripts with planted facts and traps (known answers), plus real
  transcripts scored without labels; model and prompt versions compared side by side.
- **Human review**: analysts accept or reject each item in the UI, and the Reviews page compares their
  decisions with the automatic judge.

## Quick start

```bash
python -m pip install -r requirements.txt
# ANTHROPIC_API_KEY must be set in your environment
python -m streamlit run app.py
```

> **Windows:** if `streamlit run` says it "was blocked by your organization's Device Guard policy", Smart App
> Control is blocking the unsigned `streamlit.exe` launcher that pip creates. `python -m streamlit run app.py`
> runs the same thing through the signed Python interpreter and is not blocked.

Pick a company (685 S&P 500 names, 2005–2025) and a quarter, then click **Run analysis**. The first launch
builds a small local index of the transcript dataset (~20 seconds, one time).

CLI:

```bash
python run.py --ticker AAPL --year 2024 --quarter 4                # fetch from the dataset
python run.py --ticker XYZ --transcript data/transcript.txt --period 2025Q4   # local file
```

Evals:

```bash
python -m evals.run --models claude-haiku-5-5 --prompt-versions v1 v2 --set all
python -m evals.run --models claude-haiku-5-5 claude-sonnet-5-5 --set all
```

Tests (no network, no API calls): `python -m pytest tests -q`

## How it works

```mermaid
flowchart LR
    UI[Streamlit UI] --> P[run_analysis]
    CLI[run.py] --> P
    EV[evals/run.py] --> P
    P --> I[ingest<br/>full transcript, no truncation]
    I --> S[signals<br/>writes prompt cache]
    S --> R[risks]
    S --> C[catalysts]
    R --> Y[synthesis]
    C --> Y
    Y --> V[verify<br/>quote grounding + judge]
    V --> DB[(SQLite)]
    P -. every LLM call .-> DB
```

| Piece | File | Notes |
|---|---|---|
| Transcript data | `src/transcripts.py` | HF dataset `kurry/sp500_earnings_transcripts` (MIT). Reads Parquet over HTTP range requests: a ~1MB metadata index once, then only the row group holding the requested call. Cached in SQLite. |
| Pipeline | `src/graph.py`, `src/agents.py` | LangGraph. Risks and catalysts run in parallel after signals. |
| LLM client | `src/llm.py` | Anthropic SDK. Structured output through named tools, validated with Pydantic. Records tokens, cache reads/writes, cost, latency, request id and errors for every call. |
| Guardrails | `src/grounding.py`, `src/verify.py` | Quote matching (exact, then fuzzy ≥ 0.90 with RapidFuzz; ellipsis-split quotes must match every part). Batched claim-support judge. |
| Storage | `src/db.py` | `transcripts`, `periods`, `runs`, `llm_calls`, `items`, `reviews`, `eval_runs`, `eval_results`. |
| UI | `app.py`, `ui/` | Analyze, Runs & Monitoring, Evals, Analyst Reviews. |
| Evals | `evals/` | Planted-fact case generator, runner, metrics, reports. |

### Models and cost

Default model is **Claude Haiku 5.5** ($0.10 / $0.50 per million input/output tokens). A full call
(~50K characters, ~17K tokens) costs under a cent. **Claude Sonnet 5.5** is the comparison model in evals.

**Prompt caching:** the transcript sits in a cached system block shared by all four agents, so it is
paid in full once and read from cache (10% price) three times. Getting it to hit took one fix: structured-output
schemas are rendered before the system prompt, so each agent's different schema changed the prefix and
the cache never hit. Switching to an identical tool list on every call (each agent calls its own
`submit_*` tool) made the prefix identical. Result on the same Apple call: **$0.0118 → $0.0070 per run (−41%)**,
**37s → 28s**.

## Evaluation

| Config (final pass) | Fact recall | Trap hits | Judge: supported (planted / real) | Cost per real call |
|---|---|---|---|---|
| Haiku 5.5 · prompt v1 | 95.0% | 0/8 | 46% / 38% | $0.0061 |
| **Haiku 5.5 · prompt v2 (default)** | **97.5%** | **0/8** | **53% / 60%** | **$0.0058** |
| Sonnet 5.5 · prompt v2 | 97.5% | 1/8 | 48% / 38% | $0.1076 |

Failure analysis (schema crash → strict tools, citation gaps → prompt v2, a made-up quote caught by the
grounding check, an analyst question taken as fact) is in [docs/eval-findings.md](docs/eval-findings.md).

| Metric | What it measures | How |
|---|---|---|
| fact_recall | Did we find the facts that matter? | Planted cases only. Sonnet 5.5 matches extracted items to gold facts. |
| trap_hits | Did we report something management denied? | Planted cases only. |
| grounding_rate | Are quotes real? | Deterministic string match against the transcript. |
| support_rate / unsupported_rate | Do the quotes back the claim? | Sonnet 5.5 judge, fixed across runs. |
| cost, latency p50/p95 | Is it affordable and fast? | From the call log. |

The judge and matcher use a fixed model so the measuring instrument doesn't change when the model under
test changes.

## Limits

- Transcript-only: no prices, filings or news.
- Dataset ends in 2025.
- The judge is itself an LLM; its agreement with analyst reviews is tracked on the Reviews page rather than assumed.
- Planted cases are synthetic (written by Sonnet 5.5); real cases have no labels, so they only get label-free metrics.

More detail: [docs/architecture.md](docs/architecture.md)
