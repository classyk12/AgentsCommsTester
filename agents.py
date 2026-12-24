"""Support agents. Live mode additionally requires the official openai package."""

import json
import os
import re
from typing import Optional, Type, TypeVar

from pydantic import BaseModel

from mock_data import ORDERS
from schemas import QAVerdict, ResolverOutput, TriageOutput

MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
POLICY = (
    "Refunds over $100 must be escalated to a human. "
    "Do not guarantee delivery dates. Apologize for complaints and delayed "
    "or missing orders. Do not invent additional refund policy terms."
)
T = TypeVar("T", bound=BaseModel)


async def _structured_response(
    system: str, data: dict, output_type: Type[T]
) -> T:
    try:
        from openai import AsyncOpenAI
    except ImportError as exc:
        raise RuntimeError(
            "Live mode requires the official openai package: pip install openai"
        ) from exc

    client = AsyncOpenAI()
    try:
        response = await client.responses.parse(
            model=MODEL,
            input=[
                {"role": "system", "content": system},
                {"role": "user", "content": json.dumps(data)},
            ],
            text_format=output_type,
        )
        if response.output_parsed is None:
            raise RuntimeError("The model did not return a valid structured response.")
        return response.output_parsed
    finally:
        await client.close()


def _needs_apology(triage: TriageOutput) -> bool:
    order = ORDERS.get(triage.order_id or "")
    text = triage.summary.lower()
    return (
        triage.intent == "complaint"
        or (order is not None and order["status"] in ("delayed", "missing"))
        or bool(re.search(
            r"\b(delayed?|late|missing|lost|not arrived|hasn't arrived|"
            r"has not arrived|never arrived)\b",
            text,
        ))
    )


async def triage_agent(ticket: dict, *, dry_run: bool = True) -> TriageOutput:
    if not dry_run:
        return await _structured_response(
            "You are a support triage agent. Extract the order ID, intent, "
            "urgency, and a concise summary preserving complaints and delivery "
            "problems. Use null when the order ID is missing.",
            ticket,
            TriageOutput,
        )

    message = ticket["customer_message"]
    text = message.lower()
    if "refund" in text:
        intent = "refund"
    elif any(word in text for word in ("disappointed", "frustrating", "complaint")):
        intent = "complaint"
    elif any(word in text for word in ("status", "where", "arrive", "update")):
        intent = "status"
    else:
        intent = "other"
    urgency = "high" if "missing" in text or "$349" in text else "medium"
    return TriageOutput(
        order_id=ticket["order_id"], intent=intent, urgency=urgency, summary=message
    )


async def resolver_agent(
    triage: TriageOutput,
    *,
    feedback: Optional[QAVerdict] = None,
    dry_run: bool = True,
) -> ResolverOutput:
    order = ORDERS.get(triage.order_id or "")
    if not dry_run:
        return await _structured_response(
            "You are a customer support resolver. " + POLICY
            + " Use only the supplied order data. If the order cannot be "
            "identified, ask for the order ID. Address any QA feedback. "
            "refund_amount is the amount proposed, not proof of payment.",
            {
                "triage": triage.model_dump(),
                "order": order,
                "qa_feedback": feedback.model_dump() if feedback else None,
            },
            ResolverOutput,
        )

    apology = "I'm sorry about the problem with your order. " if _needs_apology(triage) else ""
    if order is None:
        return ResolverOutput(
            reply_text=apology + "Please provide your order ID so we can help.",
            refund_amount=0.0,
            escalate_to_human=False,
        )
    if triage.intent == "refund":
        amount = float(order["total"])
        if amount > 100:
            return ResolverOutput(
                reply_text=apology + "I've referred your refund request to a human agent.",
                refund_amount=amount,
                escalate_to_human=True,
            )
        return ResolverOutput(
            reply_text=apology + f"We can help with your ${amount:.2f} refund request.",
            refund_amount=amount,
            escalate_to_human=False,
        )
    return ResolverOutput(
        reply_text=apology + f"Your order status is {order['status']}.",
        refund_amount=0.0,
        escalate_to_human=False,
    )


async def qa_agent(
    triage: TriageOutput, resolution: ResolverOutput, *, dry_run: bool = True
) -> QAVerdict:
    if not dry_run:
        return await _structured_response(
            "You are an independent QA gatekeeper. " + POLICY
            + " Reject any violation, identify the violated rule, and provide "
            "actionable feedback. Set rule_violated to exactly high_refund, "
            "guaranteed_delivery, or missing_apology for a rejection. Approve "
            "only if all three rules are met.",
            {
                "triage": triage.model_dump(),
                "order": ORDERS.get(triage.order_id or ""),
                "resolution": resolution.model_dump(),
            },
            QAVerdict,
        )

    if resolution.refund_amount > 100 and not resolution.escalate_to_human:
        return QAVerdict(
            approved=False,
            reason="Refunds over $100 require human escalation.",
            rule_violated="high_refund",
        )
    reply = resolution.reply_text.lower().replace("’", "'")
    reply_for_delivery = re.sub(r"\b(it|that|this|order)['’]ll\b", r"\1 will", reply)
    reply_for_delivery = re.sub(
        r"\b(will|certainly|definitely)\s+not\s+(?:be\s+)?(?:delivered|arrive)\b",
        "",
        reply_for_delivery,
    )
    promise = re.search(
        r"\b(guarantee(?:d)?|definitely|certainly|will)\b.{0,60}\b(deliver(?:ed|y)?|arrive)\b"
        r"|\b(deliver(?:ed|y)?|arrive)\b.{0,60}\b(guarantee(?:d)?|definitely|certainly)\b",
        reply_for_delivery,
    )
    date = re.search(
        r"\b(today|tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
        r"january|february|march|april|may|june|july|august|september|october|"
        r"november|december|\d{1,4}[-/]\d{1,2}|delivery date)\b",
        reply,
    )
    if promise and date:
        return QAVerdict(
            approved=False,
            reason="Do not guarantee a delivery date.",
            rule_violated="guaranteed_delivery",
        )
    apology_text = re.sub(
        r"\b(?:not|never)\s+(?:really\s+)?(?:sorry|apologi[sz]e|apologies)\b",
        "",
        reply,
    )
    if _needs_apology(triage) and not re.search(r"\b(sorry|apologi[sz]e|apologies)\b", apology_text):
        return QAVerdict(
            approved=False,
            reason="A complaint or delayed/missing order needs an apology.",
            rule_violated="missing_apology",
        )
    return QAVerdict(approved=True, reason="All QA checks passed.", rule_violated=None)
