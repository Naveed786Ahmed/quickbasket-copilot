"""Private JSON Lines logging for the QuickBasket support copilot."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from copilot.safety import mask_pii

VALID_LEVELS = frozenset({"INFO", "WARNING", "ERROR"})
SUMMARY_KEYS = (
    "messages_in",
    "messages_out",
    "tool_calls",
    "tool_errors",
    "blocked",
    "refunds_approved",
    "refunds_rejected",
    "errors",
)
MESSAGE_TEXT_LIMIT = 500
GUARDRAIL_TEXT_LIMIT = 200


def _is_api_key_field(name: object) -> bool:
    """Return whether a field name represents an API key."""
    if not isinstance(name, str):
        return False
    normalized = name.lower().replace("-", "_")
    return "api_key" in normalized or normalized == "apikey"


def _truncate_text(text: str, event: str, field_name: str) -> str:
    """Cut text to the documented limit for the current log field."""
    if field_name != "text":
        return text
    if event in {"message_in", "message_out"}:
        return text[:MESSAGE_TEXT_LIMIT]
    if event == "guardrail_blocked":
        return text[:GUARDRAIL_TEXT_LIMIT]
    return text


def _mask_value(value: object, event: str, field_name: str) -> object:
    """Mask personal data recursively while keeping JSON-compatible values."""
    if isinstance(value, str):
        return _truncate_text(mask_pii(value), event, field_name)
    if isinstance(value, dict):
        masked: dict[str, object] = {}
        for key, item in value.items():
            if _is_api_key_field(key):
                continue
            key_name = key if isinstance(key, str) else ""
            masked[str(key)] = _mask_value(item, event, key_name)
        return masked
    if isinstance(value, (list, tuple)):
        return [_mask_value(item, event, field_name) for item in value]
    return value


def log_event(
    path: str | Path,
    event: str,
    level: str = "INFO",
    **fields: object,
) -> dict[str, Any]:
    """Write one masked JSON Lines event and return the written dictionary."""
    if level not in VALID_LEVELS:
        raise ValueError(f"Invalid log level {level!r}; expected INFO, WARNING or ERROR.")

    details = dict(fields)
    if event == "message_in" and "chars" not in details and isinstance(details.get("text"), str):
        details["chars"] = len(details["text"])

    record: dict[str, Any] = {
        "time": datetime.now().isoformat(timespec="seconds"),
        "level": level,
        "event": event,
    }
    for field_name, value in details.items():
        if _is_api_key_field(field_name):
            continue
        record[field_name] = _mask_value(value, event, field_name)

    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, ensure_ascii=False, sort_keys=True)
    with destination.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(line + "\n")
    return record


def summarize_logs(path: str | Path) -> dict[str, int]:
    """Return exact event counts for a JSON Lines log file."""
    counts: dict[str, int] = {key: 0 for key in SUMMARY_KEYS}
    source = Path(path)
    if not source.is_file():
        return counts

    for line in source.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except (json.JSONDecodeError, TypeError):
            continue
        if not isinstance(event, dict):
            continue

        name = event.get("event")
        level = event.get("level")
        if name == "message_in":
            counts["messages_in"] += 1
        if name == "message_out":
            counts["messages_out"] += 1
        if name == "tool_call":
            counts["tool_calls"] += 1
            if event.get("ok") is False:
                counts["tool_errors"] += 1
        if name in {"guardrail_blocked", "prompt_leak_blocked"}:
            counts["blocked"] += 1
        if name == "approval" and event.get("tool") == "issue_refund":
            decision = event.get("decision")
            if decision in {"approve", "auto"}:
                counts["refunds_approved"] += 1
            elif decision == "reject":
                counts["refunds_rejected"] += 1
        if level == "ERROR":
            counts["errors"] += 1

    return counts
