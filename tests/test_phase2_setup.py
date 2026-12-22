from __future__ import annotations

import sys
from types import SimpleNamespace

from qdrant_client import QdrantClient

import copilot.config as config
from tests.fakes import fake_embeddings, memory_qdrant


def test_P4_fake_embeddings_is_deterministic_64_dim() -> None:
    embeddings = fake_embeddings()

    first = embeddings.embed_query("refund policy")
    second = embeddings.embed_query("refund policy")
    different = embeddings.embed_query("delivery timing")

    assert len(first) == 64
    assert first == second
    assert first != different


def test_P4_memory_qdrant_is_in_memory_client() -> None:
    client = memory_qdrant()

    assert isinstance(client, QdrantClient)


def test_P3_config_exports_embeddings_and_vector_client(monkeypatch, capsys) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-key")
    monkeypatch.setenv("EMBEDDING_MODEL", "text-embedding-3-small")
    monkeypatch.setenv("EMBEDDING_DIM", "1536")
    monkeypatch.setenv("PINECONE_API_KEY", "test-pinecone-key")
    monkeypatch.setenv("PINECONE_INDEX", "quickbasket-help-openai")

    class FakeEmbeddings:
        def __init__(self, model: str, api_key: str, dimensions: int) -> None:
            self.model = model
            self.api_key = api_key
            self.dimensions = dimensions

        def embed_query(self, text: str) -> list[float]:
            assert text
            return [0.1] * self.dimensions

    class FakeIndex:
        def __init__(self, name: str) -> None:
            self.name = name

    class FakePinecone:
        def __init__(self, api_key: str) -> None:
            self.api_key = api_key
            self.index_names: list[str] = []

        def Index(self, name: str) -> FakeIndex:
            self.index_names.append(name)
            return FakeIndex(name)

    monkeypatch.setattr(config, "OpenAIEmbeddings", FakeEmbeddings)
    fake_pinecone_module = SimpleNamespace(Pinecone=FakePinecone)
    monkeypatch.setitem(sys.modules, "pinecone", fake_pinecone_module)

    embeddings = config.get_embeddings()
    client = config.get_vector_client()

    assert isinstance(embeddings, FakeEmbeddings)
    assert embeddings.model == "text-embedding-3-small"
    assert embeddings.dimensions == 1536
    assert isinstance(client, FakePinecone)
    assert client.api_key == "test-pinecone-key"

    monkeypatch.setattr(sys, "argv", ["copilot.config", "rag"])
    config._main()
    output = capsys.readouterr().out.strip().splitlines()

    assert output[0] == "1536"
    assert output[1] == "Pinecone OK"
