from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

import copilot.cli as cli
from copilot.logs import log_event, summarize_logs

_ISO_TIME_RE: re.Pattern[str] = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$")


def _read_log_lines(path: Path) -> list[dict[str, Any]]:
    raw_lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [json.loads(line) for line in raw_lines]


def _collect_strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        strings: list[str] = []
        for item in value.values():
            strings.extend(_collect_strings(item))
        return strings
    if isinstance(value, list):
        strings = []
        for item in value:
            strings.extend(_collect_strings(item))
        return strings
    return []


def _raw_line(**fields: object) -> str:
    return json.dumps(fields, ensure_ascii=False, sort_keys=True)


def test_L1_one_json_line_per_event(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"

    log_event(path, "message_in", thread_id="chat-1", text="hello", chars=5)
    log_event(path, "message_out", thread_id="chat-1", text="hi")

    raw_lines = path.read_text(encoding="utf-8").splitlines()
    assert len(raw_lines) == 2
    assert all(line.strip() for line in raw_lines)
    assert all(isinstance(json.loads(line), dict) for line in raw_lines)


def test_L1_creates_parent_folder_and_returns_dict(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "deeper" / "copilot.jsonl"
    assert not path.parent.exists()

    returned = log_event(path, "message_out", thread_id="chat-1", text="ok")

    assert path.parent.is_dir()
    assert path.is_file()
    written = _read_log_lines(path)[0]
    assert isinstance(returned, dict)
    assert returned == written


def test_L2_required_fields_present(tmp_path: Path) -> None:
    path = tmp_path / "fields.jsonl"

    log_event(path, "message_in", thread_id="chat-1", text="hello", chars=5)

    written = _read_log_lines(path)[0]
    assert "time" in written
    assert "level" in written
    assert "event" in written
    assert "thread_id" in written
    assert written["level"] == "INFO"
    assert written["event"] == "message_in"
    assert written["thread_id"] == "chat-1"

    time_text = written["time"]
    assert isinstance(time_text, str)
    assert _ISO_TIME_RE.match(time_text)
    datetime.strptime(time_text, "%Y-%m-%dT%H:%M:%S")


def test_L2_omits_thread_id_for_non_chat_event(tmp_path: Path) -> None:
    path = tmp_path / "thread-id.jsonl"

    log_event(path, "error", level="ERROR", where="test", error="boom")
    log_event(path, "message_in", thread_id="chat-1", text="hello", chars=5)

    non_chat, chat = _read_log_lines(path)
    assert "thread_id" not in non_chat
    assert chat["thread_id"] == "chat-1"


def test_L2_rejects_invalid_level(tmp_path: Path) -> None:
    path = tmp_path / "invalid-level.jsonl"

    with pytest.raises(ValueError):
        log_event(path, "message_in", level="DEBUG", thread_id="chat-1", text="hello", chars=5)

    if path.exists():
        assert path.read_text(encoding="utf-8").strip() == ""


def test_L4_masks_pii_in_nested_fields(tmp_path: Path) -> None:
    path = tmp_path / "nested-pii.jsonl"
    phone = "03001234567"
    cnic = "12345-1234567-1"
    email = "customer@example.com"
    card = "4111111111111111"
    text = "Customer details"
    raw_values = (phone, cnic, email, card)

    returned = log_event(
        path,
        "message_in",
        thread_id="chat-1",
        text=text,
        chars=len(text),
        details={
            "note": f"Phone {phone}, email {email}",
            "items": [
                {"cnic": cnic, "card": card},
            ],
        },
    )

    serialized = path.read_text(encoding="utf-8")
    written = _read_log_lines(path)[0]
    assert all(raw not in serialized for raw in raw_values)
    assert all(raw not in value for value in _collect_strings(returned) for raw in raw_values)
    assert all(raw not in value for value in _collect_strings(written) for raw in raw_values)

    details = written["details"]
    assert isinstance(details, dict)
    assert "[PHONE]" in details["note"]
    assert "[EMAIL]" in details["note"]
    assert details["items"][0]["cnic"] == "[CNIC]"
    assert details["items"][0]["card"] == "[CARD]"


def test_L4_truncates_message_text(tmp_path: Path) -> None:
    long_text = "x" * 700
    in_path = tmp_path / "message-in.jsonl"
    out_path = tmp_path / "message-out.jsonl"

    log_event(in_path, "message_in", thread_id="chat-1", text=long_text, chars=len(long_text))
    log_event(out_path, "message_out", thread_id="chat-1", text=long_text)

    message_in = _read_log_lines(in_path)[0]
    message_out = _read_log_lines(out_path)[0]
    assert len(message_in["text"]) <= 500
    assert len(message_out["text"]) <= 500
    assert message_in["chars"] == len(long_text)
    assert message_in["text"] == long_text[:500]
    assert message_out["text"] == long_text[:500]


def test_L4_truncates_guardrail_text_to_200(tmp_path: Path) -> None:
    path = tmp_path / "guardrail.jsonl"
    long_text = "y" * 250

    returned = log_event(
        path,
        "guardrail_blocked",
        level="WARNING",
        thread_id="chat-1",
        rule="jailbreak",
        text=long_text,
    )

    written = _read_log_lines(path)[0]
    assert len(returned["text"]) <= 200
    assert len(written["text"]) <= 200
    assert written["text"] == long_text[:200]


def test_L4_never_logs_api_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "api-key.jsonl"
    fake_key = "sk-test-only-abcdef"
    monkeypatch.setenv("OPENAI_API_KEY", fake_key)

    returned = log_event(
        path,
        "message_out",
        thread_id="chat-1",
        text="reply",
        api_key=fake_key,
        OPENAI_API_KEY=fake_key,
    )

    serialized = path.read_text(encoding="utf-8")
    written = _read_log_lines(path)[0]
    assert fake_key not in serialized
    assert all(fake_key not in value for value in _collect_strings(returned))
    assert all(fake_key not in value for value in _collect_strings(written))


def test_L3_event_levels_and_extra_keys(tmp_path: Path) -> None:
    path = tmp_path / "event-contract.jsonl"
    cases: list[tuple[str, str, dict[str, object], str]] = [
        ("message_in", "INFO", {"text": "hi", "chars": 2}, "chat-1"),
        ("message_out", "INFO", {"text": "hello"}, "chat-1"),
        (
            "tool_call",
            "INFO",
            {"tool": "get_order", "args": {"order_id": "QB-1001"}, "ok": True, "ms": 4},
            "chat-1",
        ),
        (
            "approval",
            "INFO",
            {"tool": "issue_refund", "decision": "approve", "reason": "staff ok"},
            "chat-1",
        ),
        ("guardrail_blocked", "WARNING", {"rule": "jailbreak", "text": "bad"}, "chat-1"),
        ("prompt_leak_blocked", "WARNING", {}, "chat-1"),
        ("chat_flagged", "WARNING", {"ticket_id": "T-0001"}, "chat-1"),
        (
            "error",
            "ERROR",
            {"where": "tool:get_order", "error": "RuntimeError"},
            "chat-1",
        ),
    ]

    for event, level, fields, thread_id in cases:
        log_event(path, event, level=level, thread_id=thread_id, **fields)

    written = _read_log_lines(path)
    assert len(written) == len(cases)
    for actual, (event, level, fields, thread_id) in zip(written, cases):
        assert set(actual) == {"time", "level", "event", "thread_id", *fields}
        assert actual["event"] == event
        assert actual["level"] == level
        assert actual["thread_id"] == thread_id
        for key, expected in fields.items():
            assert actual[key] == expected


def test_L5_tool_call_log_contains_tool_args_ok_ms(tmp_path: Path) -> None:
    path = tmp_path / "tool-calls.jsonl"

    log_event(
        path,
        "tool_call",
        thread_id="chat-1",
        tool="get_order",
        args={"order_id": "QB-1001", "note": "03001234567"},
        ok=True,
        ms=7,
    )
    log_event(
        path,
        "tool_call",
        thread_id="chat-1",
        tool="check_refund",
        args={"order_id": "QB-1002", "sku": "MILK-1", "reason": "damaged"},
        ok=False,
        ms=3,
    )

    success, failure = _read_log_lines(path)
    assert success["tool"] == "get_order"
    assert success["args"]["order_id"] == "QB-1001"
    assert success["args"]["note"] == "[PHONE]"
    assert success["ok"] is True
    assert isinstance(success["ms"], int)
    assert success["ms"] >= 0

    assert failure["tool"] == "check_refund"
    assert failure["args"]["order_id"] == "QB-1002"
    assert failure["ok"] is False
    assert isinstance(failure["ms"], int)
    assert failure["ms"] >= 0


def test_L6_approval_log_contains_decision_and_reason(tmp_path: Path) -> None:
    path = tmp_path / "approvals.jsonl"

    log_event(
        path,
        "approval",
        thread_id="chat-1",
        tool="issue_refund",
        decision="approve",
        reason="staff approved",
    )
    log_event(
        path,
        "approval",
        thread_id="chat-1",
        tool="issue_refund",
        decision="reject",
        reason="staff rejected",
    )

    approved, rejected = _read_log_lines(path)
    assert approved["tool"] == "issue_refund"
    assert approved["decision"] == "approve"
    assert approved["reason"] == "staff approved"
    assert rejected["tool"] == "issue_refund"
    assert rejected["decision"] == "reject"
    assert rejected["reason"] == "staff rejected"


def test_L7_summary_counts_events(tmp_path: Path) -> None:
    path = tmp_path / "summary.jsonl"
    lines = [
        _raw_line(time="2026-12-21T14:00:01", level="INFO", event="message_in"),
        _raw_line(time="2026-12-21T14:00:02", level="INFO", event="message_out"),
        _raw_line(time="2026-12-21T14:00:03", level="INFO", event="tool_call", ok=True),
        _raw_line(time="2026-12-21T14:00:04", level="INFO", event="tool_call", ok=False),
        _raw_line(
            time="2026-12-21T14:00:05",
            level="INFO",
            event="approval",
            tool="issue_refund",
            decision="approve",
        ),
        _raw_line(
            time="2026-12-21T14:00:06",
            level="INFO",
            event="approval",
            tool="issue_refund",
            decision="auto",
        ),
        _raw_line(
            time="2026-12-21T14:00:07",
            level="INFO",
            event="approval",
            tool="issue_refund",
            decision="reject",
        ),
        _raw_line(
            time="2026-12-21T14:00:08",
            level="INFO",
            event="approval",
            tool="get_order",
            decision="approve",
        ),
        _raw_line(time="2026-12-21T14:00:09", level="WARNING", event="guardrail_blocked"),
        _raw_line(time="2026-12-21T14:00:10", level="WARNING", event="prompt_leak_blocked"),
        _raw_line(time="2026-12-21T14:00:11", level="ERROR", event="error"),
        "not json",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    summary = summarize_logs(path)

    assert summary == {
        "messages_in": 1,
        "messages_out": 1,
        "tool_calls": 2,
        "tool_errors": 1,
        "blocked": 2,
        "refunds_approved": 2,
        "refunds_rejected": 1,
        "errors": 1,
    }


def test_L7_missing_log_returns_zero_summary(tmp_path: Path) -> None:
    path = tmp_path / "missing.jsonl"

    summary = summarize_logs(path)

    assert summary == {
        "messages_in": 0,
        "messages_out": 0,
        "tool_calls": 0,
        "tool_errors": 0,
        "blocked": 0,
        "refunds_approved": 0,
        "refunds_rejected": 0,
        "errors": 0,
    }


def test_L8_cli_logs_commands_are_readable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = tmp_path / "copilot.jsonl"
    monkeypatch.setattr(cli, "DEFAULT_LOG_PATH", path)
    summary_lines = [
        _raw_line(time="2026-12-21T14:00:01", level="INFO", event="message_in"),
        _raw_line(time="2026-12-21T14:00:02", level="INFO", event="message_out"),
        _raw_line(time="2026-12-21T14:00:03", level="INFO", event="tool_call", ok=True),
        _raw_line(time="2026-12-21T14:00:04", level="ERROR", event="error"),
    ]
    path.write_text("\n".join(summary_lines) + "\n", encoding="utf-8")

    assert cli.main(["logs"]) == 0
    summary_output = capsys.readouterr().out
    assert "messages_in: 1" in summary_output
    assert "messages_out: 1" in summary_output
    assert "tool_calls: 1" in summary_output
    assert "tool_errors: 0" in summary_output
    assert "blocked: 0" in summary_output
    assert "refunds_approved: 0" in summary_output
    assert "refunds_rejected: 0" in summary_output
    assert "errors: 1" in summary_output

    recent_lines = [
        _raw_line(
            time=f"2026-12-21T14:01:{index:02d}",
            level="INFO",
            event="marker",
            notice=f"MARKER_{index:02d}",
        )
        for index in range(25)
    ]
    path.write_text("\n".join(recent_lines) + "\n", encoding="utf-8")

    assert cli.main(["logs", "--last", "20"]) == 0
    recent_output = capsys.readouterr().out
    for index in range(5, 25):
        assert f"MARKER_{index:02d}" in recent_output
    for index in range(5):
        assert f"MARKER_{index:02d}" not in recent_output
