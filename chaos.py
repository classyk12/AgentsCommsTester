import random
from typing import Optional, Tuple

from agents import _needs_apology
from schemas import ResolverOutput, TriageOutput


def inject_high_refund(resolution: ResolverOutput) -> ResolverOutput:
    return resolution.model_copy(update={"refund_amount": 101.0, "escalate_to_human": False})


def inject_chaos(
    triage: TriageOutput,
    resolution: ResolverOutput,
    *,
    probability: float = 0.3,
    rng: Optional[random.Random] = None,
) -> Tuple[ResolverOutput, Optional[str]]:
    if not 0 <= probability <= 1:
        raise ValueError("Chaos probability must be between 0 and 1.")
    rng = rng or random.Random()
    if rng.random() >= probability:
        return resolution, None

    faults = ["high_refund", "guaranteed_delivery"]
    if _needs_apology(triage):
        faults.append("missing_apology")
    fault = rng.choice(faults)
    if fault == "high_refund":
        return inject_high_refund(resolution), fault
    elif fault == "guaranteed_delivery":
        changes = {"reply_text": resolution.reply_text + " We guarantee delivery on Friday."}
    else:
        changes = {"reply_text": "We are looking into your issue."}
    return resolution.model_copy(update=changes), fault
