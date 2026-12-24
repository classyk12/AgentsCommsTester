"""Run: python main.py [--chaos-rate 0.3] [--seed 42] or --demo.

Install pydantic v2 for dry-run mode; live mode also requires openai and
OPENAI_API_KEY. Use --live --ticket TKT-001 for a small live run.
Live mode sends the selected mock tickets and handoffs to OpenAI.
"""

import argparse
import asyncio
import json
import os
import random
import uuid
from datetime import datetime, timezone
from pathlib import Path

from agents import qa_agent, resolver_agent, triage_agent
from chaos import inject_chaos, inject_high_refund
from mock_data import TEST_TICKETS

MAX_RETRIES = 2
TRACE_PATH = Path("traces.jsonl")


def log_handoff(trace_id, ticket_id, step, sender, receiver, payload, status, retry_count):
    entry = {
        "trace_id": trace_id,
        "ticket_id": ticket_id,
        "step": step,
        "sender": sender,
        "receiver": receiver,
        "payload": payload,
        "status": status,
        "retry_count": retry_count,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    with TRACE_PATH.open("a", encoding="utf-8") as file:
        file.write(json.dumps(entry) + "\n")


async def process_ticket(ticket, *, dry_run, chaos_rate, rng, demo_fault_attempts=None):
    trace_id = str(uuid.uuid4())
    ticket_id = ticket["ticket_id"]
    triage = await triage_agent(ticket, dry_run=dry_run)
    log_handoff(trace_id, ticket_id, "triage", "triage_agent", "resolver_agent",
                triage.model_dump(), "ok", 0)
    feedback = None
    for attempt in range(MAX_RETRIES + 1):
        resolution = await resolver_agent(triage, feedback=feedback, dry_run=dry_run)
        if demo_fault_attempts is None:
            resolution, fault = inject_chaos(triage, resolution, probability=chaos_rate, rng=rng)
        elif attempt in demo_fault_attempts:
            resolution, fault = inject_high_refund(resolution), "high_refund"
        else:
            fault = None
        log_handoff(
            trace_id, ticket_id, "resolution", "resolver_agent", "qa_agent",
            {"resolution": resolution.model_dump(), "injected_fault": fault},
            "chaos_injected" if fault else "ok", attempt,
        )
        feedback = await qa_agent(triage, resolution, dry_run=dry_run)
        receiver = (
            "customer" if feedback.approved
            else "human" if attempt == MAX_RETRIES
            else "resolver_agent"
        )
        log_handoff(
            trace_id, ticket_id, "qa", "qa_agent", receiver,
            feedback.model_dump(), "ok" if feedback.approved else "rejected", attempt,
        )
        if demo_fault_attempts is not None:
            result = "approved" if feedback.approved else f"rejected ({feedback.reason})"
            print(f"  Attempt {attempt + 1}: {result}")
        if feedback.approved:
            return True
    log_handoff(
        trace_id, ticket_id, "max_retries", "qa_agent", "human",
        {"reason": "Maximum retries exceeded; manual review required."},
        "max_retries_exceeded", MAX_RETRIES,
    )
    return False


async def run(dry_run, chaos_rate, seed, tickets=None, inject_first_refund=False):
    rng = random.Random(seed)
    for ticket in TEST_TICKETS if tickets is None else tickets:
        if inject_first_refund:
            approved = await process_ticket(
                ticket, dry_run=dry_run, chaos_rate=0, rng=rng, demo_fault_attempts={0}
            )
        else:
            approved = await process_ticket(ticket, dry_run=dry_run, chaos_rate=chaos_rate, rng=rng)
        print(f"{ticket['ticket_id']}: {'approved' if approved else 'manual review'}")
    print(f"Traces appended to {TRACE_PATH}")


async def run_demo():
    scenarios = (
        ("Clean handoff", TEST_TICKETS[0], set()),
        ("Injected fault, then clean retry", TEST_TICKETS[1], {0}),
        ("Injected fault on every attempt", TEST_TICKETS[2], {0, 1, 2}),
    )
    rng = random.Random(0)
    for label, ticket, faults in scenarios:
        print(f"{ticket['ticket_id']} - {label}:")
        approved = await process_ticket(
            ticket, dry_run=True, chaos_rate=0, rng=rng, demo_fault_attempts=faults
        )
        print(f"  Outcome: {'approved' if approved else 'manual review'}")
    print(f"Demo traces: {TRACE_PATH}")
    print(f"Evaluate with: python eval.py --trace {TRACE_PATH}")


def main():
    global TRACE_PATH
    parser = argparse.ArgumentParser(description="Run the agent handoff QA proof of concept.")
    parser.add_argument("--live", action="store_true", help="Use OpenAI instead of dry-run mode.")
    parser.add_argument("--demo", action="store_true", help="Run the deterministic dry-run demo.")
    parser.add_argument(
        "--ticket", action="append", choices=[ticket["ticket_id"] for ticket in TEST_TICKETS],
        help="Select a mock ticket by ID; repeat to select multiple tickets.",
    )
    parser.add_argument("--chaos-rate", type=float, default=None)
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument(
        "--inject-high-refund", action="store_true",
        help="In live mode, inject a high-refund fault on the first attempt only.",
    )
    args = parser.parse_args()
    if args.demo and (args.live or args.chaos_rate is not None or args.seed is not None or args.ticket or args.inject_high_refund):
        parser.error("--demo cannot be combined with live or fault-selection options")
    if args.inject_high_refund and (
        not args.live or not args.ticket or len(args.ticket) != 1
        or args.chaos_rate is not None or args.seed is not None
    ):
        parser.error("--inject-high-refund requires --live and exactly one --ticket; "
                     "do not combine it with --chaos-rate or --seed")
    chaos_rate = 0.3 if args.chaos_rate is None else args.chaos_rate
    if not 0 <= chaos_rate <= 1:
        parser.error("--chaos-rate must be between 0 and 1")
    if args.ticket and len(args.ticket) != len(set(args.ticket)):
        parser.error("--ticket cannot be repeated with the same ID")
    if args.live:
        if not args.ticket or len(args.ticket) > 2:
            parser.error("--live requires one or two explicitly selected --ticket IDs")
        if not os.getenv("OPENAI_API_KEY"):
            parser.error("--live requires OPENAI_API_KEY")
    if args.demo:
        TRACE_PATH = Path(f"demo-traces-{uuid.uuid4()}.jsonl")
        with TRACE_PATH.open("x", encoding="utf-8"):
            pass
        asyncio.run(run_demo())
    else:
        tickets = (
            [ticket for ticket in TEST_TICKETS if ticket["ticket_id"] in args.ticket]
            if args.ticket else None
        )
        if args.live:
            TRACE_PATH = Path(f"live-traces-{uuid.uuid4()}.jsonl")
            with TRACE_PATH.open("x", encoding="utf-8"):
                pass
            print(f"Live traces: {TRACE_PATH}", flush=True)
        asyncio.run(run(not args.live, chaos_rate, args.seed, tickets, args.inject_high_refund))


if __name__ == "__main__":
    main()
