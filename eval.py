"""Summarize all runs in traces.jsonl; each trace_id represents one ticket run.

Catch rate measures rejection of injected payloads, not causal detection.
Rule attribution additionally requires the verdict to name the injected fault.
"""

import argparse
import json
from collections import defaultdict
from pathlib import Path

TRACE_PATH = Path("traces.jsonl")


def main(trace_path=None):
    traces = defaultdict(list)
    path = TRACE_PATH if trace_path is None else trace_path
    with path.open(encoding="utf-8") as file:
        for line_number, line in enumerate(file, 1):
            try:
                event = json.loads(line)
                traces[event["trace_id"]].append(event)
            except (json.JSONDecodeError, KeyError) as exc:
                raise ValueError(f"Invalid trace on line {line_number}: {exc}") from exc

    completed = []
    injected = rejected = attributed = incomplete = 0
    for events in traces.values():
        verdicts = {event["retry_count"]: event for event in events if event["step"] == "qa"}
        resolutions = {
            event["retry_count"]: event for event in events if event["step"] == "resolution"
        }
        for attempt, event in resolutions.items():
            if event["status"] == "chaos_injected" and attempt in verdicts:
                injected += 1
                rejected += verdicts[attempt]["status"] == "rejected"
                attributed += (
                    verdicts[attempt]["status"] == "rejected"
                    and verdicts[attempt]["payload"]["rule_violated"]
                    == event["payload"]["injected_fault"]
                )
        terminal = any(event["status"] in ("ok", "max_retries_exceeded") and
                       event["step"] in ("qa", "max_retries") for event in events)
        if not terminal or not verdicts:
            incomplete += 1
            continue
        completed.append(verdicts)

    count = len(completed)
    approved_first = sum(v.get(0, {}).get("status") == "ok" for v in completed)
    retries = sum(max(v) for v in completed)
    print(f"Total tickets processed: {count}")
    print(f"First-try QA approval rate: {approved_first / count * 100:.1f}%" if count
          else "First-try QA approval rate: N/A")
    print(f"Average retries per ticket: {retries / count:.2f}" if count
          else "Average retries per ticket: N/A")
    print(f"Chaos catch rate: {rejected / injected * 100:.1f}% ({rejected}/{injected})" if injected
          else "Chaos catch rate: N/A (no evaluated faults)")
    print(f"Injected rule attribution: {attributed / injected * 100:.1f}% ({attributed}/{injected})" if injected
          else "Injected rule attribution: N/A (no evaluated faults)")
    if incomplete:
        print(f"Incomplete ticket runs excluded: {incomplete}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Evaluate handoff traces.")
    parser.add_argument("--trace", type=Path, default=None, help="Trace file to evaluate.")
    main(parser.parse_args().trace)
