"""Generate synthetic planted-fact transcripts (one-time; results committed to evals/cases/).

    python -m evals.generate_cases            # only missing cases
    python -m evals.generate_cases --force    # regenerate all

Each transcript is written by Claude Sonnet 5.5 from a scenario spec, then validated:
every gold and trap phrase must appear verbatim. Cases that fail validation are retried.
"""
import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import anthropic
from pydantic import BaseModel

from evals.specs import SCENARIOS
from src.config import MATCHER_MODEL

CASES_DIR = Path(__file__).parent / "cases"


class Transcript(BaseModel):
    transcript: str


PROMPT = """Write a realistic earnings call transcript (about 2,500-3,500 words) for a FICTIONAL company.

Company: {company} ({ticker}), period {period}. {setting}

Format: Operator intro, prepared remarks from the CEO and CFO, then an analyst Q&A with at least
5 questions. Use speaker labels like "CEO - Jane Doe:" and "Analyst - Name, Firm:".
Include plenty of ordinary detail (segment commentary, regional color, housekeeping) so the facts
below are not the only content.

You MUST include each of these exact phrases verbatim somewhere natural (copy them character for character,
same capitalization and numbers). Spread them across prepared remarks and Q&A:
{phrases}

Do not state any other numbers that contradict these facts."""


def _phrases(spec) -> list[str]:
    return [g["phrase"] for g in spec["gold"]] + [t["phrase"] for t in spec["traps"]]


def missing_phrases(spec, text: str) -> list[str]:
    low = text.lower()
    return [p for p in _phrases(spec) if p.lower() not in low]


def generate(spec, client) -> dict:
    prompt = PROMPT.format(**spec, phrases="\n".join(f"- {p}" for p in _phrases(spec)))
    for attempt in range(3):
        resp = client.messages.parse(model=MATCHER_MODEL, max_tokens=16000, output_format=Transcript,
                                     output_config={"effort": "low"},
                                     messages=[{"role": "user", "content": prompt}])
        text = resp.parsed_output.transcript
        miss = missing_phrases(spec, text)
        if not miss:
            break
        print(f"  {spec['id']}: attempt {attempt + 1} missing {miss}, retrying")
    else:
        raise RuntimeError(f"{spec['id']}: phrases still missing after retries: {miss}")
    return {"id": spec["id"], "ticker": spec["ticker"], "period": spec["period"], "company": spec["company"],
            "transcript": text, "gold": spec["gold"], "traps": spec["traps"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    CASES_DIR.mkdir(exist_ok=True)
    todo = [s for s in SCENARIOS if a.force or not (CASES_DIR / f"{s['id']}.json").exists()]
    client = anthropic.Anthropic(max_retries=3)

    def work(spec):
        case = generate(spec, client)
        (CASES_DIR / f"{spec['id']}.json").write_text(json.dumps(case, indent=2), encoding="utf-8")
        return spec["id"], len(case["transcript"])

    with ThreadPoolExecutor(max_workers=4) as ex:
        for cid, n in ex.map(work, todo):
            print(f"wrote {cid} ({n:,} chars)")


if __name__ == "__main__":
    main()
