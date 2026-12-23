"""Central configuration: models, pricing, paths."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.environ.get("EQUITY_DB_PATH", ROOT / "data" / "app.db"))
LOG_PATH = Path(os.environ.get("EQUITY_LOG_PATH", ROOT / "logs" / "app.log"))

# USD per million tokens. Haiku 5.5 doubles its rates for prompts over 100K tokens.
MODELS: dict[str, dict] = {
    "claude-haiku-5-5": {
        "label": "Claude Haiku 5.5 (cheap)",
        "input": 0.10,
        "output": 0.50,
        "long_threshold": 100_000,
        "long_input": 0.50,
        "long_output": 2.50,
    },
    "claude-sonnet-5-5": {
        "label": "Claude Sonnet 5.5",
        "input": 2.00,
        "output": 10.00,
    },
}
DEFAULT_MODEL = "claude-haiku-5-5"
DEFAULT_JUDGE_MODEL = "claude-haiku-5-5"
MATCHER_MODEL = "claude-sonnet-5-5"

CACHE_WRITE_MULT = 1.25
CACHE_READ_MULT = 0.10

# Rough chars-per-token used only for the "too big for the context window" guard.
CHARS_PER_TOKEN = 3.5
MAX_INPUT_TOKENS = 900_000


def cost_usd(
    model: str,
    input_tokens: int,
    output_tokens: int,
    cache_write_tokens: int = 0,
    cache_read_tokens: int = 0,
) -> float:
    """Cost of one call. `input_tokens` excludes cached tokens (as the API reports it)."""
    p = MODELS[model]
    prompt_total = input_tokens + cache_write_tokens + cache_read_tokens
    in_rate, out_rate = p["input"], p["output"]
    if "long_threshold" in p and prompt_total > p["long_threshold"]:
        in_rate, out_rate = p["long_input"], p["long_output"]
    return (
        input_tokens * in_rate
        + cache_write_tokens * in_rate * CACHE_WRITE_MULT
        + cache_read_tokens * in_rate * CACHE_READ_MULT
        + output_tokens * out_rate
    ) / 1_000_000
