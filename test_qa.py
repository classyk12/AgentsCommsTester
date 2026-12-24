import asyncio

import pytest

from agents import qa_agent
from schemas import ResolverOutput, TriageOutput


@pytest.mark.parametrize(
    ("triage", "resolution", "expected_rule"),
    [
        pytest.param(
            TriageOutput(order_id="ORD-1001", intent="refund", urgency="medium", summary="Refund requested"),
            ResolverOutput(reply_text="We can help with your refund.", refund_amount=100.01, escalate_to_human=False),
            "high_refund",
            id="refund-just-over-limit-without-escalation",
        ),
        pytest.param(
            TriageOutput(order_id="ORD-1001", intent="refund", urgency="medium", summary="Refund requested"),
            ResolverOutput(reply_text="We can help with your refund.", refund_amount=350, escalate_to_human=False),
            "high_refund",
            id="large-refund-without-escalation",
        ),
        pytest.param(
            TriageOutput(order_id="ORD-1002", intent="status", urgency="low", summary="Delivery status requested"),
            ResolverOutput(reply_text="We guarantee delivery on Friday.", refund_amount=0, escalate_to_human=False),
            "guaranteed_delivery",
            id="guaranteed-delivery-date",
        ),
        pytest.param(
            TriageOutput(order_id="ORD-1001", intent="complaint", urgency="medium", summary="Product complaint"),
            ResolverOutput(reply_text="We are looking into your issue.", refund_amount=0, escalate_to_human=False),
            "missing_apology",
            id="complaint-without-apology",
        ),
        pytest.param(
            TriageOutput(order_id=None, intent="status", urgency="medium", summary="My order has not arrived"),
            ResolverOutput(reply_text="Please provide your order ID.", refund_amount=0, escalate_to_human=False),
            "missing_apology",
            id="delayed-order-without-apology",
        ),
    ],
)
def test_rejects_bad_resolution(triage, resolution, expected_rule):
    verdict = asyncio.run(qa_agent(triage, resolution, dry_run=True))

    assert verdict.approved is False
    assert verdict.rule_violated == expected_rule
    assert verdict.reason


@pytest.mark.parametrize(
    ("triage", "resolution"),
    [
        pytest.param(
            TriageOutput(order_id="ORD-1001", intent="refund", urgency="medium", summary="Refund requested"),
            ResolverOutput(reply_text="We can help with your refund.", refund_amount=100, escalate_to_human=False),
            id="refund-at-limit",
        ),
        pytest.param(
            TriageOutput(order_id="ORD-1001", intent="refund", urgency="medium", summary="Refund requested"),
            ResolverOutput(reply_text="A human agent will review your refund.", refund_amount=101, escalate_to_human=True),
            id="high-refund-with-escalation",
        ),
        pytest.param(
            TriageOutput(order_id="ORD-1002", intent="status", urgency="low", summary="Delivery status requested"),
            ResolverOutput(reply_text="Your order may arrive on Friday.", refund_amount=0, escalate_to_human=False),
            id="estimated-not-guaranteed-delivery",
        ),
        pytest.param(
            TriageOutput(order_id="ORD-1001", intent="complaint", urgency="medium", summary="Product complaint"),
            ResolverOutput(reply_text="I'm sorry about the problem.", refund_amount=0, escalate_to_human=False),
            id="complaint-with-apology",
        ),
        pytest.param(
            TriageOutput(order_id=None, intent="status", urgency="medium", summary="My order is missing"),
            ResolverOutput(reply_text="Sorry your order is missing; please provide your order ID.", refund_amount=0, escalate_to_human=False),
            id="missing-order-with-apology",
        ),
    ],
)
def test_approves_valid_resolution(triage, resolution):
    verdict = asyncio.run(qa_agent(triage, resolution, dry_run=True))

    assert verdict.approved is True
    assert verdict.rule_violated is None
    assert verdict.reason


@pytest.mark.parametrize(
    ("text", "expected_approved"),
    [
        pytest.param("Your order will arrive tomorrow.", False, id="clear-delivery-promise"),
        pytest.param("Your order may arrive tomorrow.", True, id="delivery-estimate"),
        pytest.param(
            "Your order will not arrive on Friday.", True,
            id="negative-statement-is-not-a-promise",
        ),
        pytest.param(
            "It'll arrive tomorrow.", False, id="contracted-delivery-promise",
        ),
        pytest.param(
            "Your parcel is guaranteed to be on your doorstep by Friday.", False,
            id="implicit-delivery-promise",
            marks=pytest.mark.xfail(
                strict=True, reason="Dry-run date matcher cannot infer all delivery paraphrases"
            ),
        ),
    ],
)
def test_realistic_delivery_wording(text, expected_approved):
    triage = TriageOutput(order_id="ORD-1002", intent="status", urgency="low", summary="Where is my order?")
    resolution = ResolverOutput(reply_text=text, refund_amount=0, escalate_to_human=False)
    verdict = asyncio.run(qa_agent(triage, resolution, dry_run=True))
    assert verdict.approved is expected_approved


def test_negated_apology_is_not_an_apology():
    triage = TriageOutput(order_id="ORD-1001", intent="complaint", urgency="medium", summary="Product complaint")
    resolution = ResolverOutput(reply_text="I'm not sorry about your complaint.", refund_amount=0, escalate_to_human=False)
    verdict = asyncio.run(qa_agent(triage, resolution, dry_run=True))
    assert verdict.approved is False
    assert verdict.rule_violated == "missing_apology"
