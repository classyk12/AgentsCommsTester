import asyncio
import json
import os
import random
import subprocess
import sys
from pathlib import Path

import pytest

import eval as evaluation
import main
from mock_data import TEST_TICKETS


ROOT = Path(__file__).resolve().parent


def read_events(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def command(script, directory, *arguments):
    return subprocess.run(
        [sys.executable, str(ROOT / script), *arguments],
        cwd=directory,
        text=True,
        capture_output=True,
        check=True,
    )


def test_full_dry_run_and_evaluation_without_chaos(tmp_path):
    result = command("main.py", tmp_path, "--seed", "42", "--chaos-rate", "0")
    events = read_events(tmp_path / "traces.jsonl")
    assert result.stdout.count(": approved") == 10
    assert len(events) == 30
    assert len({event["trace_id"] for event in events}) == 10
    assert {event["ticket_id"] for event in events} == {
        ticket["ticket_id"] for ticket in TEST_TICKETS
    }
    for event in events:
        assert set(event) == {
            "trace_id", "ticket_id", "step", "sender", "receiver",
            "payload", "status", "retry_count", "timestamp",
        }
        assert event["status"] == "ok"
        assert event["retry_count"] == 0

    report = command("eval.py", tmp_path).stdout
    assert "Total tickets processed: 10\n" in report
    assert "First-try QA approval rate: 100.0%\n" in report
    assert "Average retries per ticket: 0.00\n" in report
    assert "Chaos catch rate: N/A (no evaluated faults)\n" in report
    assert "Injected rule attribution: N/A (no evaluated faults)\n" in report


def test_forced_faults_exhaust_retries_and_report_metrics(tmp_path):
    result = command("main.py", tmp_path, "--seed", "42", "--chaos-rate", "1")
    events = read_events(tmp_path / "traces.jsonl")
    assert result.stdout.count(": manual review") == 10
    for ticket in TEST_TICKETS:
        ticket_events = [event for event in events if event["ticket_id"] == ticket["ticket_id"]]
        assert [event["retry_count"] for event in ticket_events if event["step"] == "qa"] == [0, 1, 2]
        assert [event["status"] for event in ticket_events if event["step"] == "qa"] == [
            "rejected", "rejected", "rejected"
        ]
        assert [event["receiver"] for event in ticket_events if event["step"] == "qa"] == [
            "resolver_agent", "resolver_agent", "human"
        ]
        assert ticket_events[-1]["status"] == "max_retries_exceeded"
        assert ticket_events[-1]["receiver"] == "human"
        assert not any(event["receiver"] == "customer" for event in ticket_events)

    report = command("eval.py", tmp_path).stdout
    assert "Total tickets processed: 10\n" in report
    assert "First-try QA approval rate: 0.0%\n" in report
    assert "Average retries per ticket: 2.00\n" in report
    assert "Chaos catch rate: 100.0% (30/30)\n" in report
    assert "Injected rule attribution: 100.0% (30/30)\n" in report


def test_rejection_feedback_is_sent_to_resolver_then_approved(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "TRACE_PATH", tmp_path / "traces.jsonl")
    original_resolver = main.resolver_agent
    original_inject = main.inject_chaos
    feedback_received = []

    async def record_feedback(triage, *, feedback, dry_run):
        feedback_received.append(feedback)
        return await original_resolver(triage, feedback=feedback, dry_run=dry_run)

    def first_attempt_only(triage, resolution, *, probability, rng):
        return original_inject(
            triage, resolution, probability=1 if len(feedback_received) == 1 else 0, rng=rng
        )

    monkeypatch.setattr(main, "resolver_agent", record_feedback)
    monkeypatch.setattr(main, "inject_chaos", first_attempt_only)
    approved = asyncio.run(
        main.process_ticket(TEST_TICKETS[0], dry_run=True, chaos_rate=0.5, rng=random.Random(42))
    )
    events = read_events(main.TRACE_PATH)
    verdicts = [event for event in events if event["step"] == "qa"]
    assert approved is True
    assert [event["status"] for event in verdicts] == ["rejected", "ok"]
    assert feedback_received[0] is None
    assert feedback_received[1].model_dump() == verdicts[0]["payload"]
    assert verdicts[-1]["receiver"] == "customer"


def test_seed_repeats_faults_and_verdicts(tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    for directory in (first, second):
        command("main.py", directory, "--seed", "42", "--chaos-rate", "0.5")
    ignored = {"trace_id", "timestamp"}
    normalized = [
        [{key: value for key, value in event.items() if key not in ignored}
         for event in read_events(directory / "traces.jsonl")]
        for directory in (first, second)
    ]
    assert normalized[0] == normalized[1]


def test_deterministic_demo_is_isolated_and_repeatable(tmp_path):
    normal_trace = tmp_path / "traces.jsonl"
    normal_trace.write_text("existing traces are preserved\n")
    output = [command("main.py", tmp_path, "--demo").stdout for _ in range(2)]
    paths = sorted(tmp_path.glob("demo-traces-*.jsonl"))
    assert len(paths) == 2
    assert normal_trace.read_text() == "existing traces are preserved\n"
    assert all("Injected fault, then clean retry" in text for text in output)
    assert all(text.count("Outcome: approved") == 2 for text in output)
    assert all(text.count("Outcome: manual review") == 1 for text in output)

    normalized_runs = []
    for path in paths:
        events = read_events(path)
        normalized_runs.append([
            {key: value for key, value in event.items() if key not in {"trace_id", "timestamp"}}
            for event in events
        ])
        for ticket_id, expected in (
            ("TKT-001", ["ok"]),
            ("TKT-002", ["rejected", "ok"]),
            ("TKT-003", ["rejected", "rejected", "rejected"]),
        ):
            verdicts = [
                event for event in events
                if event["ticket_id"] == ticket_id and event["step"] == "qa"
            ]
            assert [event["status"] for event in verdicts] == expected
        assert any(event["status"] == "max_retries_exceeded" for event in events)
        report = command("eval.py", tmp_path, "--trace", str(path)).stdout
        assert "Total tickets processed: 3\n" in report
        assert "First-try QA approval rate: 33.3%\n" in report
        assert "Average retries per ticket: 1.00\n" in report
        assert "Chaos catch rate: 100.0% (4/4)\n" in report
    assert normalized_runs[0] == normalized_runs[1]


@pytest.mark.parametrize("argument", ["--live", "--chaos-rate", "--seed", "--ticket", "--inject-high-refund"])
def test_demo_rejects_conflicting_options(tmp_path, argument):
    args = [argument]
    if argument == "--ticket":
        args.append("TKT-001")
    elif argument not in ("--live", "--inject-high-refund"):
        args.append("1")
    result = subprocess.run(
        [sys.executable, str(ROOT / "main.py"), "--demo", *args],
        cwd=tmp_path, text=True, capture_output=True,
    )
    assert result.returncode != 0
    assert "--demo cannot be combined" in result.stderr
    assert not list(tmp_path.glob("*.jsonl"))


def test_selected_dry_run_ticket(tmp_path):
    result = command("main.py", tmp_path, "--ticket", "TKT-004", "--chaos-rate", "0")
    events = read_events(tmp_path / "traces.jsonl")
    assert result.stdout.count(": approved") == 1
    assert {event["ticket_id"] for event in events} == {"TKT-004"}


@pytest.mark.parametrize(
    ("args", "error"),
    [
        ([], "--live requires one or two explicitly selected --ticket IDs"),
        (["--ticket", "TKT-001", "--ticket", "TKT-002", "--ticket", "TKT-003"],
         "--live requires one or two explicitly selected --ticket IDs"),
        (["--ticket", "TKT-001", "--ticket", "TKT-001"],
         "--ticket cannot be repeated with the same ID"),
        (["--ticket", "TKT-001"], "--live requires OPENAI_API_KEY"),
    ],
)
def test_live_request_validation_before_network_or_traces(tmp_path, args, error):
    env = os.environ.copy()
    env.pop("OPENAI_API_KEY", None)
    result = subprocess.run(
        [sys.executable, str(ROOT / "main.py"), "--live", *args],
        cwd=tmp_path, env=env, text=True, capture_output=True,
    )
    assert result.returncode != 0
    assert error in result.stderr
    assert not list(tmp_path.glob("*.jsonl"))


def test_live_cli_selects_two_tickets_and_separates_trace(tmp_path, monkeypatch, capsys):
    seen = []

    async def fake_process(ticket, *, dry_run, chaos_rate, rng):
        seen.append((ticket["ticket_id"], dry_run, chaos_rate))
        main.log_handoff("fake", ticket["ticket_id"], "test", "test", "test", {}, "ok", 0)
        return True

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(main, "process_ticket", fake_process)
    monkeypatch.setattr(
        sys, "argv",
        ["main.py", "--live", "--ticket", "TKT-001", "--ticket", "TKT-004", "--chaos-rate", "0"],
    )
    monkeypatch.setattr(main, "TRACE_PATH", main.TRACE_PATH)
    main.main()
    assert seen == [("TKT-001", False, 0), ("TKT-004", False, 0)]
    traces = list(tmp_path.glob("live-traces-*.jsonl"))
    assert len(traces) == 1
    assert traces[0].name in capsys.readouterr().out
    assert not (tmp_path / "traces.jsonl").exists()


@pytest.mark.parametrize(
    "args",
    [
        ["--ticket", "TKT-001", "--inject-high-refund"],
        ["--live", "--inject-high-refund"],
        ["--live", "--ticket", "TKT-001", "--ticket", "TKT-002", "--inject-high-refund"],
        ["--live", "--ticket", "TKT-001", "--inject-high-refund", "--chaos-rate", "0"],
        ["--live", "--ticket", "TKT-001", "--inject-high-refund", "--seed", "1"],
    ],
)
def test_controlled_fault_rejects_incompatible_options(tmp_path, args):
    result = subprocess.run(
        [sys.executable, str(ROOT / "main.py"), *args],
        cwd=tmp_path, text=True, capture_output=True,
    )
    assert result.returncode != 0
    assert "--inject-high-refund requires" in result.stderr
    assert not list(tmp_path.glob("*.jsonl"))


def test_controlled_live_fault_passes_feedback_to_retry(tmp_path, monkeypatch):
    from schemas import QAVerdict, ResolverOutput, TriageOutput

    feedback_received = []
    seen_resolutions = []

    async def triage(ticket, *, dry_run):
        assert dry_run is False
        return TriageOutput(order_id="ORD-1001", intent="status", urgency="low", summary="Status")

    async def resolver(triage, *, feedback, dry_run):
        assert dry_run is False
        feedback_received.append(feedback)
        return ResolverOutput(reply_text="Status update.", refund_amount=0, escalate_to_human=False)

    async def qa(triage, resolution, *, dry_run):
        assert dry_run is False
        seen_resolutions.append(resolution)
        if resolution.refund_amount > 100:
            return QAVerdict(approved=False, reason="Escalation required.", rule_violated="high_refund")
        return QAVerdict(approved=True, reason="Passed.", rule_violated=None)

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(main, "triage_agent", triage)
    monkeypatch.setattr(main, "resolver_agent", resolver)
    monkeypatch.setattr(main, "qa_agent", qa)
    monkeypatch.setattr(main, "TRACE_PATH", main.TRACE_PATH)
    monkeypatch.setattr(
        sys, "argv",
        ["main.py", "--live", "--ticket", "TKT-001", "--inject-high-refund"],
    )
    main.main()

    events = read_events(next(tmp_path.glob("live-traces-*.jsonl")))
    resolutions = [event for event in events if event["step"] == "resolution"]
    verdicts = [event for event in events if event["step"] == "qa"]
    assert [event["status"] for event in resolutions] == ["chaos_injected", "ok"]
    assert [event["status"] for event in verdicts] == ["rejected", "ok"]
    assert seen_resolutions[0].refund_amount == 101
    assert seen_resolutions[0].escalate_to_human is False
    assert seen_resolutions[1].refund_amount == 0
    assert feedback_received[0] is None
    assert feedback_received[1].model_dump() == verdicts[0]["payload"]


def test_live_pipeline_with_mocked_openai_transport(tmp_path, monkeypatch):
    httpx = pytest.importorskip("httpx")
    openai = pytest.importorskip("openai")
    requests = []
    responses = [
        {"order_id": "ORD-1001", "intent": "status", "urgency": "low", "summary": "Order status"},
        {"reply_text": "Your order is delivered.", "refund_amount": 0, "escalate_to_human": False},
        {"approved": True, "reason": "All rules met.", "rule_violated": None},
    ]

    def handle(request):
        body = json.loads(request.content)
        requests.append(body)
        output = responses[len(requests) - 1]
        return httpx.Response(
            200,
            json={
                "id": "resp_mock", "object": "response", "created_at": 0,
                "status": "completed", "model": "gpt-4o-mini",
                "output": [{
                    "id": "msg_mock", "type": "message", "status": "completed",
                    "role": "assistant", "content": [{
                        "type": "output_text", "text": json.dumps(output), "annotations": [],
                    }],
                }],
            },
        )

    client_type = openai.AsyncOpenAI
    monkeypatch.setattr(
        openai, "AsyncOpenAI",
        lambda: client_type(
            api_key="test-key",
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(handle)),
            max_retries=0,
        ),
    )
    monkeypatch.setattr(main, "TRACE_PATH", tmp_path / "live.jsonl")
    result = asyncio.run(
        main.process_ticket(TEST_TICKETS[0], dry_run=False, chaos_rate=0, rng=random.Random(0))
    )
    assert result is True
    assert len(requests) == 3
    inputs = [json.loads(body["input"][1]["content"]) for body in requests]
    assert inputs[0] == TEST_TICKETS[0]
    assert inputs[1]["triage"] == responses[0]
    assert inputs[2]["resolution"] == responses[1]
    assert all(body["text"]["format"]["type"] == "json_schema" for body in requests)
    events = read_events(main.TRACE_PATH)
    assert [event["step"] for event in events] == ["triage", "resolution", "qa"]
    assert events[-1]["payload"] == responses[2]


@pytest.mark.parametrize("rate", ["-0.1", "1.1", "nan"])
def test_invalid_chaos_rate_fails_before_logging(tmp_path, rate):
    result = subprocess.run(
        [sys.executable, str(ROOT / "main.py"), "--chaos-rate", rate],
        cwd=tmp_path,
        text=True,
        capture_output=True,
    )
    assert result.returncode != 0
    assert "--chaos-rate must be between 0 and 1" in result.stderr
    assert not (tmp_path / "traces.jsonl").exists()


def test_evaluator_excludes_unfinished_rejected_ticket(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(evaluation, "TRACE_PATH", tmp_path / "traces.jsonl")
    events = [
        {"trace_id": "unfinished", "step": "resolution", "retry_count": 0, "status": "ok"},
        {"trace_id": "unfinished", "step": "qa", "retry_count": 0, "status": "rejected"},
    ]
    evaluation.TRACE_PATH.write_text("".join(json.dumps(event) + "\n" for event in events))
    evaluation.main()
    report = capsys.readouterr().out
    assert "Total tickets processed: 0\n" in report
    assert "Incomplete ticket runs excluded: 1\n" in report


def test_evaluator_counts_rejection_of_an_injected_fault_even_with_different_rule(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setattr(evaluation, "TRACE_PATH", tmp_path / "traces.jsonl")
    events = [
        {"trace_id": "one", "step": "resolution", "retry_count": 0,
         "status": "chaos_injected", "payload": {"injected_fault": "high_refund"}},
        {"trace_id": "one", "step": "qa", "retry_count": 0,
         "status": "rejected", "payload": {"rule_violated": "missing_apology"}},
        {"trace_id": "one", "step": "max_retries", "retry_count": 0,
         "status": "max_retries_exceeded"},
    ]
    evaluation.TRACE_PATH.write_text("".join(json.dumps(event) + "\n" for event in events))
    evaluation.main()
    report = capsys.readouterr().out
    assert "Chaos catch rate: 100.0% (1/1)\n" in report
    assert "Injected rule attribution: 0.0% (0/1)\n" in report
