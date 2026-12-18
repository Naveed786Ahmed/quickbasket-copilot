"""LangChain support agent with Feature 2 tools, logging and error handling."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Awaitable, Callable

from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware, ToolCallRequest, ToolErrorMiddleware
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import ToolMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver

from copilot.logs import log_event
from copilot.safety import mask_pii
from copilot.store import Store

TOOL_NAMES = [
    "get_order",
    "find_products",
    "check_refund",
    "issue_refund",
    "create_ticket",
]
_POLICIES_PATH = Path(__file__).resolve().parents[1] / "data" / "policies.md"
_TOOL_ERROR_MESSAGE = "Sorry, that tool did not work. I can create a support ticket for you."


def _to_text(result: object) -> str:
    """Return a masked text result suitable for the model."""
    if isinstance(result, str):
        return mask_pii(result)
    return mask_pii(json.dumps(result, ensure_ascii=False, sort_keys=True))


def build_system_prompt() -> str:
    """Build the Feature 2 instructions from the supplied store policies."""
    policies = _POLICIES_PATH.read_text(encoding="utf-8")
    behavior = "\n".join(
        [
            "You are the QuickBasket support copilot for staff.",
            "Use tools for every order fact and never invent an order fact.",
            "Check a refund before promising it with check_refund.",
            "Reply in the customer's language: English, Urdu or Roman Urdu.",
            "Talk only about QuickBasket.",
            "Create a ticket when the problem cannot be solved.",
        ]
    )
    return f"{policies}\n\n{behavior}"


def _tool_name(request: ToolCallRequest) -> str:
    """Return the name of the tool call being handled."""
    if request.tool is not None:
        return str(request.tool.name)
    return str(request.tool_call.get("name", "unknown_tool"))


def _thread_id(request: ToolCallRequest) -> str | None:
    """Return the chat thread ID from the run configuration when present."""
    runtime = request.runtime
    config = getattr(runtime, "config", None)
    if not isinstance(config, dict):
        return None
    configurable = config.get("configurable")
    if not isinstance(configurable, dict):
        return None
    value = configurable.get("thread_id")
    return str(value) if value is not None else None


def _result_is_ok(result: Any) -> bool:
    """Return whether a tool result is a successful ToolMessage."""
    if not isinstance(result, ToolMessage):
        return True
    if result.status == "error":
        return False
    content = result.content
    if not isinstance(content, str):
        return True
    try:
        payload = json.loads(content)
    except (json.JSONDecodeError, TypeError):
        return True
    if isinstance(payload, dict) and (payload.get("ok") is False or "error" in payload):
        return False
    return True


class ToolCallLoggingMiddleware(AgentMiddleware):
    """Log every tool call outside tool-error handling."""

    def __init__(self, log_path: Path) -> None:
        super().__init__()
        self.log_path = log_path

    def _write(
        self,
        request: ToolCallRequest,
        name: str,
        ok: bool,
        started_at: float,
    ) -> None:
        milliseconds = max(0, int((time.perf_counter() - started_at) * 1000))
        log_event(
            self.log_path,
            "tool_call",
            thread_id=_thread_id(request),
            tool=name,
            args=request.tool_call.get("args", {}),
            ok=ok,
            ms=milliseconds,
        )

    def wrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Any],
    ) -> Any:
        """Log the tool call after the inner handler returns or raises."""
        started_at = time.perf_counter()
        name = _tool_name(request)
        try:
            result = handler(request)
        except Exception:
            self._write(request, name, False, started_at)
            raise
        self._write(request, name, _result_is_ok(result), started_at)
        return result

    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[Any]],
    ) -> Any:
        """Async version of wrap_tool_call."""
        started_at = time.perf_counter()
        name = _tool_name(request)
        try:
            result = await handler(request)
        except Exception:
            self._write(request, name, False, started_at)
            raise
        self._write(request, name, _result_is_ok(result), started_at)
        return result


def _build_on_error(log_path: Path) -> Callable[[Exception, ToolCallRequest], str]:
    """Build the inner tool-error handler that logs safely and returns a reply."""

    def on_error(exc: Exception, request: ToolCallRequest) -> str:
        name = _tool_name(request)
        log_event(
            log_path,
            "error",
            level="ERROR",
            thread_id=_thread_id(request),
            where=f"tool:{name}",
            error=exc.__class__.__name__,
        )
        return _TOOL_ERROR_MESSAGE

    return on_error


def _build_tools(store: Store) -> list[Any]:
    """Create the five Feature 2 tools bound to one store instance."""

    @tool
    def get_order(order_id: str) -> str:
        """Look up a QuickBasket order.

        Use this whenever the customer asks about an order, its status, items
        or total. Args: order_id is the customer's order ID in any form, such
        as qb1001 or QB-1001.
        """
        result = store.get_order(order_id)
        return "not found" if result is None else _to_text(result)

    @tool
    def find_products(query: str) -> str:
        """Search the QuickBasket product catalogue.

        Use this when the customer asks whether a product is available. Args:
        query is the product name or SKU fragment to search for.
        """
        return _to_text(store.find_products(query))

    @tool
    def check_refund(order_id: str, sku: str, reason: str) -> str:
        """Check refund eligibility and amount for one item line.

        Use this before promising any refund. Args: order_id is the order ID,
        sku is the item line to refund, and reason is the customer's refund
        reason.
        """
        return _to_text(store.check_refund(order_id, sku, reason))

    @tool
    def issue_refund(order_id: str, sku: str, reason: str) -> str:
        """Issue a refund for one item line after staff approval.

        Use this only after check_refund says the line is eligible and staff
        approval has been given. Staff approval is required before money
        moves, and this tool is limited to two calls per chat. Args: order_id
        is the order ID, sku is the item line, and reason is the refund reason.
        """
        return _to_text(store.issue_refund(order_id, sku, reason))

    @tool
    def create_ticket(
        summary: str,
        category: str,
        priority: str,
        order_id: str | None = None,
    ) -> str:
        """Create a QuickBasket support ticket.

        Use this when the problem cannot be solved in chat. Args: summary is a
        short description. Valid categories are order_status, refund,
        delivery_problem, product_question, complaint and other. Valid
        priorities are low, normal, high and urgent. For a rude rider complaint,
        use category complaint and priority normal or high. order_id is an
        optional related order ID.
        """
        return _to_text(store.create_ticket(summary, category, priority, order_id))

    return [get_order, find_products, check_refund, issue_refund, create_ticket]


def build_agent(
    model: BaseChatModel,
    store: Store,
    checkpointer: Any | None = None,
    log_path: str | Path = "logs/copilot.jsonl",
) -> Any:
    """Build the Feature 2 agent using the injected model and store."""
    path = Path(log_path)
    return create_agent(
        model=model,
        tools=_build_tools(store),
        system_prompt=build_system_prompt(),
        middleware=[
            ToolCallLoggingMiddleware(path),
            ToolErrorMiddleware(on_error=_build_on_error(path)),
        ],
        checkpointer=checkpointer if checkpointer is not None else InMemorySaver(),
    )
