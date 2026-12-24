# Agent handoff QA: demo walkthrough

This local proof of concept illustrates how testers can examine communication
between AI agents, not just the final answer. It uses fictional support tickets:

```text
Ticket -> Triage -> Resolver -> QA gatekeeper -> Customer or human review
                       ^              |
                       +--- retry ----+
```

In dry-run mode these are Python functions using fixed or rule-based behavior,
not calls to a language model. Live mode uses an OpenAI model for the three
agents; both modes use the same local mock orders. The LLM does not call an
order-lookup tool: Python supplies the matching order to it.

This is a self-contained example, not a plug-in that tests another application
without modification. The production questions below explain how its ideas
could be adapted to a different system.

## Run the repeatable demo

From the project directory, with Python 3.9 or later. These commands are for
macOS or Linux:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install "pydantic>=2,<3" pytest
.venv/bin/python main.py --demo
```

If `.venv` is already set up, start with the last command. The demo shows:

1. A clean handoff approved on the first attempt.
2. An injected refund fault rejected by QA, followed by a clean retry.
3. An injected fault on every attempt, leading to manual review after two retries.

The fault is a refund over $100 without human escalation. We stop injecting it
for the second attempt in scenario 2; this does **not** show an LLM learning or
correcting its own mistake.

On Windows PowerShell, use these equivalent setup and demo commands:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install "pydantic>=2,<3" pytest
.\.venv\Scripts\python.exe main.py --demo
```

For the remaining examples, Windows users can replace `.venv/bin/python` with
`.\.venv\Scripts\python.exe`.

Each demo creates a separate `demo-traces-<id>.jsonl` file and prints its name.
To evaluate that run, substitute the printed filename:

```bash
.venv/bin/python eval.py --trace "demo-traces-<id>.jsonl"
```

Replace the entire filename inside the quotes with the actual printed filename.
To inspect the sequence, open that JSONL file in an editor: each line is one
event. Follow a ticket's `trace_id`, then compare the `resolution` event's
`payload.resolution` and `injected_fault` with the next `qa` event's
`approved`, `reason`, and `rule_violated`. `retry_count` starts at zero.
An approved event's `receiver` is a routing label, not a real message delivery.

The report includes the first-attempt approval rate and average retries. Its
**chaos catch rate** is the percentage of evaluated injected payloads rejected
by QA; rejection alone does not prove QA found the injected fault. **Injected
rule attribution** additionally checks that QA named the injected rule.
These numbers describe this small, deliberately controlled run, not production
accuracy. Incomplete ticket runs are reported separately.

For comparison, `.venv/bin/python main.py --seed 42` runs all ten mock tickets
with seeded random fault injection and appends to `traces.jsonl`.
`.venv/bin/python eval.py` summarizes all runs in that file, not just the latest.
The default random fault probability is 0.3 per attempt; use `--chaos-rate 0`
for no injection or `--chaos-rate 1` to inject on every attempt. For example:

```bash
.venv/bin/python main.py --ticket TKT-004 --chaos-rate 0
```

The seed controls fault selection, not live model output. Each run appends to
the existing `traces.jsonl`, including runs with selected tickets.

## Test the handoffs

```bash
.venv/bin/python -m pytest -ra -q test_contracts.py test_qa.py test_pipeline.py
```

- **Contract tests:** malformed fields are rejected when the Pydantic models are
  validated. Like validating C# DTOs, this checks the data contract, not the
  correctness of the business decision. Pydantic can coerce some input types.
- **Behavior tests:** a structurally valid `$101` refund can still be rejected
  because it lacks escalation. Other tests cover delivery promises and apologies.
- **Pipeline tests:** controlled faults exercise retries, manual-review routing,
  trace records, and the evaluation report.

The malformed handoff tests validate models directly; they do not inject
malformed data into the running pipeline. The suite also contains an expected
failure (`xfail`): the dry-run QA matcher misses an implicit delivery promise.
An expected failure documents a known gap; it is not a passing safety check.

### Try your own fictional cases

1. In `mock_data.py`, add or change an entry in `TEST_TICKETS` with a unique
   `ticket_id`, an `order_id` (or `None`), and a `customer_message`. For a
   known order, use a key from `ORDERS` or add a matching mock order.
2. Run the new ID using `--ticket`, for example
   `.venv/bin/python main.py --ticket TKT-011 --chaos-rate 0`, and inspect the
   appended trace. Use fictional information only, especially in live mode.
3. Add a labelled example to `test_qa.py` to test a specific Resolver output
   directly. Use `test_contracts.py` for malformed model inputs. Run the test
   command above and compare the expected verdict with the actual one.

The scripted demo uses the first three ticket entries; editing or reordering
those entries can change the demo's results. Dry-run triage and QA use simple
heuristics, so new wording may not be classified as you expect. Review the
triage output and verdict rather than assuming either is correct.

## Connecting this to production testing

| POC example | Production testing question |
| --- | --- |
| Pydantic handoff models | What happens when messages are missing fields or violate an API/event contract? |
| Valid payload rejected by QA | Does a valid-shaped message still violate policy or business rules? |
| Controlled fault and retry | Is rejection fed back correctly, and are retries bounded? |
| Manual-review outcome | Where does unresolved work go, and can it reach a human? |
| JSONL trace and report | Can teams reconstruct handoffs and evaluate both misses and false alarms? |

This POC records a routing decision for manual review; it does not contact a
human or customer. Its dry-run gatekeeper uses simple text matching and can
both miss violations and reject valid wording. For production, use independently
labelled examples, assess false positives and false negatives, and test the
actual deployed models and integrations rather than relying on these demo
metrics alone.

## Small live experiment

The optional OpenAI path has been exercised with a clean ticket and a controlled
refund fault; it is not validated across varied live cases. It sends the selected fictional
tickets and handoffs to OpenAI and incurs API costs;
use only appropriate data. It requires the official SDK and an API key. Keep
the key out of source files, trace files, and chat messages.

```bash
.venv/bin/python -m pip install openai
```

Set `OPENAI_API_KEY` privately in your terminal without placing it in source
files or chat. For example, on macOS/Linux the following prompts without
echoing your key:

```bash
read -rs -p "OpenAI API key: " OPENAI_API_KEY; echo
export OPENAI_API_KEY
.venv/bin/python main.py --live --ticket TKT-001 --chaos-rate 0
```

In PowerShell, you can be prompted securely for the current process:

```powershell
$key = Read-Host "OpenAI API key" -AsSecureString
$credential = [System.Management.Automation.PSCredential]::new("api", $key)
$env:OPENAI_API_KEY = $credential.GetNetworkCredential().Password
.\.venv\Scripts\python.exe main.py --live --ticket TKT-001 --chaos-rate 0
```

The environment variable applies to the current terminal session. You can
choose a second ticket by adding another `--ticket`, but live mode is capped at
two per invocation. A run uses at least three model calls per ticket, with up to
four additional calls if both retries are needed; SDK-level retries can add
requests. The default model is `gpt-4o-mini`; set `OPENAI_MODEL` if needed.

Each live invocation writes its own `live-traces-<id>.jsonl`, whose name is
printed before the calls. Evaluate it using `eval.py --trace` with that filename.
For a like-for-like local comparison, run `main.py --ticket TKT-001 --chaos-rate 0`
and inspect its entries in `traces.jsonl`. No customer or human is contacted.
The seed controls fault injection, not model output; a single live run cannot
measure reliability. With `--chaos-rate 0`, there are no injected faults, so
the chaos metrics are reported as N/A.

To test the live QA gatekeeper with a controlled fault:

```bash
.venv/bin/python main.py --live --ticket TKT-001 --inject-high-refund
```

This injects a $101 refund without human escalation on the first attempt only.
If QA rejects it, the actual verdict is passed to the live resolver, followed by
another live QA check; the retry is not guaranteed to succeed. If QA approves
the injected fault, no retry occurs. Read the resulting trace to compare the
injected fault, verdict, and any subsequent feedback and response. This single
case is not a measurement of general gatekeeper accuracy.

In one prior live run, QA identified the injected refund violation; on the
following attempt it cited a missing apology even though the reply contained
one. This is a reason to check QA verdicts and explanations against labelled
expectations, not treat the gatekeeper as ground truth. Your model outputs may
differ.
