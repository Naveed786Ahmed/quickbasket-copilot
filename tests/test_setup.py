from __future__ import annotations

import json
from pathlib import Path

from langchain.agents import create_agent
from langchain_core.tools import tool

from copilot.config import get_model, store_today
from tests.fakes import FakeChatModel


def test_data_files_load() -> None:
    root = Path(__file__).resolve().parents[1]
    orders = json.loads((root / "data" / "orders.json").read_text(encoding="utf-8"))
    products = json.loads((root / "data" / "products.json").read_text(encoding="utf-8"))

    assert isinstance(orders, list)
    assert isinstance(products, list)
    assert len(orders) == 25
    assert len(products) == 20


def test_fake_model_works_inside_agent_that_calls_one_tool() -> None:
    @tool
    def ping(value: str) -> str:
        """Return a pong response for a value."""
        return f"pong:{value}"

    fake = FakeChatModel(
        responses=[
            {
                "tool_calls": [
                    {
                        "name": "ping",
                        "args": {"value": "hello"},
                        "id": "call_1",
                    }
                ]
            },
            "done",
        ]
    )

    agent = create_agent(fake, [ping])
    result = agent.invoke({"messages": [{"role": "user", "content": "Say hello"}]})

    messages = result["messages"]
    tool_messages = [m for m in messages if getattr(m, "type", None) == "tool"]
    assert tool_messages
    assert any("pong:hello" in str(m.content) for m in tool_messages)
    assert messages[-1].content == "done"
    assert len(fake.received_messages) >= 2


def test_settings_are_read_from_environment(monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("MODEL", "gpt-4o-mini")
    monkeypatch.setenv("STORE_TODAY", "2026-12-21")
    monkeypatch.setenv("REQUESTS_PER_MINUTE", "6")

    assert store_today() == "2026-12-21"

    model = get_model()
    assert model is not None
    # Avoid real network calls: only verify construction/config wiring.
    assert getattr(model, "model_name", None) in {"gpt-4o-mini", None} or "gpt-4o-mini" in str(model)
