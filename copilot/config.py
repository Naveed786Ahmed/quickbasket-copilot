"""Configuration for the QuickBasket support copilot.

This module is the only place in copilot/ that creates a chat model.
"""

from __future__ import annotations

import os
import sys
from datetime import date
from typing import Any

from dotenv import load_dotenv
from langchain_core.rate_limiters import InMemoryRateLimiter
from langchain_openai import ChatOpenAI, OpenAIEmbeddings

DEFAULT_REQUESTS_PER_MINUTE = 6
DEFAULT_EMBEDDING_MODEL = "text-embedding-3-small"
DEFAULT_EMBEDDING_DIM = 1536
DEFAULT_PINECONE_INDEX = "quickbasket-help-openai"


def _load_settings() -> None:
    """Load environment variables from a local .env file when present."""
    load_dotenv()


def _required_setting(name: str) -> str:
    """Return a required setting or raise a clear configuration error."""
    value = os.getenv(name, "").strip()
    if not value:
        raise ValueError(
            f"Missing required setting {name}. Set it in your environment or in a local .env file."
        )
    return value


def _requests_per_minute() -> float:
    """Return the configured request limit as requests per minute."""
    raw_value = os.getenv("REQUESTS_PER_MINUTE", str(DEFAULT_REQUESTS_PER_MINUTE)).strip()
    try:
        value = float(raw_value)
    except ValueError as exc:
        raise ValueError(
            f"REQUESTS_PER_MINUTE must be a number, got {raw_value!r}."
        ) from exc
    if value <= 0:
        raise ValueError("REQUESTS_PER_MINUTE must be greater than 0.")
    return value


def _embedding_dim() -> int:
    """Return the configured embedding dimension."""
    raw_value = os.getenv("EMBEDDING_DIM", str(DEFAULT_EMBEDDING_DIM)).strip()
    try:
        value = int(raw_value)
    except ValueError as exc:
        raise ValueError(f"EMBEDDING_DIM must be an integer, got {raw_value!r}.") from exc
    if value <= 0:
        raise ValueError("EMBEDDING_DIM must be greater than 0.")
    return value


def store_today() -> str:
    """Return the store's configured current date as YYYY-MM-DD text."""
    _load_settings()
    raw_value = _required_setting("STORE_TODAY")
    try:
        parsed = date.fromisoformat(raw_value)
    except ValueError as exc:
        raise ValueError(
            f"STORE_TODAY must be a valid ISO date (YYYY-MM-DD), got {raw_value!r}."
        ) from exc
    return parsed.isoformat()


def get_model() -> ChatOpenAI:
    """Create and return the configured OpenAI chat model.

    The model name comes from MODEL and the API key comes from OPENAI_API_KEY.
    A small retry budget and an in-memory rate limiter are applied.
    """
    _load_settings()
    model_name = _required_setting("MODEL")
    api_key = _required_setting("OPENAI_API_KEY")

    requests_per_minute = _requests_per_minute()
    requests_per_second = requests_per_minute / 60.0
    rate_limiter = InMemoryRateLimiter(
        requests_per_second=requests_per_second,
        check_every_n_seconds=0.1,
        max_bucket_size=1,
    )

    return ChatOpenAI(
        model=model_name,
        api_key=api_key,
        max_retries=2,
        rate_limiter=rate_limiter,
    )


def get_embeddings() -> OpenAIEmbeddings:
    """Create and return the configured OpenAI embeddings model.

    The embedding model comes from EMBEDDING_MODEL and the API key comes from
    OPENAI_API_KEY. EMBEDDING_DIM is used to request a fixed vector size.
    """
    _load_settings()
    model_name = os.getenv("EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL).strip() or DEFAULT_EMBEDDING_MODEL
    api_key = _required_setting("OPENAI_API_KEY")
    dimensions = _embedding_dim()
    return OpenAIEmbeddings(model=model_name, api_key=api_key, dimensions=dimensions)


def get_vector_client() -> Any:
    """Create and return the configured Pinecone client.

    PINECONE_API_KEY is required. PINECONE_INDEX names the existing index.
    """
    _load_settings()
    from pinecone import Pinecone

    api_key = _required_setting("PINECONE_API_KEY")
    return Pinecone(api_key=api_key)


def _rag_main() -> None:
    """Check embeddings and Pinecone configuration with one embedding call."""
    embeddings = get_embeddings()
    vector = get_embeddings_vector(embeddings)
    client = get_vector_client()
    index_name = os.getenv("PINECONE_INDEX", DEFAULT_PINECONE_INDEX).strip() or DEFAULT_PINECONE_INDEX
    # Light client check: index handle can be created without a network query.
    client.Index(index_name)
    print(len(vector))
    print("Pinecone OK")


def get_embeddings_vector(embeddings: OpenAIEmbeddings, text: str = "QuickBasket health check") -> list[float]:
    """Return one embedding vector for a small probe string."""
    return embeddings.embed_query(text)


def _main() -> None:
    """Run the configured config command."""
    if len(sys.argv) > 1 and sys.argv[1] == "rag":
        _rag_main()
        return

    model = get_model()
    response = model.invoke("Reply with the single word: ready")
    content = response.content
    if isinstance(content, str):
        print(content)
        return
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and "text" in item:
                parts.append(str(item["text"]))
            else:
                parts.append(str(item))
        print("".join(parts))
        return
    print(str(content))


if __name__ == "__main__":
    _main()
