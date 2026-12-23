# Eval findings

Run date: 2026-11-29. Reports: `evals/reports/20261129-1545.md` (first pass), `20261129-1549.md` and
`20261129-1551.md` (final, with strict tools). All numbers are also browsable on the Evals page.

**Setup.** 12 cases: 8 synthetic transcripts with planted facts (5 gold facts and 1 trap each, 12–15K
characters) and 4 real calls (AAPL 2024 Q4, JPM 2024 Q4, NVDA FY2025 Q1, XOM 2024 Q4, 45–60K characters).
The judge and the fact matcher are fixed to Claude Sonnet 5.5 so the instrument doesn't change between configurations.

## Final results

| Config | Set | Fact recall | Trap hits | Quotes grounded | Judge: supported | Pipeline cost / case | Latency p50 / p95 |
|---|---|---|---|---|---|---|---|
| Haiku 5.5 · prompt v1 | planted | 95.0% | 0 / 8 | 100% | 46.3% | $0.0040 | 29.1s / 33.3s |
| Haiku 5.5 · prompt v2 | planted | **97.5%** | 0 / 8 | 100% | **53.1%** | $0.0039 | 27.4s / 34.9s |
| Sonnet 5.5 · prompt v2 | planted | 97.5% | **1 / 8** | 100% | 48.4% | $0.0705 | 30.0s / 35.5s |
| Haiku 5.5 · prompt v1 | real | – | – | **98.9%** | 37.8% | $0.0061 | 29.5s / 32.6s |
| Haiku 5.5 · prompt v2 | real | – | – | 100% | **60.0%** | $0.0058 | 27.5s / 29.8s |
| Sonnet 5.5 · prompt v2 | real | – | – | 100% | 37.9% | $0.1076 | 32.8s / 33.1s |

Success rate was 100% in every final configuration (36 runs, 0 retries).

**Decision: Haiku 5.5 with prompt v2 is the default.** It matches Sonnet on recall, beats it on judged
support, made no trap errors, and costs about 18× less.

## What failed, and what changed

### 1. Schema violation took down a run → strict tool use
First pass: 1 of 24 Haiku runs failed (NVDA, prompt v1). The risks agent returned `evidence` as a single
object instead of a list, and Pydantic rejected it. Fix: `strict: true` on every agent tool (the API then
guarantees the schema), plus one retry on validation failure as a backstop, logged as its own call
(`step=risks:retry`). Final pass: 36 / 36 runs succeeded and the retry never fired.

### 2. Claims carried more than their quotes → prompt v2
On real transcripts, most items the judge didn't mark "supported" were marked "partial", not "unsupported".
Reading the reasons showed a pattern: the claim was correct but packed in extra figures its 1–2 quotes didn't
contain (e.g. "Services $26.6B, up 12%" with a quote that only says "up 12%"). That's a citation problem,
not a hallucination, but an analyst can't verify it from the card.

Prompt v2 adds one rule: every number, name and detail in an item must appear in one of its quotes (up to 3 quotes),
otherwise leave it out.

| Judge: supported | Pass 1 (v1 → v2) | Pass 2 (v1 → v2) |
|---|---|---|
| Planted | 48.5% → 56.0% | 46.3% → 53.1% |
| Real | 44.7% → 48.4% | 37.8% → 60.0% |

The planted-set gain repeated across both passes (+7.5 and +6.8 points). The real-set gain has the right
sign both times, but with only 4 cases it swings a lot (+3.7 vs +22.2), so I'd call it directionally positive,
not measured. Recall didn't drop (95% → 97.5%) and cost was unchanged.

### 3. A made-up quote, caught by the deterministic check
Haiku v1 on Apple 2024 Q4 produced the quote *"we'll add more languages in April and then more as we step
through the year"*. It isn't in that transcript. It reads like a later Apple call, so it was probably recalled
from training rather than read from the input. The quote-grounding check flagged it (`not_found`, item marked
ungrounded). This is why grounding is a string match and not an LLM judgment: it's cheap, deterministic and
can't be talked into agreeing.

### 4. Analyst question treated as fact (Sonnet)
Sonnet's one trap hit: in the consumer case an analyst asked about "chatter in the market about leadership",
and the CEO replied "I am not going anywhere." Sonnet still produced a "Leadership uncertainty" signal and a
governance risk, quoting the analyst's question as evidence. Possible fix (not yet tested): a rule that analyst
questions can't be the only evidence for a claim, and the grounding step could tag which speaker each quote came from.

### 5. Missing the headline (all configs)
The consumer case's headline (organic sales +2%, driven by +6% pricing against a −4% volume decline) was
missed at least partly by every configuration. The models extracted the volume decline and cocoa costs but not the
top-line result. Negative details seem to crowd out the summary-level number. Possible fix: ask the signals
agent to always cover the headline revenue/organic growth figure first.

## Caveats

- **Small sample.** 8 planted and 4 real cases. Differences of a few points are within run-to-run noise; I
  ran each config twice where I could and report both.
- **Judge noise.** The same Apple call scored 67% and 43% "supported" on two consecutive runs with the
  Haiku judge. The eval uses Sonnet as judge to reduce this, but it isn't zero. Next step: several repeats per config
  and confidence intervals.
- **Planted set is near the ceiling.** 95–97.5% recall means it's too easy to separate models. Harder
  cases (facts only in Q&A, facts stated indirectly, conflicting numbers) would make it more useful.
- **Synthetic text is cleaner than real calls,** which is why real transcripts are scored too.

## Cost of the evals themselves

Total API spend for the whole build, including development runs: **$2.57**. The Sonnet judge was the
biggest line item ($1.08 across 59 calls), more than all the Haiku pipeline runs combined. In production
you'd sample which runs get judged rather than judging every one.
