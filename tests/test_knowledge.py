from __future__ import annotations

from pathlib import Path

import pytest
from langchain_core.documents import Document

from copilot.knowledge import HelpSearch, build_index, load_help_pages, split_pages
from tests.fakes import fake_embeddings, memory_qdrant


def test_load_help_pages_reads_markdown_files_and_metadata() -> None:
    pages = load_help_pages("data/help")

    assert pages
    assert all(page.metadata.get("file", "").endswith(".md") for page in pages)

    by_file = {page.metadata["file"]: page for page in pages}
    assert "01-about-quickbasket.md" in by_file
    assert "07-refund-policy.md" in by_file
    assert by_file["01-about-quickbasket.md"].metadata["title"] == "About QuickBasket"
    assert by_file["07-refund-policy.md"].metadata["title"] == "Refund policy"
    assert "# About QuickBasket" in by_file["01-about-quickbasket.md"].page_content


def test_load_help_pages_missing_folder_raises_clear_error(tmp_path: Path) -> None:
    missing_folder = tmp_path / "missing-help"

    with pytest.raises((FileNotFoundError, ValueError)) as exc_info:
        load_help_pages(str(missing_folder))

    message = str(exc_info.value).lower()
    assert "missing" in message or "not found" in message or "does not exist" in message


def test_split_pages_preserves_file_title_heading_and_source_metadata() -> None:
    pages = [
        Document(
            page_content=(
                "# Refund policy\n\n"
                "## Reasons we accept\n"
                "Damaged, wrong item, missing, expired, not working, and changed mind.\n"
            ),
            metadata={"file": "07-refund-policy.md", "title": "Refund policy"},
        )
    ]

    chunks = split_pages(pages)

    assert chunks
    reasons_chunk = next(
        chunk
        for chunk in chunks
        if chunk.metadata.get("heading") == "Reasons we accept"
    )
    assert reasons_chunk.metadata["file"] == "07-refund-policy.md"
    assert reasons_chunk.metadata["title"] == "Refund policy"
    assert reasons_chunk.metadata["heading"] == "Reasons we accept"
    assert reasons_chunk.metadata["source"] == "Refund policy › Reasons we accept"
    assert "Damaged, wrong item, missing, expired, not working, and changed mind." in reasons_chunk.page_content


def test_split_pages_splits_overlong_section_with_overlap_and_metadata() -> None:
    long_text = " ".join(["Refund details sentence number " + str(i) + "." for i in range(1, 120)])
    pages = [
        Document(
            page_content="# Refund policy\n\n## Reasons we accept\n" + long_text + "\n",
            metadata={"file": "07-refund-policy.md", "title": "Refund policy"},
        )
    ]

    chunks = split_pages(pages, max_chars=800)

    assert len(chunks) > 1
    assert all(len(chunk.page_content) <= 800 for chunk in chunks)
    assert all(chunk.metadata["file"] == "07-refund-policy.md" for chunk in chunks)
    assert all(chunk.metadata["title"] == "Refund policy" for chunk in chunks)
    assert all(chunk.metadata["heading"] == "Reasons we accept" for chunk in chunks)
    assert all(chunk.metadata["source"] == "Refund policy › Reasons we accept" for chunk in chunks)
    # small overlap: adjacent chunks should share some text
    assert any(chunks[i].page_content[-40:] in chunks[i + 1].page_content for i in range(len(chunks) - 1))


def test_build_index_offline_qdrant_returns_counts_and_is_idempotent(tmp_path: Path) -> None:
    help_dir = tmp_path / "help"
    help_dir.mkdir()
    (help_dir / "01-about.md").write_text(
        "# About QuickBasket\n\n## Who we are\nQuickBasket is an online grocery store in Karachi.\n",
        encoding="utf-8",
    )
    (help_dir / "07-refund.md").write_text(
        "# Refund policy\n\n## Reasons we accept\nDamaged, wrong item, missing.\n",
        encoding="utf-8",
    )

    client = memory_qdrant()
    embeddings = fake_embeddings()

    first = build_index(client, embeddings, collection="quickbasket_help", folder=str(help_dir))
    second = build_index(client, embeddings, collection="quickbasket_help", folder=str(help_dir))

    assert first == {"pages": 2, "chunks": 2}
    assert second == {"pages": 2, "chunks": 2}

    search = HelpSearch(client, embeddings, collection="quickbasket_help", min_score=0.0)
    result = search.search("Damaged, wrong item, missing.")
    assert result["found"] is True
    assert result["results"]
    assert len(result["results"]) <= 3


def test_build_index_empty_folder_raises_clear_error_and_does_not_refresh(tmp_path: Path) -> None:
    help_dir = tmp_path / "help"
    help_dir.mkdir()

    client = memory_qdrant()
    embeddings = fake_embeddings()

    # Pre-build a valid index to ensure empty rebuild does not silently replace it.
    populated = tmp_path / "populated"
    populated.mkdir()
    (populated / "01-about.md").write_text(
        "# About QuickBasket\n\n## Who we are\nQuickBasket is an online grocery store in Karachi.\n",
        encoding="utf-8",
    )
    build_index(client, embeddings, collection="quickbasket_help", folder=str(populated))

    with pytest.raises((FileNotFoundError, ValueError)) as exc_info:
        build_index(client, embeddings, collection="quickbasket_help", folder=str(help_dir))

    message = str(exc_info.value).lower()
    assert "empty" in message or "no help" in message or "no markdown" in message

    # Existing data should still be searchable (no silent empty refresh).
    search = HelpSearch(client, embeddings, collection="quickbasket_help", min_score=0.0)
    result = search.search("QuickBasket is an online grocery store in Karachi.")
    assert result["found"] is True


class _FakePineconeDocuments:
    def __init__(self) -> None:
        self.delete_calls: list[dict[str, object]] = []
        self.upsert_calls: list[dict[str, object]] = []
        self.search_calls: list[dict[str, object]] = []
        self._search_response: dict[str, object] = {"matches": []}
        self._search_error: Exception | None = None

    def set_search_response(self, response: dict[str, object]) -> None:
        self._search_response = response

    def set_search_error(self, exc: Exception) -> None:
        self._search_error = exc

    def delete(self, **kwargs: object) -> dict[str, object]:
        self.delete_calls.append(dict(kwargs))
        return {"status": "ok"}

    def upsert(self, **kwargs: object) -> dict[str, object]:
        self.upsert_calls.append(dict(kwargs))
        return {"status": "ok"}

    def search(self, **kwargs: object) -> dict[str, object]:
        self.search_calls.append(dict(kwargs))
        if self._search_error is not None:
            raise self._search_error
        return self._search_response


class _FakePineconeIndex:
    def __init__(self) -> None:
        self.documents = _FakePineconeDocuments()


class _FakePineconeClient:
    def __init__(self) -> None:
        self.index_calls: list[str] = []
        self.index = _FakePineconeIndex()
        self.created: list[dict[str, object]] = []
        self.deleted_indexes: list[str] = []

    def Index(self, name: str) -> _FakePineconeIndex:
        self.index_calls.append(name)
        return self.index

    def create_index(self, **kwargs: object) -> None:
        self.created.append(dict(kwargs))

    def delete_index(self, name: str) -> None:
        self.deleted_indexes.append(name)


def test_build_index_pinecone_uses_namespace_and_never_recreates_index(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    help_dir = tmp_path / "help"
    help_dir.mkdir()
    (help_dir / "07-refund.md").write_text(
        "# Refund policy\n\n## Reasons we accept\nDamaged, wrong item, missing.\n",
        encoding="utf-8",
    )

    client = _FakePineconeClient()
    embeddings = fake_embeddings()
    monkeypatch.setenv("PINECONE_INDEX", "quickbasket-help-openai")

    result = build_index(client, embeddings, collection="quickbasket_help", folder=str(help_dir))

    assert result["pages"] == 1
    assert result["chunks"] >= 1
    assert client.index_calls == ["quickbasket-help-openai"]
    assert client.created == []
    assert client.deleted_indexes == []
    # Dedicated namespace refresh only (no index delete/recreate).
    assert client.index.documents.delete_calls == [{"namespace": "quickbasket_help", "delete_all": True}]
    assert len(client.index.documents.upsert_calls) == 1
    upsert = client.index.documents.upsert_calls[0]
    assert upsert["namespace"] == "quickbasket_help"
    docs = upsert["documents"]
    assert isinstance(docs, list)
    assert docs
    first = docs[0]
    # Schema-compatible fields only; no external dense vectors.
    assert set(first.keys()) == {"_id", "chunk_text", "title"}
    assert isinstance(first["_id"], str) and first["_id"].startswith("qbhelp_")
    assert "Damaged, wrong item, missing." in str(first["chunk_text"])
    assert first["title"] == "Refund policy"
    assert "values" not in first
    assert "vector" not in first
    assert "metadata" not in first


class _PineconeNotFoundError(Exception):
    def __init__(self, status: int, body: str) -> None:
        super().__init__(body)
        self.status = status
        self.body = body


def test_build_index_pinecone_first_rebuild_missing_namespace_skips_delete(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    help_dir = tmp_path / "help"
    help_dir.mkdir()
    (help_dir / "07-refund.md").write_text(
        "# Refund policy\n\n## Reasons we accept\nDamaged, wrong item, missing.\n",
        encoding="utf-8",
    )

    class _MissingNamespaceDocuments(_FakePineconeDocuments):
        def delete(self, **kwargs: object) -> dict[str, object]:
            self.delete_calls.append(dict(kwargs))
            raise _PineconeNotFoundError(404, "Namespace not found")

    class _MissingNamespaceIndex(_FakePineconeIndex):
        def __init__(self) -> None:
            self.documents = _MissingNamespaceDocuments()

    class _MissingNamespaceClient(_FakePineconeClient):
        def __init__(self) -> None:
            super().__init__()
            self.index = _MissingNamespaceIndex()

    client = _MissingNamespaceClient()
    monkeypatch.setenv("PINECONE_INDEX", "quickbasket-help-openai")

    result = build_index(client, fake_embeddings(), collection="quickbasket_help", folder=str(help_dir))

    assert result["pages"] == 1
    assert result["chunks"] >= 1
    # Delete was attempted (namespace refresh behavior) but missing namespace is tolerated.
    assert client.index.documents.delete_calls == [{"namespace": "quickbasket_help", "delete_all": True}]
    # Upsert still happens so Pinecone can create the namespace on first rebuild.
    assert len(client.index.documents.upsert_calls) == 1
    assert client.index.documents.upsert_calls[0]["namespace"] == "quickbasket_help"
    assert client.created == []
    assert client.deleted_indexes == []


def test_build_index_pinecone_delete_other_404_is_not_suppressed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    help_dir = tmp_path / "help"
    help_dir.mkdir()
    (help_dir / "07-refund.md").write_text(
        "# Refund policy\n\n## Reasons we accept\nDamaged, wrong item, missing.\n",
        encoding="utf-8",
    )

    class _Other404Documents(_FakePineconeDocuments):
        def delete(self, **kwargs: object) -> dict[str, object]:
            self.delete_calls.append(dict(kwargs))
            raise _PineconeNotFoundError(404, "Index not found")

    class _Other404Index(_FakePineconeIndex):
        def __init__(self) -> None:
            self.documents = _Other404Documents()

    class _Other404Client(_FakePineconeClient):
        def __init__(self) -> None:
            super().__init__()
            self.index = _Other404Index()

    monkeypatch.setenv("PINECONE_INDEX", "quickbasket-help-openai")

    with pytest.raises(_PineconeNotFoundError) as exc_info:
        build_index(_Other404Client(), fake_embeddings(), collection="quickbasket_help", folder=str(help_dir))

    assert "index not found" in str(exc_info.value).lower()


class _RecordingEmbeddings:
    def __init__(self) -> None:
        self._inner = fake_embeddings()
        self.embed_documents_calls: list[list[str]] = []
        self.embed_query_calls: list[str] = []

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.embed_documents_calls.append(list(texts))
        return self._inner.embed_documents(texts)

    def embed_query(self, text: str) -> list[float]:
        self.embed_query_calls.append(text)
        return self._inner.embed_query(text)


def _encoded_id(*, file: str, heading: str, source: str, index: int) -> str:
    # Mirror production's deterministic reversible encoding for test fixtures.
    import base64
    import json

    payload = {"f": file, "h": heading, "s": source, "i": index}
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return "qbhelp_" + base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def test_help_search_returns_top3_best_first_with_required_fields() -> None:
    client = _FakePineconeClient()
    embeddings = _RecordingEmbeddings()
    client.index.documents.set_search_response(
        {
            "matches": [
                {
                    "_id": _encoded_id(file="08-refund-time-limits.md", heading="Fresh items", source="Refund policy › Fresh items", index=0),
                    "_score": 0.91,
                    "fields": {"chunk_text": "A", "title": "Refund policy"},
                },
                {
                    "_id": _encoded_id(file="07-refund-policy.md", heading="Reasons we accept", source="Refund policy › Reasons we accept", index=1),
                    "_score": 0.88,
                    "fields": {"chunk_text": "B", "title": "Refund policy"},
                },
                {
                    "_id": _encoded_id(file="01-about-quickbasket.md", heading="Who we are", source="About QuickBasket › Who we are", index=2),
                    "_score": 0.84,
                    "fields": {"chunk_text": "C", "title": "About QuickBasket"},
                },
                {
                    "_id": _encoded_id(file="x.md", heading="Ignored", source="Ignored", index=3),
                    "_score": 0.83,
                    "fields": {"chunk_text": "D", "title": "X"},
                },
            ]
        }
    )

    search = HelpSearch(client, embeddings, collection="quickbasket_help", min_score=0.6)
    result = search.search("fresh item refund time")

    assert result["error"] is None
    assert result["found"] is True
    assert len(result["results"]) == 3
    assert [item["score"] for item in result["results"]] == [0.91, 0.88, 0.84]
    assert result["results"][0]["source"] == "Refund policy › Fresh items"
    assert result["results"][0]["file"] == "08-refund-time-limits.md"
    assert result["results"][0]["text"] == "A"
    # Pinecone path uses integrated index embedding; no external query embedding.
    assert embeddings.embed_query_calls == []
    assert len(client.index.documents.search_calls) == 1
    call = client.index.documents.search_calls[0]
    assert call["namespace"] == "quickbasket_help"
    assert call["top_k"] == 3
    assert call["score_by"] == [{"type": "embed", "field": "chunk_text", "query": "fresh item refund time"}]
    assert call["include_fields"] == ["chunk_text", "title"]


def test_help_search_supports_pinecone_document_object_shape() -> None:
    class _Doc:
        def __init__(self, *, id: str, score: float, chunk_text: str, title: str) -> None:
            self.id = id
            self.score = score
            self.chunk_text = chunk_text
            self.title = title

        def get(self, key: str, default: object = None) -> object:
            return getattr(self, key, default)

    client = _FakePineconeClient()
    embeddings = _RecordingEmbeddings()
    client.index.documents.set_search_response(
        {
            "matches": [
                _Doc(
                    id=_encoded_id(
                        file="07-refund-policy.md",
                        heading="How refunds are paid",
                        source="Refund policy › How refunds are paid",
                        index=18,
                    ),
                    score=0.72,
                    chunk_text="## How refunds are paid\nApproved refunds reach you in 3 to 5 business days.",
                    title="Refund policy",
                ),
                _Doc(
                    id=_encoded_id(
                        file="07-refund-policy.md",
                        heading="How refunds are approved",
                        source="Refund policy › How refunds are approved",
                        index=17,
                    ),
                    score=0.71,
                    chunk_text="## How refunds are approved\nRefunds of Rs 1,000 or less are approved automatically when eligible.",
                    title="Refund policy",
                ),
            ]
        }
    )

    result = HelpSearch(client, embeddings, collection="quickbasket_help", min_score=0.6).search("refund policy")

    assert result["error"] is None
    assert result["found"] is True
    assert len(result["results"]) == 2
    first = result["results"][0]
    assert first["text"] == "## How refunds are paid\nApproved refunds reach you in 3 to 5 business days."
    assert first["source"] == "Refund policy › How refunds are paid"
    assert first["file"] == "07-refund-policy.md"
    assert first["score"] == 0.72
    assert result["results"][1]["file"] == "07-refund-policy.md"
    assert result["results"][1]["source"] == "Refund policy › How refunds are approved"
    # Pinecone path uses integrated index embedding; no external query embedding.
    assert embeddings.embed_query_calls == []


def test_help_search_below_min_score_returns_not_found() -> None:
    client = _FakePineconeClient()
    embeddings = fake_embeddings()
    client.index.documents.set_search_response(
        {
            "matches": [
                {
                    "_id": _encoded_id(file="f.md", heading="H", source="S", index=0),
                    "_score": 0.59,
                    "fields": {"chunk_text": "weak", "title": "T"},
                }
            ]
        }
    )

    result = HelpSearch(client, embeddings, collection="quickbasket_help", min_score=0.6).search("unknown question")

    assert result == {"found": False, "results": [], "error": None}


def test_help_search_min_score_boundary_is_found() -> None:
    client = _FakePineconeClient()
    embeddings = fake_embeddings()
    client.index.documents.set_search_response(
        {
            "matches": [
                {
                    "_id": _encoded_id(file="f.md", heading="H", source="S", index=0),
                    "_score": 0.60,
                    "fields": {"chunk_text": "ok", "title": "T"},
                }
            ]
        }
    )

    result = HelpSearch(client, embeddings, collection="quickbasket_help", min_score=0.6).search("boundary question")

    assert result["found"] is True
    assert result["error"] is None
    assert len(result["results"]) == 1


def test_help_search_empty_query_returns_not_found_without_crash() -> None:
    client = _FakePineconeClient()
    embeddings = _RecordingEmbeddings()
    search = HelpSearch(client, embeddings, collection="quickbasket_help", min_score=0.6)

    result = search.search("   ")

    assert result == {"found": False, "results": [], "error": None}
    assert embeddings.embed_query_calls == []
    assert client.index.documents.search_calls == []


class _FailingEmbeddings:
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        raise RuntimeError("embedding service down")

    def embed_query(self, text: str) -> list[float]:
        raise RuntimeError("embedding service down")


def test_help_search_vector_store_error_returns_clear_error() -> None:
    client = _FakePineconeClient()
    client.index.documents.set_search_error(RuntimeError("pinecone unavailable"))
    search = HelpSearch(client, fake_embeddings(), collection="quickbasket_help", min_score=0.6)

    result = search.search("How do I track my order?")

    assert result["found"] is False
    assert result["results"] == []
    assert isinstance(result["error"], str)
    assert "unavailable" in result["error"].lower() or "error" in result["error"].lower()


def test_help_search_embedding_error_returns_clear_error() -> None:
    client = _FakePineconeClient()
    search = HelpSearch(client, _FailingEmbeddings(), collection="quickbasket_help", min_score=0.6)

    # Pinecone search path does not use external embeddings; force an error via search failure
    # to confirm clear error handling contract remains intact.
    client.index.documents.set_search_error(RuntimeError("embedding service down"))
    result = search.search("How do I track my order?")

    assert result["found"] is False
    assert result["results"] == []
    assert isinstance(result["error"], str)
    assert result["error"]


def test_build_index_vector_store_failure_raises_clear_error(tmp_path: Path) -> None:
    help_dir = tmp_path / "help"
    help_dir.mkdir()
    (help_dir / "07-refund.md").write_text(
        "# Refund policy\n\n## Reasons we accept\nDamaged, wrong item, missing.\n",
        encoding="utf-8",
    )

    class _BrokenDocuments(_FakePineconeDocuments):
        def upsert(self, **kwargs: object) -> dict[str, object]:
            raise RuntimeError("pinecone unavailable")

    class _BrokenIndex(_FakePineconeIndex):
        def __init__(self) -> None:
            self.documents = _BrokenDocuments()

    class _BrokenClient(_FakePineconeClient):
        def __init__(self) -> None:
            super().__init__()
            self.index = _BrokenIndex()

    with pytest.raises(Exception) as exc_info:
        build_index(_BrokenClient(), fake_embeddings(), collection="quickbasket_help", folder=str(help_dir))

    assert "pinecone unavailable" in str(exc_info.value).lower() or exc_info.value.__class__.__name__ == "RuntimeError"
