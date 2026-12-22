"""Fake chat model and test helpers for tests.

This module never uses the network and provides deterministic helpers used by
Phase 1 and Phase 2 setup tests.
"""

from __future__ import annotations

from typing import Any, Iterator, Sequence

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.embeddings import DeterministicFakeEmbedding
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import BaseModel, ConfigDict, Field
from qdrant_client import QdrantClient


class FakeChatModel(BaseChatModel):
    """A small scripted chat model for deterministic tests."""

    responses: list[Any] = Field(default_factory=list)
    received_messages: list[list[BaseMessage]] = Field(default_factory=list)
    structured_responses: list[Any] = Field(default_factory=list)
    bound_tools: list[Any] = Field(default_factory=list)

    model_config = ConfigDict(arbitrary_types_allowed=True)

    @property
    def _llm_type(self) -> str:
        return "fake-chat-model"

    @property
    def _identifying_params(self) -> dict[str, Any]:
        return {"responses": len(self.responses), "structured": len(self.structured_responses)}

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> "FakeChatModel":
        """Return a copy that records bound tools."""
        bound = list(self.bound_tools)
        bound.extend(list(tools))
        return self.model_copy(update={"bound_tools": bound})

    def with_structured_output(self, schema: Any, **kwargs: Any) -> Any:
        """Return a runnable-like object that yields scripted structured outputs."""

        parent = self

        class _StructuredFake:
            def invoke(self, input: Any, config: Any = None, **_: Any) -> Any:
                if isinstance(input, list):
                    parent.received_messages.append(list(input))
                if not parent.structured_responses:
                    raise AssertionError("FakeChatModel has no scripted structured response.")
                response = parent.structured_responses.pop(0)
                if isinstance(response, dict) and isinstance(schema, type) and issubclass(schema, BaseModel):
                    return schema(**response)
                if isinstance(response, BaseModel):
                    return response
                return response

            def batch(self, inputs: list[Any], config: Any = None, **_: Any) -> list[Any]:
                return [self.invoke(item, config=config) for item in inputs]

            def stream(self, input: Any, config: Any = None, **_: Any) -> Iterator[Any]:
                yield self.invoke(input, config=config)

        return _StructuredFake()

    def _next_response(self) -> Any:
        if not self.responses:
            raise AssertionError("FakeChatModel has no scripted response.")
        return self.responses.pop(0)

    def _normalize_response(self, response: Any) -> AIMessage:
        if isinstance(response, AIMessage):
            return response
        if isinstance(response, str):
            return AIMessage(content=response)
        if isinstance(response, dict):
            if "tool_calls" in response:
                tool_calls = response["tool_calls"]
                content = response.get("content", "")
                return AIMessage(content=content, tool_calls=tool_calls)
            if "tool_call" in response:
                tool_call = dict(response["tool_call"])
                name = tool_call.get("name")
                args = tool_call.get("args", {})
                tool_call_id = tool_call.get("id", f"call_{len(self.received_messages)}")
                if not name:
                    raise ValueError("Fake tool_call response requires a 'name'.")
                return AIMessage(
                    content=response.get("content", ""),
                    tool_calls=[{"name": name, "args": args, "id": tool_call_id}],
                )
            if "content" in response:
                return AIMessage(content=response["content"])
        raise TypeError(f"Unsupported fake response type: {type(response)!r}")

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        self.received_messages.append(list(messages))
        response = self._next_response()
        message = self._normalize_response(response)
        return ChatResult(generations=[ChatGeneration(message=message)])

def fake_embeddings() -> DeterministicFakeEmbedding:
    """Return deterministic fake embeddings for offline tests."""
    return DeterministicFakeEmbedding(size=64)


def memory_qdrant() -> QdrantClient:
    """Return an in-memory Qdrant client for offline tests."""
    return QdrantClient(":memory:")
