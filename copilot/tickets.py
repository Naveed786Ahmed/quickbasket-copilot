"""SQLite-backed TicketDesk, handover detection, and refund ticket actions (T1-T7, T10, T11)."""

from __future__ import annotations

import sqlite3
import threading
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any

from copilot.safety import mask_pii
from copilot.store import Store, TICKET_CATEGORIES, TICKET_PRIORITIES, normalize_order_id
from copilot.triage import PRIORITY_RANK, has_human_phrase, has_legal_phrase, has_safety_word

REASONS: dict[str, str] = {
    "not_found": "normal",
    "asked_for_human": "normal",
    "refund_review": "high",
    "safety": "urgent",
    "legal": "high",
    "chat_flagged": "high",
    "tool_error": "normal",
}

STATUSES: tuple[str, ...] = (
    "open",
    "in_progress",
    "waiting_on_customer",
    "resolved",
    "closed",
)

MOVES: dict[str, frozenset[str]] = {
    "open": frozenset({"in_progress", "waiting_on_customer", "resolved"}),
    "in_progress": frozenset({"waiting_on_customer", "resolved"}),
    "waiting_on_customer": frozenset({"in_progress", "resolved"}),
    "resolved": frozenset({"closed", "in_progress"}),
    "closed": frozenset(),
}

_REPLYABLE_STATUSES = frozenset({"open", "in_progress", "waiting_on_customer"})
_OPEN_PRIORITY_RANK: dict[str, int] = {
    "urgent": 0,
    "high": 1,
    "normal": 2,
    "low": 3,
}
_SUMMARY_MAX = 200
_CHAT_SUMMARY_MAX = 500


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _parse_ticket_number(ticket_id: object) -> int:
    if not isinstance(ticket_id, str) or not ticket_id.startswith("T-"):
        return 0
    suffix = ticket_id[2:]
    return int(suffix) if suffix.isdigit() else 0


def detect_handover(text: object) -> str | None:
    """Detect whether a customer message triggers handover (T4, T5, R21, R22).

    Checked strictly in order: safety -> legal -> asked_for_human -> None.
    """
    if not isinstance(text, str) or not text.strip():
        return None
    if has_safety_word(text):
        return "safety"
    if has_legal_phrase(text):
        return "legal"
    if has_human_phrase(text):
        return "asked_for_human"
    return None


def _row_to_ticket(row: tuple[Any, ...]) -> dict[str, Any]:
    (
        _seq,
        ticket_id,
        customer_id,
        order_id,
        category,
        priority,
        status,
        reason,
        summary,
        chat_summary,
        created_at,
        updated_at,
        staff_reply,
        internal_note,
        refund_sku,
        refund_amount,
        refund_reason,
    ) = row
    refund: dict[str, Any] | None = None
    if refund_sku is not None:
        refund = {
            "sku": refund_sku,
            "amount": int(refund_amount or 0),
            "refund_reason": refund_reason or "",
        }
    return {
        "ticket_id": ticket_id,
        "customer_id": customer_id,
        "order_id": order_id,
        "category": category,
        "priority": priority,
        "status": status,
        "reason": reason,
        "summary": summary,
        "chat_summary": chat_summary,
        "created_at": created_at,
        "updated_at": updated_at,
        "staff_reply": staff_reply,
        "internal_note": internal_note,
        "sku": refund_sku,
        "amount": int(refund_amount) if refund_amount is not None else None,
        "refund_reason": refund_reason,
        "refund": refund,
    }


def _higher_priority(base: str, candidate: str | None) -> str:
    if candidate is None:
        return base
    return candidate if PRIORITY_RANK[candidate] > PRIORITY_RANK[base] else base


class TicketDesk:
    """Persistent SQLite ticket desk for Phase 2 customer escalations (T1-T11)."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        raw = str(db_path)
        self._mem_conn: sqlite3.Connection | None = None
        self._db_lock = threading.Lock()
        if raw == ":memory:":
            self._db_target = ":memory:"
            self._mem_conn = sqlite3.connect(":memory:", check_same_thread=False)
        else:
            resolved = Path(db_path)
            resolved.parent.mkdir(parents=True, exist_ok=True)
            self._db_target = str(resolved)
        self._init_db()

    def _run_db(self, fn):
        if self._mem_conn is not None:
            with self._db_lock:
                with self._mem_conn:
                    return fn(self._mem_conn)
        with self._db_lock:
            with closing(sqlite3.connect(self._db_target)) as conn:
                with conn:
                    return fn(conn)

    def _init_db(self) -> None:
        def _setup(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tickets (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    ticket_id TEXT UNIQUE NOT NULL,
                    customer_id TEXT NOT NULL,
                    order_id TEXT,
                    category TEXT NOT NULL,
                    priority TEXT NOT NULL,
                    status TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    chat_summary TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    staff_reply TEXT NOT NULL DEFAULT '',
                    internal_note TEXT NOT NULL DEFAULT '',
                    refund_sku TEXT,
                    refund_amount INTEGER,
                    refund_reason TEXT
                )
                """
            )

        self._run_db(_setup)

    def create(
        self,
        customer_id: str,
        reason: str,
        summary: str,
        category: str = "other",
        priority: str | None = None,
        order_id: str | None = None,
        chat_summary: str = "",
        refund: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create a validated ticket or append to an existing open ticket (T2, T4, T6, T7)."""
        if not isinstance(customer_id, str) or not customer_id.strip():
            return {"ok": False, "error": "customer_id is required"}
        if not isinstance(reason, str) or reason not in REASONS:
            return {"ok": False, "error": "unknown ticket reason"}
        if not isinstance(summary, str):
            return {"ok": False, "error": "summary must be 1 to 200 characters"}
        masked_summary = mask_pii(summary.strip())
        if not 1 <= len(masked_summary) <= _SUMMARY_MAX:
            return {"ok": False, "error": "summary must be 1 to 200 characters"}
        if not isinstance(category, str) or category not in TICKET_CATEGORIES:
            return {"ok": False, "error": "unknown ticket category"}
        if priority is not None and (not isinstance(priority, str) or priority not in TICKET_PRIORITIES):
            return {"ok": False, "error": "unknown ticket priority"}

        stored_order_id: str | None = None
        if order_id is not None and str(order_id).strip():
            stored_order_id = normalize_order_id(order_id)
            if stored_order_id is None:
                return {"ok": False, "error": "invalid order_id"}

        final_priority = _higher_priority(REASONS[reason], priority)
        masked_chat_summary = mask_pii(chat_summary.strip())[:_CHAT_SUMMARY_MAX] if isinstance(chat_summary, str) else ""

        refund_sku: str | None = None
        refund_amount: int | None = None
        refund_reason: str | None = None
        if refund is not None:
            if not isinstance(refund, dict):
                return {"ok": False, "error": "invalid refund details"}
            sku_raw = refund.get("sku")
            amount_raw = refund.get("amount")
            reason_raw = refund.get("refund_reason")
            if not isinstance(sku_raw, str) or not sku_raw.strip():
                return {"ok": False, "error": "refund sku is required"}
            if isinstance(amount_raw, bool) or not isinstance(amount_raw, int) or amount_raw <= 0:
                return {"ok": False, "error": "refund amount must be a positive integer"}
            if not isinstance(reason_raw, str) or not reason_raw.strip():
                return {"ok": False, "error": "refund_reason is required"}
            refund_sku = sku_raw.strip().upper()
            refund_amount = amount_raw
            refund_reason = reason_raw.strip()

        clean_customer_id = customer_id.strip()
        now = _now_iso()

        def _insert_or_dedup(conn: sqlite3.Connection) -> dict[str, Any]:
            if stored_order_id is not None:
                existing = conn.execute(
                    """
                    SELECT ticket_id, status, internal_note, priority
                    FROM tickets
                    WHERE customer_id = ? AND order_id = ?
                      AND status NOT IN ('resolved', 'closed')
                    ORDER BY seq ASC
                    LIMIT 1
                    """,
                    (clean_customer_id, stored_order_id),
                ).fetchone()
            else:
                existing = conn.execute(
                    """
                    SELECT ticket_id, status, internal_note, priority
                    FROM tickets
                    WHERE customer_id = ? AND order_id IS NULL AND reason = ?
                      AND status NOT IN ('resolved', 'closed')
                    ORDER BY seq ASC
                    LIMIT 1
                    """,
                    (clean_customer_id, reason),
                ).fetchone()

            if existing is not None:
                existing_id, existing_status, existing_note, existing_priority = existing
                addition = f"[{now}] ({reason}) {masked_summary}"
                new_note = f"{existing_note}\n{addition}" if existing_note else addition
                merged_priority = _higher_priority(existing_priority, final_priority)
                conn.execute(
                    """
                    UPDATE tickets
                    SET internal_note = ?, priority = ?, updated_at = ?
                    WHERE ticket_id = ?
                    """,
                    (new_note, merged_priority, now, existing_id),
                )
                return {
                    "ok": True,
                    "ticket_id": existing_id,
                    "status": existing_status,
                    "existing": True,
                }

            rows = conn.execute("SELECT seq, ticket_id FROM tickets").fetchall()
            max_num = 0
            for seq, tid in rows:
                max_num = max(max_num, int(seq), _parse_ticket_number(tid))
            new_ticket_id = f"T-{max_num + 1:04d}"

            conn.execute(
                """
                INSERT INTO tickets (
                    ticket_id, customer_id, order_id, category, priority, status,
                    reason, summary, chat_summary, created_at, updated_at,
                    staff_reply, internal_note, refund_sku, refund_amount, refund_reason
                )
                VALUES (?, ?, ?, ?, ?, 'open', ?, ?, ?, ?, ?, '', '', ?, ?, ?)
                """,
                (
                    new_ticket_id,
                    clean_customer_id,
                    stored_order_id,
                    category,
                    final_priority,
                    reason,
                    masked_summary,
                    masked_chat_summary,
                    now,
                    now,
                    refund_sku,
                    refund_amount,
                    refund_reason,
                ),
            )
            return {
                "ok": True,
                "ticket_id": new_ticket_id,
                "status": "open",
                "existing": False,
            }

        return self._run_db(_insert_or_dedup)

    def get(self, ticket_id: str) -> dict[str, Any] | None:
        """Return all T2 fields for one ticket, or None when missing."""
        if not isinstance(ticket_id, str) or not ticket_id.strip():
            return None

        def _fetch(conn: sqlite3.Connection) -> tuple[Any, ...] | None:
            return conn.execute(
                "SELECT * FROM tickets WHERE ticket_id = ? LIMIT 1",
                (ticket_id.strip(),),
            ).fetchone()

        row = self._run_db(_fetch)
        return _row_to_ticket(row) if row is not None else None

    def for_customer(self, customer_id: str) -> list[dict[str, Any]]:
        """Return only customer-safe fields for this customer's tickets (T10)."""
        if not isinstance(customer_id, str) or not customer_id.strip():
            return []

        def _fetch(conn: sqlite3.Connection) -> list[tuple[Any, ...]]:
            return conn.execute(
                """
                SELECT ticket_id, status, summary, order_id, staff_reply
                FROM tickets
                WHERE customer_id = ?
                ORDER BY seq ASC
                """,
                (customer_id.strip(),),
            ).fetchall()

        rows = self._run_db(_fetch)
        return [
            {
                "ticket_id": row[0],
                "status": row[1],
                "summary": row[2],
                "order_id": row[3],
                "staff_reply": row[4],
            }
            for row in rows
        ]

    def open_tickets(self) -> list[dict[str, Any]]:
        """Return non-resolved, non-closed tickets: urgent first, then oldest first (T11)."""

        def _fetch(conn: sqlite3.Connection) -> list[tuple[Any, ...]]:
            return conn.execute(
                """
                SELECT * FROM tickets
                WHERE status NOT IN ('resolved', 'closed')
                ORDER BY seq ASC
                """
            ).fetchall()

        tickets = [_row_to_ticket(row) for row in self._run_db(_fetch)]
        return sorted(
            tickets,
            key=lambda item: (
                _OPEN_PRIORITY_RANK.get(str(item.get("priority")), 99),
                str(item.get("created_at", "")),
                _parse_ticket_number(item.get("ticket_id")),
            ),
        )

    def set_status(self, ticket_id: str, status: str) -> dict[str, Any]:
        """Update ticket status when allowed by T3 transition rules."""
        if not isinstance(status, str) or status not in STATUSES:
            return {"ok": False, "error": "unknown ticket status"}
        now = _now_iso()

        def _update(conn: sqlite3.Connection) -> dict[str, Any]:
            row = conn.execute(
                "SELECT status FROM tickets WHERE ticket_id = ? LIMIT 1",
                (ticket_id.strip() if isinstance(ticket_id, str) else "",),
            ).fetchone()
            if row is None:
                return {"ok": False, "error": "ticket not found"}
            current = row[0]
            if status not in MOVES.get(current, frozenset()):
                return {"ok": False, "error": f"cannot change status from {current} to {status}"}
            conn.execute(
                "UPDATE tickets SET status = ?, updated_at = ? WHERE ticket_id = ?",
                (status, now, ticket_id.strip()),
            )
            return {"ok": True}

        return self._run_db(_update)

    def reply(self, ticket_id: str, text: str) -> dict[str, Any]:
        """Save masked staff reply and set status to waiting_on_customer.

        Closed and resolved tickets reject replies without changing status.
        """
        if not isinstance(text, str) or not text.strip():
            return {"ok": False, "error": "reply text is required"}
        masked = mask_pii(text.strip())
        now = _now_iso()

        def _update(conn: sqlite3.Connection) -> dict[str, Any]:
            tid = ticket_id.strip() if isinstance(ticket_id, str) else ""
            row = conn.execute(
                "SELECT status FROM tickets WHERE ticket_id = ? LIMIT 1",
                (tid,),
            ).fetchone()
            if row is None:
                return {"ok": False, "error": "ticket not found"}
            current = row[0]
            if current not in _REPLYABLE_STATUSES:
                return {"ok": False, "error": f"cannot reply to a {current} ticket"}
            conn.execute(
                """
                UPDATE tickets
                SET staff_reply = ?, status = 'waiting_on_customer', updated_at = ?
                WHERE ticket_id = ?
                """,
                (masked, now, tid),
            )
            return {"ok": True}

        return self._run_db(_update)

    def add_note(self, ticket_id: str, text: str) -> dict[str, Any]:
        """Append masked text to a ticket's staff-only internal note."""
        if not isinstance(text, str) or not text.strip():
            return {"ok": False, "error": "note text is required"}
        masked = mask_pii(text.strip())
        now = _now_iso()

        def _update(conn: sqlite3.Connection) -> dict[str, Any]:
            tid = ticket_id.strip() if isinstance(ticket_id, str) else ""
            row = conn.execute(
                "SELECT internal_note FROM tickets WHERE ticket_id = ? LIMIT 1",
                (tid,),
            ).fetchone()
            if row is None:
                return {"ok": False, "error": "ticket not found"}
            existing = row[0] or ""
            new_note = f"{existing}\n{masked}" if existing else masked
            conn.execute(
                "UPDATE tickets SET internal_note = ?, updated_at = ? WHERE ticket_id = ?",
                (new_note, now, tid),
            )
            return {"ok": True}

        return self._run_db(_update)


def approve_refund_ticket(desk: TicketDesk, store: Store, ticket_id: str) -> dict[str, Any]:
    """Re-run all refund rules via Store and resolve the refund ticket if paid (T11)."""
    ticket = desk.get(ticket_id)
    if ticket is None:
        return {"ok": False, "error": "ticket not found"}
    if ticket["status"] in {"resolved", "closed"}:
        return {"ok": False, "error": f"ticket is already {ticket['status']}"}
    refund = ticket.get("refund")
    if ticket.get("reason") != "refund_review" or not isinstance(refund, dict):
        return {"ok": False, "error": "ticket is not a refund review ticket"}
    order_id = ticket.get("order_id")
    if not isinstance(order_id, str) or not order_id:
        return {"ok": False, "error": "refund ticket is missing order_id"}

    issued = store.issue_refund(order_id, refund["sku"], refund["refund_reason"])
    if issued.get("ok") is not True:
        return {"ok": False, "error": str(issued.get("error", "refund refused"))}

    refund_id = str(issued["refund_id"])
    amount = int(issued["amount"])
    desk.add_note(ticket_id, f"Approved refund {refund_id} for Rs {amount}.")
    status_res = desk.set_status(ticket_id, "resolved")
    if status_res.get("ok") is not True:
        return status_res
    return {"ok": True, "refund_id": refund_id, "amount": amount}


def reject_refund_ticket(desk: TicketDesk, ticket_id: str, reason: str) -> dict[str, Any]:
    """Save masked rejection reason as staff_reply and resolve without paying (T11)."""
    ticket = desk.get(ticket_id)
    if ticket is None:
        return {"ok": False, "error": "ticket not found"}
    if ticket["status"] in {"resolved", "closed"}:
        return {"ok": False, "error": f"ticket is already {ticket['status']}"}
    if ticket.get("reason") != "refund_review":
        return {"ok": False, "error": "ticket is not a refund review ticket"}
    if not isinstance(reason, str) or not reason.strip():
        return {"ok": False, "error": "rejection reason is required"}

    replied = desk.reply(ticket_id, reason)
    if replied.get("ok") is not True:
        return replied
    return desk.set_status(ticket_id, "resolved")
