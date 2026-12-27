"""Offline tests for Feature 6: Tickets, Handover, Persistence and Staff Desk."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import copilot.cli as cli
from copilot.store import Store
from tests.fakes import FakeChatModel

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
TODAY = "2026-12-21"


def test_X3_store_persists_refunds_in_sqlite(tmp_path: Path) -> None:
    db_file = tmp_path / "db" / "quickbasket.db"
    store = Store(data_dir=DATA_DIR, today=TODAY, db_path=db_file)

    result = store.issue_refund("QB-1001", "F-102", "damaged")
    assert result == {"ok": True, "refund_id": "RF-0001", "amount": 520}
    assert db_file.is_file()

    with sqlite3.connect(db_file) as conn:
        rows = conn.execute(
            "SELECT refund_id, order_id, sku, reason, amount FROM store_refunds"
        ).fetchall()
    assert rows == [("RF-0001", "QB-1001", "F-102", "damaged", 520)]


def test_X3_store_refunds_and_R13_survive_restart(tmp_path: Path) -> None:
    db_file = tmp_path / "quickbasket.db"

    first = Store(data_dir=DATA_DIR, today=TODAY, db_path=db_file)
    assert first.issue_refund("QB-1001", "F-102", "damaged") == {
        "ok": True,
        "refund_id": "RF-0001",
        "amount": 520,
    }
    ticket_res = first.create_ticket("Delayed item", "delivery_problem", "normal", order_id="QB-1001")
    assert ticket_res == {"ok": True, "ticket_id": "T-0001"}

    # Simulate restart with a brand-new Store instance pointing at the same DB file.
    reloaded = Store(data_dir=DATA_DIR, today=TODAY, db_path=db_file)
    assert reloaded.list_refunds() == [
        {
            "refund_id": "RF-0001",
            "order_id": "QB-1001",
            "sku": "F-102",
            "reason": "damaged",
            "amount": 520,
        }
    ]
    assert reloaded.list_tickets() == [
        {
            "ticket_id": "T-0001",
            "summary": "Delayed item",
            "category": "delivery_problem",
            "priority": "normal",
            "order_id": "QB-1001",
        }
    ]

    # R13 duplicate-refund refusal must survive restart (case-insensitive SKU too).
    duplicate = reloaded.issue_refund("QB-1001", "f-102", "damaged")
    assert duplicate["ok"] is False
    assert "already refunded" in str(duplicate["error"]).lower()

    # Next valid refund continues sequential numbering.
    second = reloaded.issue_refund("QB-1001", "G-201", "damaged")
    assert second == {"ok": True, "refund_id": "RF-0002", "amount": 2350}


def test_X3_store_without_db_path_stays_in_memory_and_isolated(tmp_path: Path) -> None:
    store_a = Store(data_dir=DATA_DIR, today=TODAY)
    store_b = Store(data_dir=DATA_DIR, today=TODAY, db_path=None)

    assert store_a.issue_refund("QB-1001", "F-102", "damaged")["ok"] is True
    assert store_b.list_refunds() == []
    assert store_b.check_refund("QB-1001", "F-102", "damaged")["eligible"] is True
    assert list(tmp_path.glob("*.db")) == []


def test_X3_store_separate_db_paths_do_not_share_refunds(tmp_path: Path) -> None:
    db_a = tmp_path / "a.db"
    db_b = tmp_path / "b.db"

    store_a = Store(data_dir=DATA_DIR, today=TODAY, db_path=db_a)
    store_b = Store(data_dir=DATA_DIR, today=TODAY, db_path=db_b)

    assert store_a.issue_refund("QB-1001", "F-102", "damaged") == {
        "ok": True,
        "refund_id": "RF-0001",
        "amount": 520,
    }
    assert store_b.list_refunds() == []
    assert store_b.issue_refund("QB-1001", "F-102", "damaged") == {
        "ok": True,
        "refund_id": "RF-0001",
        "amount": 520,
    }


def test_X3_store_with_db_path_still_enforces_refund_rules(tmp_path: Path) -> None:
    db_file = tmp_path / "rules.db"
    store = Store(data_dir=DATA_DIR, today=TODAY, db_path=db_file)

    # Fresh item does not allow changed_mind (R10).
    refused_reason = store.issue_refund("QB-1001", "F-102", "changed_mind")
    assert refused_reason["ok"] is False
    # Out-for-delivery order QB-1005 cannot be refunded (R7).
    refused_status = store.issue_refund("QB-1005", "F-102", "damaged")
    assert refused_status["ok"] is False
    # Unknown SKU refused (R8).
    refused_sku = store.issue_refund("QB-1001", "NO-SKU", "damaged")
    assert refused_sku["ok"] is False
    assert store.list_refunds() == []

    # Refused attempts must not consume RF-0001 (R14).
    accepted = store.issue_refund("QB-1001", "F-102", "damaged")
    assert accepted == {"ok": True, "refund_id": "RF-0001", "amount": 520}


class _FakeSearch:
    """Minimal HelpSearch double for Feature 6 integration tests."""

    def search(self, query: str) -> dict[str, Any]:
        return {"found": False, "results": [], "error": None}


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _login(client: TestClient, customer_id: str = "C-101", last4: str = "4567") -> dict[str, Any]:
    resp = client.post("/api/login", json={"customer_id": customer_id, "last4": last4})
    assert resp.status_code == 200
    return resp.json()


# ---------------------------------------------------------------------------
# T1 - T5: TicketDesk persistence, fields, transitions, reasons, handover
# ---------------------------------------------------------------------------


def test_T1_ticket_desk_persists_tickets_and_numbering_across_restart(tmp_path: Path) -> None:
    from copilot.tickets import TicketDesk

    db_file = tmp_path / "nested" / "tickets.db"
    desk1 = TicketDesk(db_path=str(db_file))
    created = desk1.create(
        customer_id="C-101",
        reason="refund_review",
        summary="Refund review for G-201 on QB-1001",
        category="refund",
        order_id="qb1001",
        chat_summary="Customer requested refund for damaged rice.",
        refund={"sku": "G-201", "amount": 2350, "refund_reason": "damaged"},
    )
    assert created == {"ok": True, "ticket_id": "T-0001", "status": "open", "existing": False}

    # New instance opens same SQLite file.
    desk2 = TicketDesk(db_path=str(db_file))
    ticket = desk2.get("T-0001")
    assert ticket is not None
    assert ticket["ticket_id"] == "T-0001"
    assert ticket["customer_id"] == "C-101"
    assert ticket["order_id"] == "QB-1001"
    assert ticket["category"] == "refund"
    assert ticket["priority"] == "high"
    assert ticket["status"] == "open"
    assert ticket["reason"] == "refund_review"
    assert ticket["refund"] == {"sku": "G-201", "amount": 2350, "refund_reason": "damaged"}

    second = desk2.create(customer_id="C-102", reason="not_found", summary="Missing policy")
    assert second == {"ok": True, "ticket_id": "T-0002", "status": "open", "existing": False}


def test_T2_ticket_fields_mask_pii_and_validate_lengths() -> None:
    from copilot.tickets import TicketDesk

    desk = TicketDesk(":memory:")
    assert desk.create("C-101", "not_found", "")["ok"] is False
    assert desk.create("C-101", "not_found", "x" * 201)["ok"] is False
    assert desk.create("C-101", "bogus_reason", "Valid summary")["ok"] is False

    res = desk.create(
        customer_id="C-101",
        reason="not_found",
        summary="Call me on 0300-1234567",
        chat_summary="Phone 0300-1234567 " + ("a" * 600),
    )
    assert res["ok"] is True
    ticket = desk.get(res["ticket_id"])
    assert ticket is not None
    assert "0300-1234567" not in ticket["summary"]
    assert "[PHONE]" in ticket["summary"]
    assert "0300-1234567" not in ticket["chat_summary"]
    assert len(ticket["chat_summary"]) <= 500
    assert ticket["created_at"]
    assert ticket["updated_at"]
    assert ticket["staff_reply"] == ""
    assert ticket["internal_note"] == ""

    assert desk.add_note(res["ticket_id"], "Internal 0300-9999999")["ok"] is True
    updated = desk.get(res["ticket_id"])
    assert updated is not None
    assert "[PHONE]" in updated["internal_note"]
    assert "0300-9999999" not in updated["internal_note"]


def test_T3_status_transitions_follow_exact_matrix() -> None:
    from copilot.tickets import MOVES, STATUSES, TicketDesk

    assert STATUSES == ("open", "in_progress", "waiting_on_customer", "resolved", "closed")
    assert set(MOVES["open"]) == {"in_progress", "waiting_on_customer", "resolved"}
    assert set(MOVES["in_progress"]) == {"waiting_on_customer", "resolved"}
    assert set(MOVES["waiting_on_customer"]) == {"in_progress", "resolved"}
    assert set(MOVES["resolved"]) == {"closed", "in_progress"}
    assert set(MOVES["closed"]) == set()

    desk = TicketDesk(":memory:")
    tid = desk.create("C-101", "not_found", "Check transition")["ticket_id"]

    # open -> closed is disallowed directly.
    assert desk.set_status(tid, "closed")["ok"] is False
    assert desk.get(tid)["status"] == "open"

    # valid lifecycle: open -> in_progress -> resolved -> closed
    assert desk.set_status(tid, "in_progress") == {"ok": True}
    assert desk.set_status(tid, "resolved") == {"ok": True}
    assert desk.set_status(tid, "in_progress") == {"ok": True}
    assert desk.set_status(tid, "waiting_on_customer") == {"ok": True}
    assert desk.set_status(tid, "resolved") == {"ok": True}
    assert desk.set_status(tid, "closed") == {"ok": True}

    # closed is final.
    assert desk.set_status(tid, "open")["ok"] is False
    assert desk.set_status(tid, "in_progress")["ok"] is False
    assert desk.get(tid)["status"] == "closed"

    # nonexistent ticket.
    assert desk.get("T-9999") is None
    assert desk.set_status("T-9999", "resolved")["ok"] is False


def test_T4_default_priorities_and_priority_merge() -> None:
    from copilot.tickets import REASONS, TicketDesk

    assert REASONS == {
        "not_found": "normal",
        "asked_for_human": "normal",
        "refund_review": "high",
        "safety": "urgent",
        "legal": "high",
        "chat_flagged": "high",
        "tool_error": "normal",
    }

    desk = TicketDesk(":memory:")
    for reason, expected_priority in REASONS.items():
        res = desk.create("C-101", reason, f"Summary for {reason}")
        assert res["ok"] is True
        assert desk.get(res["ticket_id"])["priority"] == expected_priority

    # T6 merge: keep higher priority of REASONS[reason] and explicit priority.
    legal_low = desk.create("C-102", "legal", "Legal with lower priority", priority="low")
    assert desk.get(legal_low["ticket_id"])["priority"] == "high"

    nf_urgent = desk.create("C-103", "not_found", "Not found raised to urgent", priority="urgent")
    assert desk.get(nf_urgent["ticket_id"])["priority"] == "urgent"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("My kettle has smoke and I want a lawyer and manager", "safety"),
        ("I will call a lawyer and talk to a human", "legal"),
        ("Please let me talk to a   person", "asked_for_human"),
        ("Mujhe insaan se baat karni hai", "asked_for_human"),
        ("banday se baat karao", "asked_for_human"),
        ("Do you sell sparkling water?", None),
        ("Great hospitality, courtesy, not illegally packed", None),
        ("What are your delivery charges?", None),
    ],
)
def test_T5_detect_handover_order_phrases_and_boundaries(text: str, expected: str | None) -> None:
    from copilot.tickets import detect_handover

    assert detect_handover(text) == expected


# ---------------------------------------------------------------------------
# T7 & T10: Deduplication & customer-safe ticket projection
# ---------------------------------------------------------------------------


def test_T7_dedup_open_tickets_and_new_ticket_after_resolve() -> None:
    from copilot.tickets import TicketDesk

    desk = TicketDesk(":memory:")

    # With order_id: dedup by (customer_id, order_id).
    first = desk.create("C-101", "not_found", "Order issue 1", order_id="QB-1001")
    assert first == {"ok": True, "ticket_id": "T-0001", "status": "open", "existing": False}

    dup_order = desk.create("C-101", "asked_for_human", "Order follow-up", order_id="qb1001")
    assert dup_order == {"ok": True, "ticket_id": "T-0001", "status": "open", "existing": True}
    assert "Order follow-up" in desk.get("T-0001")["internal_note"]

    # Without order_id: dedup by (customer_id, reason).
    no_order_1 = desk.create("C-101", "asked_for_human", "Need agent 1")
    no_order_2 = desk.create("C-101", "asked_for_human", "Need agent 2")
    assert no_order_1["ticket_id"] == "T-0002"
    assert no_order_1["existing"] is False
    assert no_order_2 == {"ok": True, "ticket_id": "T-0002", "status": "open", "existing": True}

    # Resolving allows a new ticket.
    assert desk.set_status("T-0001", "resolved") == {"ok": True}
    after_resolve = desk.create("C-101", "not_found", "New issue", order_id="QB-1001")
    assert after_resolve["ticket_id"] == "T-0003"
    assert after_resolve["existing"] is False


def test_T10_for_customer_hides_internal_fields_and_other_customers() -> None:
    from copilot.tickets import TicketDesk

    desk = TicketDesk(":memory:")
    t1 = desk.create("C-101", "not_found", "C-101 ticket", order_id="QB-1001")["ticket_id"]
    desk.add_note(t1, "TOP-SECRET-INTERNAL-NOTE")
    desk.reply(t1, "We are checking this.")
    desk.create("C-102", "not_found", "C-102 private ticket", order_id="QB-1002")

    rows = desk.for_customer("C-101")
    assert len(rows) == 1
    assert set(rows[0].keys()) == {"ticket_id", "status", "summary", "order_id", "staff_reply"}
    assert rows[0]["ticket_id"] == t1
    assert rows[0]["status"] == "waiting_on_customer"
    assert rows[0]["staff_reply"] == "We are checking this."


# ---------------------------------------------------------------------------
# T11: Open ordering, reply restrictions, refund approval & rejection
# ---------------------------------------------------------------------------


def test_T11_open_tickets_ordering_and_reply_rules() -> None:
    from copilot.tickets import TicketDesk

    desk = TicketDesk(":memory:")
    t_normal = desk.create("C-101", "not_found", "Older normal")["ticket_id"]
    t_urgent_1 = desk.create("C-102", "safety", "Older urgent")["ticket_id"]
    t_urgent_2 = desk.create("C-103", "safety", "Newer urgent")["ticket_id"]
    t_resolved = desk.create("C-104", "safety", "Resolved urgent")["ticket_id"]
    desk.set_status(t_resolved, "resolved")

    ordered = [t["ticket_id"] for t in desk.open_tickets()]
    assert ordered == [t_urgent_1, t_urgent_2, t_normal]

    # reply() works on open, in_progress, waiting_on_customer -> waiting_on_customer.
    assert desk.reply(t_normal, "First reply") == {"ok": True}
    assert desk.get(t_normal)["status"] == "waiting_on_customer"
    assert desk.set_status(t_normal, "in_progress") == {"ok": True}
    assert desk.reply(t_normal, "Second reply") == {"ok": True}
    assert desk.get(t_normal)["status"] == "waiting_on_customer"
    assert desk.reply(t_normal, "Third reply") == {"ok": True}
    assert desk.get(t_normal)["status"] == "waiting_on_customer"

    # reply() rejected on resolved and closed tickets with no status change.
    assert desk.reply(t_resolved, "Too late")["ok"] is False
    assert desk.get(t_resolved)["status"] == "resolved"
    assert desk.set_status(t_resolved, "closed") == {"ok": True}
    assert desk.reply(t_resolved, "Still closed")["ok"] is False
    assert desk.get(t_resolved)["status"] == "closed"


def test_T11_approve_and_reject_refund_tickets_recheck_rules(tmp_path: Path) -> None:
    from copilot.tickets import TicketDesk, approve_refund_ticket, reject_refund_ticket

    db_file = tmp_path / "refund_desk.db"
    desk = TicketDesk(db_path=str(db_file))
    store = Store(data_dir=DATA_DIR, today=TODAY, db_path=db_file)

    # Non-refund ticket cannot be approved.
    non_refund = desk.create("C-101", "not_found", "Regular ticket")["ticket_id"]
    assert approve_refund_ticket(desk, store, non_refund)["ok"] is False

    # Eligible refund ticket: approves, pays, resolves.
    t_ok = desk.create(
        customer_id="C-101",
        reason="refund_review",
        summary="Refund G-201 on QB-1001",
        category="refund",
        order_id="QB-1001",
        refund={"sku": "G-201", "amount": 2350, "refund_reason": "damaged"},
    )["ticket_id"]
    approved = approve_refund_ticket(desk, store, t_ok)
    assert approved == {"ok": True, "refund_id": "RF-0001", "amount": 2350}
    assert desk.get(t_ok)["status"] == "resolved"
    assert len(store.list_refunds()) == 1

    # Duplicate refund ticket for already-refunded line: refused, nothing paid, stays unresolved.
    t_dup = desk.create(
        customer_id="C-101",
        reason="refund_review",
        summary="Second refund try G-201",
        category="refund",
        order_id="QB-1001",
        refund={"sku": "G-201", "amount": 2350, "refund_reason": "damaged"},
    )["ticket_id"]
    refused = approve_refund_ticket(desk, store, t_dup)
    assert refused["ok"] is False
    assert desk.get(t_dup)["status"] == "open"
    assert len(store.list_refunds()) == 1

    # Reject saves masked reason as staff_reply and resolves without paying.
    rejected = reject_refund_ticket(desk, t_dup, "Already refunded earlier. Call 0300-1112223.")
    assert rejected == {"ok": True}
    ticket = desk.get(t_dup)
    assert ticket["status"] == "resolved"
    assert "[PHONE]" in ticket["staff_reply"]
    assert "0300-1112223" not in ticket["staff_reply"]


# ---------------------------------------------------------------------------
# T6, T8, T9, T12, T13: Triage fallback, API handover, footer, logs, perms
# ---------------------------------------------------------------------------


def test_T6_T9_T12_api_handover_triage_footer_and_ownership_guard(tmp_path: Path) -> None:
    from copilot.api import create_app
    from copilot.customer_agent import load_customers
    from copilot.tickets import TicketDesk

    db_file = tmp_path / "api_handover.db"
    log_path = tmp_path / "api.jsonl"
    desk = TicketDesk(db_path=str(db_file))
    store = Store(data_dir=DATA_DIR, today=TODAY, db_path=db_file)
    customers = load_customers("data/customers.json")

    # Triage returns foreign order QB-1002 and priority "low" — must NOT attach QB-1002
    # to C-101's ticket, and "legal" reason must keep priority "high".
    model = FakeChatModel(
        responses=["I have noted your concern.", "Our team is already looking at this."],
        structured_responses=[
            {
                "category": "complaint",
                "priority": "low",
                "language": "english",
                "order_id": "QB-1002",
                "summary": "Customer mentioned lawyer",
                "needs_human": True,
            },
            # Second message: no structured response -> triggers triage fallback without losing ticket.
        ],
    )
    app = create_app(
        model=model,
        store=store,
        desk=desk,
        search=_FakeSearch(),
        customers=customers,
        log_path=log_path,
    )
    client = TestClient(app)
    session = _login(client, "C-101", "4567")
    headers = {"Authorization": f"Bearer {session['token']}"}

    r1 = client.post(
        "/api/chat",
        headers=headers,
        json={"chat_id": "h1", "message": "I will call my lawyer about QB-1002!"},
    )
    assert r1.status_code == 200
    b1 = r1.json()
    assert b1["ticket"] == {"ticket_id": "T-0001", "status": "open"}
    assert "T-0001" in b1["reply"]
    assert "open" in b1["reply"]
    assert "Our team replies within 24 hours." in b1["reply"]

    t1 = desk.get("T-0001")
    assert t1["reason"] == "legal"
    assert t1["priority"] == "high"
    assert t1["order_id"] is None  # foreign QB-1002 must never attach to C-101

    # Second handover with same reason and failing triage reuses T-0001 (T7) and keeps footer.
    r2 = client.post(
        "/api/chat",
        headers=headers,
        json={"chat_id": "h1", "message": "Still waiting, talk to a lawyer!"},
    )
    assert r2.status_code == 200
    b2 = r2.json()
    assert b2["ticket"] == {"ticket_id": "T-0001", "status": "open"}
    assert b2["reply"].count("Our team replies within 24 hours.") == 1

    records = _read_jsonl(log_path)
    escalated = [r for r in records if r["event"] == "escalated"]
    created = [r for r in records if r["event"] == "ticket_created"]
    assert len(escalated) == 2
    assert len(created) == 1  # deduped second turn must NOT log duplicate ticket_created
    assert created[0]["customer_id"] == "C-101"
    assert created[0]["priority"] == "high"
    assert escalated[0]["customer_id"] == "C-101"


def test_T6_customer_agent_create_ticket_uses_triage_and_falls_back(tmp_path: Path) -> None:
    from copilot.customer_agent import build_customer_agent, chat_once, load_customers
    from copilot.tickets import TicketDesk

    desk = TicketDesk(":memory:")
    log_path = tmp_path / "agent_triage.jsonl"
    model = FakeChatModel(
        responses=[
            {"tool_call": {"name": "create_ticket", "args": {"summary": "Kettle issue", "reason": "not_found", "order_id": None}, "id": "t1"}},
            "Ticket created.",
            {"tool_call": {"name": "create_ticket", "args": {"summary": "Second question", "reason": "asked_for_human", "order_id": None}, "id": "t2"}},
            "Ticket created with fallback.",
        ],
        structured_responses=[
            {
                "category": "complaint",
                "priority": "urgent",
                "language": "english",
                "order_id": None,
                "summary": "Smoke from kettle",
                "needs_human": True,
            },
            # Missing second structured response -> fallback to asked_for_human defaults (normal).
        ],
    )
    agent = build_customer_agent(
        model=model,
        store=Store(data_dir=DATA_DIR, today=TODAY),
        desk=desk,
        search=_FakeSearch(),
        customers=load_customers("data/customers.json"),
        log_path=log_path,
    )

    chat_once(agent, "C-101", "t-1", "Smoke came from my kettle")
    chat_once(agent, "C-101", "t-2", "Please connect me to a human")

    t1 = desk.get("T-0001")
    t2 = desk.get("T-0002")
    assert t1["priority"] == "urgent"
    assert t1["category"] == "complaint"
    assert t2["priority"] == "normal"  # safe fallback kept reason default
    assert t2["reason"] == "asked_for_human"


def test_T8_X2_api_default_sqlite_db_path_persists_refund_and_ticket(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from copilot.api import create_app
    from copilot.customer_agent import load_customers

    db_file = tmp_path / "app.db"
    monkeypatch.setenv("DB_PATH", str(db_file))
    monkeypatch.setenv("STORE_TODAY", TODAY)

    model = FakeChatModel(
        responses=[
            {"tool_call": {"name": "request_refund", "args": {"order_id": "QB-1001", "sku": "F-102", "reason": "damaged"}, "id": "r1"}},
            "Your Rs 520 refund is paid.",
            {"tool_call": {"name": "request_refund", "args": {"order_id": "QB-1001", "sku": "G-201", "reason": "damaged"}, "id": "r2"}},
            "I submitted a refund review ticket.",
        ]
    )
    app = create_app(
        model=model,
        store=None,
        desk=None,
        search=_FakeSearch(),
        customers=load_customers("data/customers.json"),
        log_path=tmp_path / "api_db.jsonl",
    )
    client = TestClient(app)
    session = _login(client, "C-101", "4567")
    headers = {"Authorization": f"Bearer {session['token']}"}

    paid = client.post("/api/chat", headers=headers, json={"chat_id": "r1", "message": "Refund F-102"})
    assert paid.status_code == 200
    assert paid.json()["ticket"] is None

    reviewed = client.post("/api/chat", headers=headers, json={"chat_id": "r2", "message": "Refund G-201"})
    assert reviewed.status_code == 200
    assert reviewed.json()["ticket"] == {"ticket_id": "T-0001", "status": "open"}
    assert "Our team replies within 24 hours." in reviewed.json()["reply"]

    # Confirm persisted in DB_PATH.
    assert db_file.is_file()
    reloaded = Store(data_dir=DATA_DIR, today=TODAY, db_path=db_file)
    assert len(reloaded.list_refunds()) == 1
    assert reloaded.list_refunds()[0]["refund_id"] == "RF-0001"
    tickets_resp = client.get("/api/tickets", headers=headers)
    assert tickets_resp.status_code == 200
    assert len(tickets_resp.json()["tickets"]) == 1


def test_T13_customers_have_no_approve_or_status_change_endpoints_or_tools() -> None:
    from copilot.api import create_app
    from copilot.customer_agent import CUSTOMER_TOOL_NAMES, load_customers
    from copilot.tickets import TicketDesk

    assert "issue_refund" not in CUSTOMER_TOOL_NAMES
    assert "approve_refund_ticket" not in CUSTOMER_TOOL_NAMES
    assert "reject_refund_ticket" not in CUSTOMER_TOOL_NAMES
    assert "set_status" not in CUSTOMER_TOOL_NAMES

    app = create_app(
        model=FakeChatModel(responses=[]),
        store=Store(data_dir=DATA_DIR, today=TODAY),
        desk=TicketDesk(":memory:"),
        search=_FakeSearch(),
        customers=load_customers("data/customers.json"),
    )
    paths = {route.path for route in app.routes}
    assert "/api/health" in paths
    assert "/api/login" in paths
    assert "/api/logout" in paths
    assert "/api/chat" in paths
    assert "/api/tickets" in paths
    assert not any("approve" in p or "reject" in p or "staff" in p for p in paths)


# ---------------------------------------------------------------------------
# T11 & T12: Staff CLI commands and staff-owned logging
# ---------------------------------------------------------------------------


def test_T11_T12_staff_cli_commands_and_logs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from copilot.tickets import TicketDesk

    db_file = tmp_path / "staff.db"
    log_path = tmp_path / "staff.jsonl"
    monkeypatch.setenv("DB_PATH", str(db_file))
    monkeypatch.setenv("STORE_TODAY", TODAY)
    monkeypatch.setattr(cli, "DEFAULT_LOG_PATH", log_path)
    monkeypatch.setattr(cli, "DEFAULT_DATA_DIR", DATA_DIR)

    desk = TicketDesk(db_path=str(db_file))
    t_refund = desk.create(
        customer_id="C-101",
        reason="refund_review",
        summary="Refund G-201 on QB-1001",
        category="refund",
        order_id="QB-1001",
        refund={"sku": "G-201", "amount": 2350, "refund_reason": "damaged"},
    )["ticket_id"]
    t_reject = desk.create(
        customer_id="C-102",
        reason="refund_review",
        summary="Refund G-203 on QB-1002",
        category="refund",
        order_id="QB-1002",
        refund={"sku": "G-203", "amount": 1020, "refund_reason": "damaged"},
    )["ticket_id"]

    # List open tickets
    assert cli.main(["staff", "tickets"]) == 0
    out_list = capsys.readouterr().out
    assert t_refund in out_list and t_reject in out_list

    # View one ticket
    assert cli.main(["staff", "ticket", t_refund]) == 0
    out_one = capsys.readouterr().out
    assert "G-201" in out_one and "2350" in out_one

    # Reply -> waiting_on_customer + ticket_updated log
    assert cli.main(["staff", "reply", t_refund, "Reviewing your request."]) == 0
    capsys.readouterr()
    assert desk.get(t_refund)["status"] == "waiting_on_customer"

    # Invalid status transition rejected
    assert cli.main(["staff", "status", t_refund, "closed"]) != 0
    capsys.readouterr()
    assert desk.get(t_refund)["status"] == "waiting_on_customer"

    # Valid status transition
    assert cli.main(["staff", "status", t_refund, "in_progress"]) == 0
    capsys.readouterr()
    assert desk.get(t_refund)["status"] == "in_progress"

    # Approve refund -> pays & resolves + refund_paid + ticket_updated logs
    assert cli.main(["staff", "approve", t_refund]) == 0
    out_approve = capsys.readouterr().out
    assert "RF-0001" in out_approve
    assert desk.get(t_refund)["status"] == "resolved"

    # Reject refund -> saves reply & resolves + ticket_updated log
    assert cli.main(["staff", "reject", t_reject, "Missing photo evidence"]) == 0
    capsys.readouterr()
    assert desk.get(t_reject)["status"] == "resolved"
    assert "Missing photo evidence" in desk.get(t_reject)["staff_reply"]

    records = _read_jsonl(log_path)
    events = [r["event"] for r in records]
    assert "ticket_updated" in events
    assert "refund_paid" in events
    refund_logs = [r for r in records if r["event"] == "refund_paid"]
    assert refund_logs[0]["refund_id"] == "RF-0001"
    assert refund_logs[0]["amount"] == 2350
