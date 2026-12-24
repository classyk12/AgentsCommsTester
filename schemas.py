from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict


class TriageOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: Optional[str]
    intent: Literal["refund", "status", "complaint", "other"]
    urgency: Literal["low", "medium", "high"]
    summary: str


class ResolverOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reply_text: str
    refund_amount: float
    escalate_to_human: bool


class QAVerdict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    approved: bool
    reason: str
    rule_violated: Optional[str]
