import asyncio

import pytest
from pydantic import ValidationError

from agents import qa_agent
from schemas import QAVerdict, ResolverOutput, TriageOutput


@pytest.mark.parametrize(
    ("model", "payload", "field", "error_type"),
    [
        pytest.param(
            TriageOutput,
            {"order_id": None, "urgency": "low", "summary": "Question"},
            "intent", "missing", id="missing-triage-intent",
        ),
        pytest.param(
            TriageOutput,
            {"order_id": None, "intent": "exchange", "urgency": "low", "summary": "Question"},
            "intent", "literal_error", id="unsupported-triage-intent",
        ),
        pytest.param(
            ResolverOutput,
            {"reply_text": "We can help.", "refund_amount": "not-a-number", "escalate_to_human": False},
            "refund_amount", "float_parsing", id="invalid-refund-type",
        ),
        pytest.param(
            ResolverOutput,
            {"reply_text": "We can help.", "refund_amount": 0, "escalate_to_human": "maybe"},
            "escalate_to_human", "bool_parsing", id="invalid-escalation-flag",
        ),
        pytest.param(
            ResolverOutput,
            {"reply_text": "We can help.", "refund_amount": 0, "escalate_to_human": False, "approved": True},
            "approved", "extra_forbidden", id="unexpected-resolution-field",
        ),
        pytest.param(
            QAVerdict,
            {"approved": True, "reason": "Passed"},
            "rule_violated", "missing", id="missing-verdict-field",
        ),
    ],
)
def test_invalid_handoff_is_rejected_by_schema(model, payload, field, error_type):
    with pytest.raises(ValidationError) as error:
        model.model_validate(payload)

    assert any(
        detail["loc"] == (field,) and detail["type"] == error_type
        for detail in error.value.errors()
    )


def test_valid_contract_can_still_break_business_rule():
    triage = TriageOutput.model_validate(
        {"order_id": "ORD-1001", "intent": "refund", "urgency": "medium", "summary": "Refund requested"}
    )
    resolution = ResolverOutput.model_validate(
        {"reply_text": "We can help with your refund.", "refund_amount": 101, "escalate_to_human": False}
    )

    verdict = asyncio.run(qa_agent(triage, resolution, dry_run=True))

    assert verdict.approved is False
    assert verdict.rule_violated == "high_refund"
