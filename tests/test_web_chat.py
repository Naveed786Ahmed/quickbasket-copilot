"""Offline automated tests for Feature 7: Customer Web Chat (W1-W8)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import copilot.cli as cli
from copilot.api import create_app
from copilot.customer_agent import load_customers
from copilot.store import Store
from copilot.tickets import TicketDesk
from tests.fakes import FakeChatModel

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
WEB_DIR = Path(__file__).resolve().parents[1] / "web"
TODAY = "2026-12-21"


class _FakeSearch:
    """Minimal HelpSearch double returning one policy source."""

    def search(self, query: str) -> dict[str, Any]:
        return {
            "found": True,
            "results": [
                {
                    "text": "Fresh items can be refunded within 1 day of delivery.",
                    "source": "Refund time limits › Fresh items",
                    "file": "08-refund-time-limits.md",
                    "score": 0.92,
                }
            ],
            "error": None,
        }


def _make_client(
    tmp_path: Path,
    model: FakeChatModel | None = None,
    desk: TicketDesk | None = None,
) -> TestClient:
    db_file = tmp_path / "web_chat.db"
    app = create_app(
        model=model or FakeChatModel(responses=[]),
        store=Store(data_dir=DATA_DIR, today=TODAY, db_path=db_file),
        desk=desk or TicketDesk(db_path=str(db_file)),
        search=_FakeSearch(),
        customers=load_customers(DATA_DIR / "customers.json"),
        log_path=tmp_path / "copilot.jsonl",
    )
    return TestClient(app)


def _login(client: TestClient, customer_id: str = "C-101", last4: str = "4567") -> dict[str, Any]:
    response = client.post("/api/login", json={"customer_id": customer_id, "last4": last4})
    assert response.status_code == 200
    return response.json()


def test_W1_W2_root_serves_customer_web_interface_and_required_elements(tmp_path: Path) -> None:
    client = _make_client(tmp_path)

    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers.get("content-type", "")

    html = response.text
    for marker in (
        'id="login-view"',
        'id="login-form"',
        'id="customer-id-input"',
        'id="last4-input"',
        'id="app-shell"',
        'id="chat-view"',
        'id="typing-indicator"',
        'id="chat-input"',
        'id="send-btn"',
        'id="handover-btn"',
        'id="new-chat-btn"',
        'id="logout-btn"',
        'id="tickets-view"',
        'href="/styles.css"',
        'src="/app.js"',
    ):
        assert marker in html


def test_W8_static_assets_load_and_api_routes_not_shadowed(tmp_path: Path) -> None:
    client = _make_client(tmp_path)

    css = client.get("/styles.css")
    assert css.status_code == 200
    assert "text/css" in css.headers.get("content-type", "")
    assert "--brand" in css.text
    assert "@media (max-width: 768px)" in css.text

    js = client.get("/app.js")
    assert js.status_code == 200
    assert "javascript" in js.headers.get("content-type", "")
    assert "/api/login" in js.text
    assert "/api/chat" in js.text
    assert "/api/tickets" in js.text
    assert "/api/logout" in js.text

    # Existing API routes still work and unknown /api/* returns JSON 404 (not index.html).
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok"}

    missing_api = client.get("/api/nonexistent-endpoint")
    assert missing_api.status_code == 404
    assert "application/json" in missing_api.headers.get("content-type", "")


def test_W1_W7_auth_required_and_logout_invalidates_session(tmp_path: Path) -> None:
    client = _make_client(tmp_path)

    assert client.post("/api/chat", json={"chat_id": "c1", "message": "Hello"}).status_code == 401
    assert client.get("/api/tickets").status_code == 401
    assert client.post("/api/logout").status_code == 401

    bad_login = client.post("/api/login", json={"customer_id": "C-101", "last4": "0000"})
    assert bad_login.status_code == 401
    assert bad_login.json() == {"detail": "Wrong customer ID or digits."}

    session = _login(client, "C-101", "4567")
    headers = {"Authorization": f"Bearer {session['token']}"}

    logout = client.post("/api/logout", headers=headers)
    assert logout.status_code == 200
    assert logout.json() == {"ok": True}

    assert client.get("/api/tickets", headers=headers).status_code == 401
    assert client.post("/api/chat", headers=headers, json={"chat_id": "c1", "message": "Hi"}).status_code == 401


def test_W3_W7_chat_returns_sources_and_isolates_new_chat_threads(tmp_path: Path) -> None:
    model = FakeChatModel(
        responses=[
            {"tool_call": {"name": "search_help", "args": {"query": "fresh refund limit"}, "id": "s1"}},
            "From: Refund time limits › Fresh items. Within 1 day of delivery.",
            "You mentioned secret code BLUE-42.",
            "Starting fresh — how can I help?",
        ]
    )
    client = _make_client(tmp_path, model=model)
    session = _login(client, "C-101", "4567")
    headers = {"Authorization": f"Bearer {session['token']}"}

    first = client.post(
        "/api/chat",
        headers=headers,
        json={"chat_id": "chat-alpha", "message": "Fresh refund time? Remember BLUE-42."},
    )
    assert first.status_code == 200
    body1 = first.json()
    assert body1["chat_id"] == "chat-alpha"
    assert body1["sources"] == ["Refund time limits › Fresh items"]
    assert body1["ticket"] is None

    same_thread = client.post(
        "/api/chat",
        headers=headers,
        json={"chat_id": "chat-alpha", "message": "What code did I share?"},
    )
    assert same_thread.status_code == 200
    assert "BLUE-42" in " ".join(str(m.content) for m in model.received_messages[2])

    new_thread = client.post(
        "/api/chat",
        headers=headers,
        json={"chat_id": "chat-beta", "message": "New conversation"},
    )
    assert new_thread.status_code == 200
    assert "BLUE-42" not in " ".join(str(m.content) for m in model.received_messages[3])


def test_W4_W5_W6_handover_reuse_staff_reply_and_customer_isolation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "web_chat.db"
    log_path = tmp_path / "copilot.jsonl"
    monkeypatch.setenv("DB_PATH", str(db_file))
    monkeypatch.setenv("STORE_TODAY", TODAY)
    monkeypatch.setattr(cli, "DEFAULT_LOG_PATH", log_path)
    monkeypatch.setattr(cli, "DEFAULT_DATA_DIR", DATA_DIR)

    desk = TicketDesk(db_path=str(db_file))
    model = FakeChatModel(
        responses=[
            "I have notified our support team.",
            "Our team already has your open ticket.",
        ]
    )
    client = _make_client(tmp_path, model=model, desk=desk)

    s101 = _login(client, "C-101", "4567")
    h101 = {"Authorization": f"Bearer {s101['token']}"}
    s102 = _login(client, "C-102", "5678")
    h102 = {"Authorization": f"Bearer {s102['token']}"}

    # Customer clicks "Talk to a person" twice -> same ticket reused.
    handover1 = client.post(
        "/api/chat",
        headers=h101,
        json={"chat_id": "chat-1", "message": "I want to talk to a real person"},
    )
    handover2 = client.post(
        "/api/chat",
        headers=h101,
        json={"chat_id": "chat-1", "message": "I want to talk to a real person"},
    )
    assert handover1.status_code == 200
    assert handover2.status_code == 200
    t1 = handover1.json()["ticket"]
    t2 = handover2.json()["ticket"]
    assert t1 == {"ticket_id": "T-0001", "status": "open"}
    assert t2 == {"ticket_id": "T-0001", "status": "open"}
    assert "T-0001" in handover1.json()["reply"]
    assert "Our team replies within 24 hours." in handover1.json()["reply"]

    # Staff replies via existing CLI staff desk.
    assert cli.main(["staff", "reply", "T-0001", "Ayesha, our rider will arrive within 30 minutes."]) == 0

    # C-101 sees updated status and staff reply (and ONLY the 5 safe fields).
    my_tickets = client.get("/api/tickets", headers=h101)
    assert my_tickets.status_code == 200
    rows = my_tickets.json()["tickets"]
    assert len(rows) == 1
    assert set(rows[0].keys()) == {"ticket_id", "status", "summary", "order_id", "staff_reply"}
    assert rows[0]["ticket_id"] == "T-0001"
    assert rows[0]["status"] == "waiting_on_customer"
    assert rows[0]["staff_reply"] == "Ayesha, our rider will arrive within 30 minutes."

    # C-102 cannot see C-101's ticket.
    other_tickets = client.get("/api/tickets", headers=h102)
    assert other_tickets.status_code == 200
    assert other_tickets.json() == {"tickets": []}


def test_W8_backend_error_returns_friendly_apology_not_traceback(tmp_path: Path) -> None:
    # Empty scripted responses triggers an internal exception; API must return clean apology.
    client = _make_client(tmp_path, model=FakeChatModel(responses=[]))
    session = _login(client, "C-101", "4567")
    headers = {"Authorization": f"Bearer {session['token']}"}

    response = client.post("/api/chat", headers=headers, json={"chat_id": "err-1", "message": "Hello"})
    assert response.status_code == 200
    reply = response.json()["reply"]
    assert "sorry" in reply.lower()
    assert "traceback" not in reply.lower()
    assert "assertionerror" not in reply.lower()


def test_W8_frontend_files_contain_no_secrets_or_external_ai_calls() -> None:
    files = [WEB_DIR / "index.html", WEB_DIR / "styles.css", WEB_DIR / "app.js"]
    assert all(path.is_file() for path in files)

    forbidden_patterns = [
        r"OPENAI_API_KEY",
        r"PINECONE_API_KEY",
        r"GOOGLE_API_KEY",
        r"QDRANT_API_KEY",
        r"QB-SECRET-7731",
        r"\bsk-[A-Za-z0-9]{12,}",
        r"\bpcsk_[A-Za-z0-9]{12,}",
        r"api\.openai\.com",
        r"pinecone\.io",
        r"qdrant\.io",
        r"localStorage",
        r"https?://",
    ]
    for path in files:
        content = path.read_text(encoding="utf-8")
        for pattern in forbidden_patterns:
            assert re.search(pattern, content) is None, f"Forbidden pattern {pattern!r} found in {path.name}"

    app_js = (WEB_DIR / "app.js").read_text(encoding="utf-8")
    assert "sessionStorage" in app_js
    assert "escapeHtml" in app_js
    assert "textContent" in app_js


def test_min_score_defaults_to_045_and_respects_env_override(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import copilot.api as api_mod

    recorded_min_scores: list[float] = []

    class _SpyHelpSearch:
        def __init__(self, client: Any, embeddings: Any, collection: str, min_score: float) -> None:
            recorded_min_scores.append(min_score)

        def search(self, query: str) -> dict[str, Any]:
            return {"found": False, "results": [], "error": None}

    monkeypatch.setattr(api_mod, "load_dotenv", lambda: None)
    monkeypatch.setattr(api_mod, "HelpSearch", _SpyHelpSearch)
    monkeypatch.setattr(api_mod, "get_vector_client", lambda: object())
    monkeypatch.setattr(api_mod, "get_embeddings", lambda: object())

    db_file = tmp_path / "min_score.db"
    customers = load_customers(DATA_DIR / "customers.json")

    monkeypatch.delenv("MIN_SCORE", raising=False)
    create_app(
        model=FakeChatModel(responses=[]),
        store=Store(data_dir=DATA_DIR, today=TODAY, db_path=db_file),
        desk=TicketDesk(db_path=str(db_file)),
        search=None,
        customers=customers,
        log_path=tmp_path / "a.jsonl",
    )

    monkeypatch.setenv("MIN_SCORE", "0.52")
    create_app(
        model=FakeChatModel(responses=[]),
        store=Store(data_dir=DATA_DIR, today=TODAY, db_path=db_file),
        desk=TicketDesk(db_path=str(db_file)),
        search=None,
        customers=customers,
        log_path=tmp_path / "b.jsonl",
    )

    assert recorded_min_scores == [0.45, 0.52]
