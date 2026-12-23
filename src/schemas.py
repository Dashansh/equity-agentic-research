"""Pydantic contracts for agent outputs and the final research packet."""
from typing import List, Literal

from pydantic import BaseModel, Field


class EvidenceSpan(BaseModel):
    quote: str = Field(..., description="Short quote copied word-for-word from the transcript")
    reason: str = Field(..., description="Why this quote supports the claim")


class Signal(BaseModel):
    name: str = Field(..., description="Short label, e.g. 'Guidance Raised', 'Margin Pressure'")
    direction: Literal["positive", "negative", "neutral"]
    magnitude: str = Field(..., description="Stated figure, e.g. '+5% YoY', '100bps'; empty string if not stated")
    confidence: float = Field(..., description="0.0 to 1.0")
    evidence: List[EvidenceSpan]


class RiskItem(BaseModel):
    category: str = Field(..., description="Macro/Regulatory/Competition/Execution/FX/Supply Chain/etc")
    description: str
    severity: Literal["low", "medium", "high"]
    confidence: float = Field(..., description="0.0 to 1.0")
    evidence: List[EvidenceSpan]


class Catalyst(BaseModel):
    description: str
    horizon: Literal["near-term", "1-2 quarters", "1y+"]
    confidence: float = Field(..., description="0.0 to 1.0")
    evidence: List[EvidenceSpan]


class SignalsOut(BaseModel):
    summary: str = Field(..., description="3-5 sentence summary of the call")
    signals: List[Signal]


class RisksOut(BaseModel):
    risks: List[RiskItem]


class CatalystsOut(BaseModel):
    catalysts: List[Catalyst]


class SynthesisOut(BaseModel):
    summary: str
    trade_hypothesis: str = Field(..., description="High-level hypothesis; no promises of returns")
    overall_confidence: float = Field(..., description="0.0 to 1.0")


class ResearchPacket(BaseModel):
    ticker: str
    quarter: str
    summary: str
    signals: List[Signal]
    risks: List[RiskItem]
    catalysts: List[Catalyst]
    trade_hypothesis: str
    overall_confidence: float = Field(..., ge=0.0, le=1.0)


class SupportVerdict(BaseModel):
    item_number: int
    verdict: Literal["supported", "partial", "unsupported"]
    reason: str = Field(..., description="One sentence")


class JudgeOutput(BaseModel):
    verdicts: List[SupportVerdict]
