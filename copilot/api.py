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
from pydantic import BaseModel

from copilot.config import get_embeddings, get_model, get_vector_client
from copilot.customer_agent import build_customer_agent, chat_once, check_login, load_customers
from copilot.knowledge import HelpSearch
from copilot.logs import log_event
from copilot.store import Store

DEFAULT_MAX_MESSAGES_PER_10_MIN = 20
DEFAULT_FRONTEND_ORIGIN = "http://localhost:3000"
RATE_WINDOW_SECONDS = 600.0
LOGIN_MAX_FAILURES = 5
LOGIN_LOCK_SECONDS = 600.0
MAX_CUSTOMER_ID_LENGTH = 64
MAX_TRACKED_LOGIN_IDS = 1000
_WRONG_LOGIN_DETAIL = "Wrong customer ID or digits."
_CHAT_APOLOGY_REPLY = (
    "Sorry, something went wrong on our side. I can help you create a support ticket with our team."
)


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
    resolved_model = model if model is not None else get_model()
    resolved_store = store if store is not None else Store()
    resolved_customers = customers if customers is not None else load_customers()
    resolved_search = search
    if resolved_search is None:
        min_score_raw = os.getenv("MIN_SCORE", "0.6").strip() or "0.6"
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
        desk=desk,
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

        log_event(
            resolved_log_path,
            "message_out",
            level="INFO",
            customer_id=customer_id,
            thread_id=thread_id,
            text=str(turn.get("reply", "")),
        )
        return {
            "chat_id": payload.chat_id,
            "reply": turn["reply"],
            "sources": turn["sources"],
            "ticket": turn["ticket"],
        }

    @app.get("/api/tickets")
    def my_tickets(auth: tuple[str, str] = Depends(_require_customer)) -> dict[str, list[dict[str, Any]]]:
        _, customer_id = auth
        if desk is None:
            return {"tickets": []}
        try:
            tickets = desk.for_customer(customer_id)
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

    return app
