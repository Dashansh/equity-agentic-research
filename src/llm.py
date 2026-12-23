"""Anthropic client wrapper: structured outputs + per-call cost/latency logging."""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

from pydantic import BaseModel

from .config import cost_usd

log = logging.getLogger("equity.llm")


@dataclass
class CallRecord:
    step: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_write_tokens: int = 0
    cache_read_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    status: str = "ok"
    error: str | None = None
    request_id: str | None = None


class LLMError(RuntimeError):
    def __init__(self, record: CallRecord):
        super().__init__(f"{record.step} failed: {record.error}")
        self.record = record


@dataclass
class LLMClient:
    """Wraps `anthropic.Anthropic().messages.parse`.

    `sink(record)` is called for every call (success or failure), which is how
    calls get written to SQLite. Thread-safe: parallel graph nodes share one client.
    """

    sink: Callable[[CallRecord], None] | None = None
    sdk: object | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def _client(self):
        if self.sdk is None:
            import anthropic

            self.sdk = anthropic.Anthropic(max_retries=3, timeout=300)
        return self.sdk

    def _emit(self, rec: CallRecord) -> None:
        log.info("llm_call", extra={"record": rec.__dict__})
        if self.sink:
            with self._lock:
                self.sink(rec)

    def call(
        self,
        step: str,
        model: str,
        system: list[dict],
        user: str,
        output_model: type[BaseModel],
        effort: str = "low",
        max_tokens: int = 16000,
    ) -> tuple[BaseModel, CallRecord]:
        rec = CallRecord(step=step, model=model)
        t0 = time.perf_counter()
        try:
            resp = self._client().messages.parse(
                model=model,
                max_tokens=max_tokens,
                system=system,
                messages=[{"role": "user", "content": user}],
                output_format=output_model,
                output_config={"effort": effort},
            )
            rec.latency_ms = int((time.perf_counter() - t0) * 1000)
            u = resp.usage
            rec.input_tokens = u.input_tokens or 0
            rec.output_tokens = u.output_tokens or 0
            rec.cache_write_tokens = u.cache_creation_input_tokens or 0
            rec.cache_read_tokens = u.cache_read_input_tokens or 0
            rec.request_id = getattr(resp, "_request_id", None)
            rec.cost_usd = cost_usd(model, rec.input_tokens, rec.output_tokens,
                                    rec.cache_write_tokens, rec.cache_read_tokens)
            if resp.stop_reason == "refusal":
                raise RuntimeError("model refused the request")
            if resp.stop_reason == "max_tokens":
                raise RuntimeError(f"output hit max_tokens={max_tokens}")
            parsed = resp.parsed_output
            if parsed is None:
                raise RuntimeError("no parsed output returned")
        except Exception as e:  # recorded, then re-raised as LLMError
            rec.latency_ms = rec.latency_ms or int((time.perf_counter() - t0) * 1000)
            rec.status = "error"
            rec.error = f"{type(e).__name__}: {e}"[:2000]
            self._emit(rec)
            raise LLMError(rec) from e
        self._emit(rec)
        return parsed, rec

    def call_tool(
        self,
        step: str,
        model: str,
        system: list[dict],
        user: str,
        tools: list[dict],
        tool_name: str,
        output_model: type[BaseModel],
        effort: str = "low",
        max_tokens: int = 16000,
    ) -> tuple[BaseModel, CallRecord]:
        """Structured output via a named tool, with the SAME tool list on every call.

        Why not `messages.parse`: structured-output schemas are rendered ahead of the system
        prompt, so each agent's different schema changes the prompt prefix and the cached
        transcript never gets a cache hit. Identical tools + identical system = identical prefix.

        One retry on a validation/missing-tool failure (the failed attempt is still recorded).
        """
        try:
            return self._call_tool_once(step, model, system, user, tools, tool_name, output_model,
                                        effort, max_tokens)
        except LLMError as e:
            if not e.record.error or not e.record.error.startswith(("ValidationError", "RuntimeError: model did not call")):
                raise
            log.warning("retry_after_invalid_output", extra={"record": {"step": step}})
            return self._call_tool_once(step + ":retry", model, system, user, tools, tool_name, output_model,
                                        effort, max_tokens)

    def _call_tool_once(self, step, model, system, user, tools, tool_name, output_model, effort, max_tokens):
        rec = CallRecord(step=step, model=model)
        t0 = time.perf_counter()
        try:
            resp = self._client().messages.create(
                model=model,
                max_tokens=max_tokens,
                system=system,
                tools=tools,
                tool_choice={"type": "auto"},
                messages=[{"role": "user", "content": user}],
                output_config={"effort": effort},
            )
            rec.latency_ms = int((time.perf_counter() - t0) * 1000)
            u = resp.usage
            rec.input_tokens = u.input_tokens or 0
            rec.output_tokens = u.output_tokens or 0
            rec.cache_write_tokens = u.cache_creation_input_tokens or 0
            rec.cache_read_tokens = u.cache_read_input_tokens or 0
            rec.request_id = getattr(resp, "_request_id", None)
            rec.cost_usd = cost_usd(model, rec.input_tokens, rec.output_tokens,
                                    rec.cache_write_tokens, rec.cache_read_tokens)
            if resp.stop_reason == "refusal":
                raise RuntimeError("model refused the request")
            if resp.stop_reason == "max_tokens":
                raise RuntimeError(f"output hit max_tokens={max_tokens}")
            block = next((b for b in resp.content if b.type == "tool_use" and b.name == tool_name), None)
            if block is None:
                raise RuntimeError(f"model did not call {tool_name}")
            parsed = output_model.model_validate(block.input)
        except Exception as e:
            rec.latency_ms = rec.latency_ms or int((time.perf_counter() - t0) * 1000)
            rec.status = "error"
            rec.error = f"{type(e).__name__}: {e}"[:2000]
            self._emit(rec)
            raise LLMError(rec) from e
        self._emit(rec)
        return parsed, rec
