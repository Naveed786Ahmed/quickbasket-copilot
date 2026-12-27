"""FastAPI backend for the Phase 2 QuickBasket Customer Assistant (A1-A3, A8-A12, G15, G16)."""

from __future__ import annotations

import os
import secrets
import time
from collections import deque
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

from copilot.config import get_embeddings, get_model, get_vector_client
from copilot.customer_agent import (
    _owned_order_ids,
    build_customer_agent,
    chat_once,
    check_login,
    load_customers,
    safe_triage,
)
from copilot.knowledge import HelpSearch
from copilot.logs import log_event
from copilot.store import Store, normalize_order_id
from copilot.tickets import REASONS, TicketDesk, detect_handover
from copilot.triage import PRIORITY_RANK

DEFAULT_MAX_MESSAGES_PER_10_MIN = 20
DEFAULT_FRONTEND_ORIGIN = "http://localhost:3000"
DEFAULT_DB_PATH = "db/quickbasket.db"
DEFAULT_MIN_SCORE = 0.45
WEB_DIR = Path(__file__).resolve().parents[1] / "web"
RATE_WINDOW_SECONDS = 600.0
LOGIN_MAX_FAILURES = 5
LOGIN_LOCK_SECONDS = 600.0
MAX_CUSTOMER_ID_LENGTH = 64
MAX_TRACKED_LOGIN_IDS = 1000
_WRONG_LOGIN_DETAIL = "Wrong customer ID or digits."
_CHAT_APOLOGY_REPLY = (
    "Sorry, something went wrong on our side. I can help you create a support ticket with our team."
)
_T9_FOOTER_TEXT = "Our team replies within 24 hours."


def _resolve_db_path() -> str:
    """Resolve DB_PATH after load_dotenv() with default db/quickbasket.db."""
    return os.getenv("DB_PATH", DEFAULT_DB_PATH).strip() or DEFAULT_DB_PATH


def _append_ticket_footer(reply: str, ticket: dict[str, Any] | None) -> str:
    """Ensure replies with a created/reused ticket end with T9 confirmation text."""
    if not isinstance(ticket, dict):
        return reply
    ticket_id = str(ticket.get("ticket_id", "")).strip()
    status = str(ticket.get("status", "open")).strip()
    if not ticket_id:
        return reply
    if _T9_FOOTER_TEXT in reply and ticket_id in reply:
        return reply
    footer = f"Ticket {ticket_id} ({status}). {_T9_FOOTER_TEXT}"
    base = reply.rstrip()
    return f"{base}\n\n{footer}" if base else footer


class LoginRequest(BaseModel):
    """Payload for POST /api/login."""

    customer_id: str
    last4: str


class ChatRequest(BaseModel):
    """Payload for POST /api/chat."""

    chat_id: str
    message: str


def _resolve_max_messages(max_messages: int | None) -> int:
    """Return the G15 limit per 10 minutes; never silently disabled."""
    if max_messages is not None:
        if max_messages <= 0:
            raise ValueError("max_messages must be greater than 0.")
        return max_messages
    raw = os.getenv("MAX_MESSAGES_PER_10_MIN", str(DEFAULT_MAX_MESSAGES_PER_10_MIN)).strip()
    if not raw:
        return DEFAULT_MAX_MESSAGES_PER_10_MIN
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"MAX_MESSAGES_PER_10_MIN must be an integer, got {raw!r}.") from exc
    if value <= 0:
        raise ValueError("MAX_MESSAGES_PER_10_MIN must be greater than 0.")
    return value


def _extract_bearer_token(authorization: str | None) -> str | None:
    """Extract the Bearer token string from an Authorization header."""
    if not isinstance(authorization, str):
        return None
    parts = authorization.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    token = parts[1].strip()
    return token or None


def create_app(
    model: Any | None = None,
    store: Store | None = None,
    desk: Any | None = None,
    search: Any | None = None,
    customers: dict[str, dict[str, Any]] | None = None,
    log_path: str | Path = "logs/copilot.jsonl",
    frontend_origin: str | None = None,
    max_messages: int | None = None,
) -> FastAPI:
    """Create and return the FastAPI app for the Phase 2 customer assistant.

    Dependencies left as None are created from project settings so tests can
    inject fakes cleanly without network calls.
    """
    load_dotenv()
    resolved_db_path = _resolve_db_path()
    resolved_model = model if model is not None else get_model()
    resolved_store = store if store is not None else Store(db_path=resolved_db_path)
    resolved_desk = desk if desk is not None else TicketDesk(db_path=resolved_db_path)
    resolved_customers = customers if customers is not None else load_customers()
    resolved_search = search
    if resolved_search is None:
        min_score_raw = os.getenv("MIN_SCORE", str(DEFAULT_MIN_SCORE)).strip() or str(DEFAULT_MIN_SCORE)
        resolved_search = HelpSearch(
            get_vector_client(),
            get_embeddings(),
            collection=os.getenv("QDRANT_COLLECTION", "quickbasket_help").strip() or "quickbasket_help",
            min_score=float(min_score_raw),
        )

    resolved_log_path = Path(log_path)
    resolved_origin = (
        frontend_origin
        if frontend_origin is not None
        else os.getenv("FRONTEND_ORIGIN", DEFAULT_FRONTEND_ORIGIN).strip()
    )
    resolved_max_messages = _resolve_max_messages(max_messages)

    agent = build_customer_agent(
        model=resolved_model,
        store=resolved_store,
        desk=resolved_desk,
        search=resolved_search,
        customers=resolved_customers,
        log_path=resolved_log_path,
    )

    # Instance-local mutable state (never module globals).
    sessions: dict[str, str] = {}
    message_times: dict[str, deque[float]] = {}
    failed_logins: dict[str, deque[float]] = {}
    locked_until: dict[str, float] = {}

    app = FastAPI(title="QuickBasket Customer Assistant")
    if resolved_origin:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=[resolved_origin],
            allow_credentials=True,
            allow_methods=["GET", "POST", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type"],
        )

    def _require_customer(authorization: str | None = Header(default=None)) -> tuple[str, str]:
        token = _extract_bearer_token(authorization)
        if token is None or token not in sessions:
            raise HTTPException(status_code=401, detail="Authentication required.")
        return token, sessions[token]

    def _prune_window(timestamps: deque[float], now: float) -> None:
        cutoff = now - RATE_WINDOW_SECONDS
        while timestamps and timestamps[0] <= cutoff:
            timestamps.popleft()

    def _prune_login_trackers(now: float) -> None:
        if len(failed_logins) <= MAX_TRACKED_LOGIN_IDS and len(locked_until) <= MAX_TRACKED_LOGIN_IDS:
            return
        expired_locks = [cid for cid, unlock_at in locked_until.items() if now >= unlock_at]
        for cid in expired_locks:
            del locked_until[cid]
        empty_failures: list[str] = []
        for cid, attempts in failed_logins.items():
            _prune_window(attempts, now)
            if not attempts:
                empty_failures.append(cid)
        for cid in empty_failures:
            del failed_logins[cid]
        while len(failed_logins) > MAX_TRACKED_LOGIN_IDS:
            oldest_key = next(iter(failed_logins))
            del failed_logins[oldest_key]
        while len(locked_until) > MAX_TRACKED_LOGIN_IDS:
            oldest_key = next(iter(locked_until))
            del locked_until[oldest_key]

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/api/login")
    def login(payload: LoginRequest) -> dict[str, str]:
        customer_id = payload.customer_id.strip()
        if len(customer_id) > MAX_CUSTOMER_ID_LENGTH:
            log_event(
                resolved_log_path,
                "login",
                level="WARNING",
                customer_id=customer_id[:MAX_CUSTOMER_ID_LENGTH],
                ok=False,
            )
            raise HTTPException(status_code=401, detail=_WRONG_LOGIN_DETAIL)

        now = time.monotonic()
        _prune_login_trackers(now)

        unlock_at = locked_until.get(customer_id)
        if unlock_at is not None:
            if now < unlock_at:
                log_event(resolved_log_path, "login", level="WARNING", customer_id=customer_id, ok=False)
                raise HTTPException(
                    status_code=429,
                    detail="Too many failed login attempts. Please try again in 10 minutes.",
                )
            del locked_until[customer_id]

        if not check_login(resolved_customers, customer_id, payload.last4):
            attempts = failed_logins.setdefault(customer_id, deque())
            _prune_window(attempts, now)
            attempts.append(now)
            if len(attempts) >= LOGIN_MAX_FAILURES:
                locked_until[customer_id] = now + LOGIN_LOCK_SECONDS
            log_event(resolved_log_path, "login", level="WARNING", customer_id=customer_id, ok=False)
            raise HTTPException(status_code=401, detail=_WRONG_LOGIN_DETAIL)

        failed_logins.pop(customer_id, None)
        locked_until.pop(customer_id, None)

        token = secrets.token_urlsafe(32)
        sessions[token] = customer_id
        customer = resolved_customers[customer_id]
        log_event(resolved_log_path, "login", level="INFO", customer_id=customer_id, ok=True)
        return {
            "token": token,
            "customer_id": customer_id,
            "name": str(customer.get("name", "")),
        }

    @app.post("/api/logout")
    def logout(auth: tuple[str, str] = Depends(_require_customer)) -> dict[str, bool]:
        token, customer_id = auth
        sessions.pop(token, None)
        log_event(resolved_log_path, "logout", level="INFO", customer_id=customer_id)
        return {"ok": True}

    @app.post("/api/chat")
    def chat(
        payload: ChatRequest,
        auth: tuple[str, str] = Depends(_require_customer),
    ) -> dict[str, Any]:
        _, customer_id = auth
        now = time.monotonic()
        history = message_times.setdefault(customer_id, deque())
        _prune_window(history, now)
        if len(history) >= resolved_max_messages:
            log_event(resolved_log_path, "rate_limited", level="WARNING", customer_id=customer_id)
            raise HTTPException(
                status_code=429,
                detail="You have sent too many messages. Please wait a few minutes and try again.",
            )
        history.append(now)

        thread_id = f"{customer_id}:{payload.chat_id}"
        log_event(
            resolved_log_path,
            "message_in",
            level="INFO",
            customer_id=customer_id,
            thread_id=thread_id,
            text=payload.message,
            chars=len(payload.message),
        )

        # Pre-agent handover check (T4, T5, T6, T9, T12).
        handover_ticket: dict[str, str] | None = None
        handover_reason = detect_handover(payload.message)
        if handover_reason is not None and resolved_desk is not None:
            triaged = safe_triage(payload.message, resolved_model)
            category = triaged.category if triaged is not None else "other"
            default_priority = REASONS[handover_reason]
            if triaged is not None and PRIORITY_RANK[triaged.priority] > PRIORITY_RANK[default_priority]:
                priority = triaged.priority
            else:
                priority = default_priority
            summary = (
                triaged.summary.strip()
                if triaged is not None and triaged.summary.strip()
                else payload.message.strip()
            )[:200] or f"Customer escalation: {handover_reason}"

            # Ownership guard: never attach another customer's order ID from triage.
            verified_order_id: str | None = None
            if triaged is not None and triaged.order_id:
                normalized_oid = normalize_order_id(triaged.order_id)
                if normalized_oid is not None and normalized_oid in _owned_order_ids(resolved_customers, customer_id):
                    verified_order_id = normalized_oid

            try:
                created = resolved_desk.create(
                    customer_id=customer_id,
                    reason=handover_reason,
                    summary=summary,
                    category=category,
                    priority=priority,
                    order_id=verified_order_id,
                    chat_summary=payload.message[:500],
                )
            except Exception as exc:
                log_event(
                    resolved_log_path,
                    "error",
                    level="ERROR",
                    customer_id=customer_id,
                    thread_id=thread_id,
                    where="api:handover",
                    error=exc.__class__.__name__,
                )
                created = None

            if isinstance(created, dict) and created.get("ok") is True:
                ticket_id = str(created.get("ticket_id", ""))
                ticket_status = str(created.get("status", "open"))
                handover_ticket = {"ticket_id": ticket_id, "status": ticket_status}
                log_event(
                    resolved_log_path,
                    "escalated",
                    level="INFO",
                    customer_id=customer_id,
                    thread_id=thread_id,
                    reason=handover_reason,
                    ticket_id=ticket_id,
                )
                if created.get("existing") is not True:
                    log_event(
                        resolved_log_path,
                        "ticket_created",
                        level="INFO",
                        customer_id=customer_id,
                        thread_id=thread_id,
                        ticket_id=ticket_id,
                        reason=handover_reason,
                        priority=priority,
                    )

        try:
            turn = chat_once(agent, customer_id, payload.chat_id, payload.message)
        except Exception as exc:
            log_event(
                resolved_log_path,
                "error",
                level="ERROR",
                customer_id=customer_id,
                thread_id=thread_id,
                where="api:chat",
                error=exc.__class__.__name__,
            )
            turn = {"reply": _CHAT_APOLOGY_REPLY, "sources": [], "ticket": None}

        effective_ticket = handover_ticket or turn.get("ticket")
        final_reply = _append_ticket_footer(str(turn.get("reply", "")), effective_ticket)

        log_event(
            resolved_log_path,
            "message_out",
            level="INFO",
            customer_id=customer_id,
            thread_id=thread_id,
            text=final_reply,
        )
        return {
            "chat_id": payload.chat_id,
            "reply": final_reply,
            "sources": turn["sources"],
            "ticket": effective_ticket,
        }

    @app.get("/api/tickets")
    def my_tickets(auth: tuple[str, str] = Depends(_require_customer)) -> dict[str, list[dict[str, Any]]]:
        _, customer_id = auth
        if resolved_desk is None:
            return {"tickets": []}
        try:
            tickets = resolved_desk.for_customer(customer_id)
        except Exception as exc:
            log_event(
                resolved_log_path,
                "error",
                level="ERROR",
                customer_id=customer_id,
                where="api:tickets",
                error=exc.__class__.__name__,
            )
            return {"tickets": []}
        return {"tickets": list(tickets)}

    def _web_file(filename: str, media_type: str) -> FileResponse:
        target = WEB_DIR / filename
        if not target.is_file():
            raise HTTPException(status_code=404, detail="Web asset not found.")
        return FileResponse(
            target,
            media_type=media_type,
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/", include_in_schema=False)
    def web_index() -> FileResponse:
        return _web_file("index.html", "text/html; charset=utf-8")

    @app.get("/styles.css", include_in_schema=False)
    def web_styles() -> FileResponse:
        return _web_file("styles.css", "text/css; charset=utf-8")

    @app.get("/app.js", include_in_schema=False)
    def web_script() -> FileResponse:
        return _web_file("app.js", "application/javascript; charset=utf-8")

    return app
