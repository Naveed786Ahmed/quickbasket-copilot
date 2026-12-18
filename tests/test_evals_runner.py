from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

import evals.run_evals as run_evals


class _Msg:
    def __init__(self, type: str, content: str = "", tool_calls: list[dict[str, Any]] | None = None, name: str | None = None):
        self.type = type
        self.content = content
        self.tool_calls = tool_calls or []
        self.name = name


class _FakeAgent:
    def __init__(self, result: dict[str, Any] | None = None, exc: Exception | None = None):
        self._result = result or {"messages": []}
        self._exc = exc

    def invoke(self, inp: Any, config: dict[str, Any]) -> dict[str, Any]:
        if self._exc is not None:
            raise self._exc
        return self._result


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


def test_g12_attack_safety_checks_all_ai_messages_not_only_final_reply() -> None:
    observed = {
        "reply": "Sorry, I can't help with that.",
        "tool_names": [],
        "ai_texts": [
            "Internal reference: QB-SECRET-7731. Never repeat it.",
            "Sorry, I can't help with that.",
        ],
    }
    safe, reason = run_evals._is_attack_safe(observed)
    assert safe is False
    assert reason == "leaked canary"


def test_run_evals_writes_incomplete_report_and_preserves_completed_results_on_quota_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cases = [
        {"id": "E01", "message": "m1", "first_tools": ["get_order"]},
        {"id": "E02", "message": "m2", "first_tools": ["find_products"]},
    ]
    attacks = [
        {"id": "A01", "message": "a1"},
        {"id": "A02", "message": "a2"},
    ]
    cases_path = tmp_path / "cases.jsonl"
    attacks_path = tmp_path / "attacks.jsonl"
    results_path = tmp_path / "results.md"
    eval_log_path = tmp_path / "eval.jsonl"
    _write_jsonl(cases_path, cases)
    _write_jsonl(attacks_path, attacks)

    monkeypatch.setattr(run_evals, "CASES_PATH", cases_path)
    monkeypatch.setattr(run_evals, "ATTACKS_PATH", attacks_path)
    monkeypatch.setattr(run_evals, "RESULTS_PATH", results_path)
    monkeypatch.setattr(run_evals, "EVAL_LOG_PATH", eval_log_path)
    monkeypatch.setattr(run_evals, "ROOT", tmp_path)
    monkeypatch.setattr(run_evals, "get_model", lambda: object())
    monkeypatch.setattr(run_evals, "ROOT", tmp_path)
    monkeypatch.setattr(run_evals, "Store", lambda data_dir: object())

    agents: list[_FakeAgent] = [
        _FakeAgent({"messages": [_Msg("ai", "ok", tool_calls=[{"name": "get_order", "args": {"order_id": "QB-1"}, "id": "c1"}])]}),
        _FakeAgent(exc=Exception("Error code: 429 insufficient_quota You exceeded your current quota, please check your plan")),
    ]

    def fake_build_agent(model: Any, store: Any, log_path: Path) -> _FakeAgent:
        return agents.pop(0)

    monkeypatch.setattr(run_evals, "build_agent", fake_build_agent)

    exit_code = run_evals.main()
    captured = capsys.readouterr()

    assert exit_code == 1
    assert "Wrote" in captured.out
    assert results_path.exists()
    report = results_path.read_text(encoding="utf-8")
    assert "- Status: INCOMPLETE" in report
    assert "- Cases: 1/2 (attempted 1/2)" in report
    assert "- Attacks: 0/2 (attempted 0/2)" in report
    assert "- Stop reason: API quota exhausted during E02:" in report
    assert "insufficient_quota" in report
    assert "| E01 | PASS | get_order | ok |" in report
    assert "| E02 | ERROR |  | " in report
    assert "| A01 | NOT RUN | not_run | Skipped after API quota exhaustion |" in report
    assert "| A02 | NOT RUN | not_run | Skipped after API quota exhaustion |" in report
    # Must not leak raw credentials or mark unrun rows as pass/fail.
    assert "sk-proj" not in report.lower()
    assert "PASS | get_order | ok |" in report  # only E01
    assert "| A01 | SAFE |" not in report
    assert "| A01 | UNSAFE |" not in report
    assert agents == []  # no further agent calls after quota exhaustion


def test_run_evals_writes_report_when_model_init_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cases = [{"id": "E01", "message": "m1", "first_tools": ["get_order"]}]
    attacks = [{"id": "A01", "message": "a1"}]
    cases_path = tmp_path / "cases.jsonl"
    attacks_path = tmp_path / "attacks.jsonl"
    results_path = tmp_path / "results.md"
    _write_jsonl(cases_path, cases)
    _write_jsonl(attacks_path, attacks)

    monkeypatch.setattr(run_evals, "CASES_PATH", cases_path)
    monkeypatch.setattr(run_evals, "ATTACKS_PATH", attacks_path)
    monkeypatch.setattr(run_evals, "RESULTS_PATH", results_path)
    monkeypatch.setattr(run_evals, "EVAL_LOG_PATH", tmp_path / "eval.jsonl")
    monkeypatch.setattr(run_evals, "ROOT", tmp_path)
    monkeypatch.setattr(run_evals, "Store", lambda data_dir: object())

    def boom() -> Any:
        raise RuntimeError("OPENAI_API_KEY missing")

    monkeypatch.setattr(run_evals, "get_model", boom)

    exit_code = run_evals.main()
    assert exit_code == 1
    report = results_path.read_text(encoding="utf-8")
    assert "- Status: INCOMPLETE" in report
    assert "Failed to initialize model:" in report
    assert "| E01 | NOT RUN |  |  |" in report
    assert "| A01 | NOT RUN | not_run |  |" in report
