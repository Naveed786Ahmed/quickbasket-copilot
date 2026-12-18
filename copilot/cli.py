"""Terminal commands for the QuickBasket support copilot."""

from __future__ import annotations

import argparse
import json
import uuid
from pathlib import Path
from typing import Any

from copilot.agent import build_agent
from copilot.config import get_model
from copilot.logs import log_event, summarize_logs
from copilot.store import Store

DEFAULT_LOG_PATH = Path("logs/copilot.jsonl")
DEFAULT_DATA_DIR = Path("data")


def _print_summary(path: Path) -> None:
    """Print the exact log summary counts in a readable form."""
    summary = summarize_logs(path)
    for key, value in summary.items():
        print(f"{key}: {value}")


def _print_last(path: Path, count: int) -> None:
    """Print the last log lines in a readable form."""
    if not path.is_file():
        print("No log entries yet.")
        return

    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    for line in lines[-count:]:
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            print(line)
            continue
        if not isinstance(event, dict):
            print(line)
            continue

        time_text = event.get("time", "")
        level = event.get("level", "")
        name = event.get("event", "")
        extras: list[str] = []
        for key, value in event.items():
            if key in {"time", "level", "event", "thread_id"}:
                continue
            rendered = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
            extras.append(f"{key}={rendered}")
        suffix = " " + " ".join(extras) if extras else ""
        print(f"{time_text} {level} {name}{suffix}")


def _message_text(content: object) -> str:
    """Return readable text from a model message content value."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and "text" in item:
                parts.append(str(item["text"]))
        return "".join(parts)
    return str(content) if content is not None else ""


def _run_agent_turn(agent: Any, thread_id: str, user_text: str) -> str:
    """Stream one chat turn, show tool steps and return the final reply."""
    config = {"configurable": {"thread_id": thread_id}}
    final_reply = ""
    stream = agent.stream(
        {"messages": [{"role": "user", "content": user_text}]},
        config=config,
        stream_mode="updates",
    )
    for chunk in stream:
        if not isinstance(chunk, dict):
            continue
        for update in chunk.values():
            if not isinstance(update, dict):
                continue
            messages = update.get("messages", [])
            if not isinstance(messages, list):
                continue
            for message in messages:
                message_type = getattr(message, "type", None)
                if message_type == "tool":
                    print(f"[tool] {getattr(message, 'name', 'tool')}")
                elif message_type == "ai":
                    text = _message_text(getattr(message, "content", ""))
                    if text:
                        final_reply = text
    return final_reply or "I could not complete that request."


def _chat() -> int:
    """Run the staff terminal chat loop."""
    model = get_model()
    store = Store(data_dir=DEFAULT_DATA_DIR)
    agent = build_agent(model, store, log_path=DEFAULT_LOG_PATH)
    thread_id = str(uuid.uuid4())
    print("QuickBasket support chat. Type 'new' for a new chat or 'exit' to stop.")

    while True:
        try:
            raw_text = input("You: ")
        except (EOFError, KeyboardInterrupt):
            print()
            break

        user_text = raw_text.strip()
        if not user_text:
            continue
        command = user_text.lower()
        if command == "exit":
            break
        if command == "new":
            thread_id = str(uuid.uuid4())
            print("Started a new chat.")
            continue

        log_event(
            DEFAULT_LOG_PATH,
            "message_in",
            thread_id=thread_id,
            text=user_text,
            chars=len(user_text),
        )
        reply = _run_agent_turn(agent, thread_id, user_text)
        log_event(DEFAULT_LOG_PATH, "message_out", thread_id=thread_id, text=reply)
        print(f"Copilot: {reply}")

    return 0


def main(argv: list[str] | None = None) -> int:
    """Run a terminal command and return its process exit code."""
    parser = argparse.ArgumentParser(prog="copilot")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("chat", help="start the staff chat")
    logs_command = commands.add_parser("logs", help="show log summary or recent lines")
    logs_command.add_argument("--last", type=int, default=None, metavar="N")
    args = parser.parse_args(argv)

    if args.command == "chat":
        return _chat()

    if args.command == "logs":
        if args.last is not None and args.last <= 0:
            print("--last must be a positive number.")
            return 2
        if args.last is None:
            _print_summary(DEFAULT_LOG_PATH)
        else:
            _print_last(DEFAULT_LOG_PATH, args.last)
        return 0

    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
