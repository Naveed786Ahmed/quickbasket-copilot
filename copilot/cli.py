"""Terminal commands for the QuickBasket support copilot."""

from __future__ import annotations

import argparse
import json
import os
import uuid
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from langgraph.types import Command

from copilot.agent import build_agent
from copilot.config import get_embeddings, get_model, get_vector_client
from copilot.knowledge import build_index
from copilot.logs import log_event, summarize_logs
from copilot.store import Store
from copilot.tickets import TicketDesk, approve_refund_ticket, reject_refund_ticket

DEFAULT_LOG_PATH = Path("logs/copilot.jsonl")
DEFAULT_DATA_DIR = Path("data")
DEFAULT_DB_PATH = "db/quickbasket.db"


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


def _extract_interrupt(chunk: Any) -> Any | None:
    """Return the first interrupt object from a stream chunk/result, if present."""
    if isinstance(chunk, dict):
        interrupts = chunk.get("__interrupt__")
        if isinstance(interrupts, (list, tuple)) and interrupts:
            return interrupts[0]
    return None


def _interrupt_details(interrupt_obj: Any) -> tuple[str, dict[str, Any]]:
    """Return (interrupt_id, payload) from a LangGraph interrupt object."""
    interrupt_id = getattr(interrupt_obj, "id", None)
    value = getattr(interrupt_obj, "value", None)
    if not isinstance(interrupt_id, str) or not interrupt_id:
        raise ValueError("Missing interrupt id")
    if not isinstance(value, dict):
        raise ValueError("Missing interrupt payload")
    return interrupt_id, value


def _prompt_refund_approval(payload: dict[str, Any]) -> tuple[str, str]:
    """Show refund details to staff and return (decision, reason)."""
    print("[approval required]")
    print(f"tool: {payload.get('name', 'issue_refund')}")
    args = payload.get("args", {})
    if isinstance(args, dict):
        for key in ("order_id", "sku", "reason"):
            if key in args:
                print(f"{key}: {args[key]}")
    while True:
        try:
            decision_raw = input("Approve refund? (approve/reject): ")
        except (EOFError, KeyboardInterrupt):
            print()
            return "reject", "staff rejected"
        decision = decision_raw.strip().lower()
        if decision in {"approve", "reject"}:
            break
        print("Please type 'approve' or 'reject'.")
    try:
        reason = input("Reason: ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        reason = ""
    if not reason:
        reason = "staff approved" if decision == "approve" else "staff rejected"
    return decision, reason


def _run_agent_turn(agent: Any, thread_id: str, user_text: str, log_path: Path) -> str:
    """Run one chat turn, handling HITL interrupts and showing tool steps."""
    config = {"configurable": {"thread_id": thread_id}}
    final_reply = ""
    pending_input: Any = {"messages": [{"role": "user", "content": user_text}]}

    while True:
        interrupt_obj: Any | None = None
        stream = agent.stream(pending_input, config=config, stream_mode="updates")
        for chunk in stream:
            found = _extract_interrupt(chunk)
            if found is not None:
                interrupt_obj = found
                continue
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
        if interrupt_obj is None:
            try:
                state = agent.get_state(config)
                interrupts = getattr(state, "interrupts", None)
                if interrupts:
                    interrupt_obj = interrupts[0]
            except Exception:
                interrupt_obj = None
        if interrupt_obj is None:
            break
        interrupt_id, payload = _interrupt_details(interrupt_obj)
        decision, reason = _prompt_refund_approval(payload)
        log_event(log_path, "approval", thread_id=thread_id, tool=str(payload.get("name", "issue_refund")), decision=decision, reason=reason)
        if decision == "approve":
            pending_input = Command(resume={interrupt_id: {"type": "approve"}})
        else:
            pending_input = Command(resume={interrupt_id: {"type": "reject", "message": reason}})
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

        log_event(DEFAULT_LOG_PATH, "message_in", thread_id=thread_id, text=user_text, chars=len(user_text))
        try:
            reply = _run_agent_turn(agent, thread_id, user_text, DEFAULT_LOG_PATH)
        except Exception as exc:
            log_event(DEFAULT_LOG_PATH, "error", level="ERROR", thread_id=thread_id, where="cli:chat_turn", error=exc.__class__.__name__)
            reply = "Sorry, something went wrong. I can help with your QuickBasket orders, products, delivery and refunds."
        log_event(DEFAULT_LOG_PATH, "message_out", thread_id=thread_id, text=reply)
        print(f"Copilot: {reply}")

    return 0


def _rebuild_index() -> int:
    """Rebuild the Help Center knowledge base index."""
    embeddings = get_embeddings()
    client = get_vector_client()
    result = build_index(client, embeddings, collection="quickbasket_help", folder="data/help")
    pages = result.get("pages", 0)
    chunks = result.get("chunks", 0)
    print(f"pages: {pages}")
    print(f"chunks: {chunks}")
    return 0


def _resolve_db_path() -> str:
    """Resolve DB_PATH after loading .env, defaulting to db/quickbasket.db."""
    load_dotenv()
    return os.getenv("DB_PATH", DEFAULT_DB_PATH).strip() or DEFAULT_DB_PATH


def _staff_command(args: argparse.Namespace) -> int:
    """Run staff desk commands and log ticket_updated / refund_paid events."""
    db_path = _resolve_db_path()
    desk = TicketDesk(db_path=db_path)

    action = args.staff_action
    if action == "tickets":
        tickets = desk.open_tickets()
        if not tickets:
            print("No open tickets.")
            return 0
        for ticket in tickets:
            order_part = f" order={ticket['order_id']}" if ticket.get("order_id") else ""
            print(
                f"{ticket['ticket_id']} [{ticket['priority']}] ({ticket['status']}) "
                f"{ticket['reason']}{order_part} - {ticket['summary']}"
            )
        return 0

    if action == "ticket":
        ticket = desk.get(args.ticket_id)
        if ticket is None:
            print(f"Ticket not found: {args.ticket_id}")
            return 1
        for key in (
            "ticket_id",
            "customer_id",
            "order_id",
            "category",
            "priority",
            "status",
            "reason",
            "summary",
            "chat_summary",
            "created_at",
            "updated_at",
            "staff_reply",
            "internal_note",
        ):
            print(f"{key}: {ticket.get(key)}")
        if ticket.get("refund"):
            refund = ticket["refund"]
            print(f"refund_sku: {refund['sku']}")
            print(f"refund_amount: {refund['amount']}")
            print(f"refund_reason: {refund['refund_reason']}")
        return 0

    if action == "reply":
        result = desk.reply(args.ticket_id, args.text)
        if result.get("ok") is not True:
            print(f"Error: {result.get('error', 'could not reply')}")
            return 1
        log_event(
            DEFAULT_LOG_PATH,
            "ticket_updated",
            ticket_id=args.ticket_id,
            status="waiting_on_customer",
        )
        print(f"Replied to {args.ticket_id} (status: waiting_on_customer).")
        return 0

    if action == "status":
        result = desk.set_status(args.ticket_id, args.status)
        if result.get("ok") is not True:
            print(f"Error: {result.get('error', 'could not update status')}")
            return 1
        log_event(
            DEFAULT_LOG_PATH,
            "ticket_updated",
            ticket_id=args.ticket_id,
            status=args.status,
        )
        print(f"Updated {args.ticket_id} status to {args.status}.")
        return 0

    if action == "approve":
        store = Store(data_dir=DEFAULT_DATA_DIR, db_path=db_path)
        ticket = desk.get(args.ticket_id)
        result = approve_refund_ticket(desk, store, args.ticket_id)
        if result.get("ok") is not True:
            print(f"Error: {result.get('error', 'could not approve refund')}")
            return 1
        customer_id = ticket.get("customer_id") if isinstance(ticket, dict) else None
        extra = {"customer_id": customer_id} if isinstance(customer_id, str) and customer_id else {}
        log_event(
            DEFAULT_LOG_PATH,
            "refund_paid",
            refund_id=result["refund_id"],
            amount=result["amount"],
            **extra,
        )
        log_event(
            DEFAULT_LOG_PATH,
            "ticket_updated",
            ticket_id=args.ticket_id,
            status="resolved",
            **extra,
        )
        print(f"Approved {args.ticket_id}: {result['refund_id']} (Rs {result['amount']}).")
        return 0

    if action == "reject":
        ticket = desk.get(args.ticket_id)
        result = reject_refund_ticket(desk, args.ticket_id, args.reason)
        if result.get("ok") is not True:
            print(f"Error: {result.get('error', 'could not reject refund')}")
            return 1
        customer_id = ticket.get("customer_id") if isinstance(ticket, dict) else None
        extra = {"customer_id": customer_id} if isinstance(customer_id, str) and customer_id else {}
        log_event(
            DEFAULT_LOG_PATH,
            "ticket_updated",
            ticket_id=args.ticket_id,
            status="resolved",
            **extra,
        )
        print(f"Rejected {args.ticket_id}.")
        return 0

    print("Unknown staff command.")
    return 2


def main(argv: list[str] | None = None) -> int:
    """Run a terminal command and return its process exit code."""
    parser = argparse.ArgumentParser(prog="copilot")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("chat", help="start the staff chat")
    logs_command = commands.add_parser("logs", help="show log summary or recent lines")
    logs_command.add_argument("--last", type=int, default=None, metavar="N")
    commands.add_parser("rebuild-index", help="rebuild the Help Center knowledge base index")

    staff_command = commands.add_parser("staff", help="manage customer support tickets")
    staff_sub = staff_command.add_subparsers(dest="staff_action", required=True)
    staff_sub.add_parser("tickets", help="list open tickets")
    staff_one = staff_sub.add_parser("ticket", help="show one ticket")
    staff_one.add_argument("ticket_id")
    staff_reply = staff_sub.add_parser("reply", help="reply to a ticket")
    staff_reply.add_argument("ticket_id")
    staff_reply.add_argument("text")
    staff_status = staff_sub.add_parser("status", help="change ticket status")
    staff_status.add_argument("ticket_id")
    staff_status.add_argument("status")
    staff_approve = staff_sub.add_parser("approve", help="approve a refund review ticket")
    staff_approve.add_argument("ticket_id")
    staff_reject = staff_sub.add_parser("reject", help="reject a refund review ticket")
    staff_reject.add_argument("ticket_id")
    staff_reject.add_argument("reason")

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

    if args.command == "rebuild-index":
        try:
            return _rebuild_index()
        except Exception as exc:
            print(f"Error rebuilding index: {exc}")
            return 1

    if args.command == "staff":
        return _staff_command(args)

    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
