"""Help Center knowledge base loading, indexing, and search."""

from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
from typing import Any

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter


DEFAULT_PINECONE_INDEX = "quickbasket-help-openai"


def load_help_pages(folder: str = "data/help") -> list[Document]:
    """Load Help Center Markdown pages from a folder.

    Only `.md` files are loaded, in deterministic sorted order. The first H1
    line (`# ...`) becomes the page title. If no H1 exists, the filename stem
    is used as a safe fallback title.
    """
    root = Path(folder)
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Help folder not found: {folder}")

    pages: list[Document] = []
    for path in sorted(root.glob("*.md")):
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        title = path.stem
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("# "):
                title = stripped[2:].strip() or path.stem
                break
        pages.append(
            Document(
                page_content=text,
                metadata={"file": path.name, "title": title},
            )
        )
    return pages


def _split_long_text(text: str, max_chars: int) -> list[str]:
    """Split long text into chunks of at most max_chars with small overlap."""
    if len(text) <= max_chars:
        return [text]
    overlap = min(80, max(20, max_chars // 10))
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=max_chars,
        chunk_overlap=overlap,
        separators=["\n\n", "\n", ". ", " ", ""],
        length_function=len,
    )
    parts = [part.strip() for part in splitter.split_text(text) if part.strip()]
    # Safety: enforce max_chars hard limit.
    final_parts: list[str] = []
    for part in parts:
        if len(part) <= max_chars:
            final_parts.append(part)
        else:
            for i in range(0, len(part), max_chars):
                piece = part[i : i + max_chars].strip()
                if piece:
                    final_parts.append(piece)
    return final_parts or [text[:max_chars]]


def _clean_preamble(lines: list[str], title: str) -> str:
    """Return preamble text without a standalone H1 title line."""
    cleaned: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped == f"# {title}" or (stripped.startswith("# ") and not cleaned):
            continue
        cleaned.append(line)
    return "\n".join(cleaned).strip()


def split_pages(pages: list[Document], max_chars: int = 800) -> list[Document]:
    """Split Help Center pages into chunks.

    Pages are split at `## ` headings first. Sections longer than max_chars are
    split again with a small overlap. Every chunk keeps file, title, heading,
    and source metadata.
    """
    chunks: list[Document] = []
    for page in pages:
        metadata = page.metadata if isinstance(page.metadata, dict) else {}
        file_name = str(metadata.get("file", ""))
        title = str(metadata.get("title", "")) or file_name or "Help"
        content = page.page_content or ""

        sections: list[tuple[str, str]] = []
        preamble_lines: list[str] = []
        current_heading: str | None = None
        current_lines: list[str] = []

        for line in content.splitlines():
            if line.startswith("## "):
                if current_heading is None:
                    preamble = _clean_preamble(preamble_lines, title)
                    if preamble:
                        sections.append((title or "Overview", preamble))
                else:
                    section_text = "\n".join(current_lines).strip()
                    if section_text:
                        sections.append((current_heading, section_text))
                current_heading = line[3:].strip() or "Overview"
                current_lines = [line]
            else:
                if current_heading is None:
                    preamble_lines.append(line)
                else:
                    current_lines.append(line)

        if current_heading is None:
            preamble = _clean_preamble(preamble_lines, title)
            if preamble:
                sections.append((title or "Overview", preamble))
        else:
            section_text = "\n".join(current_lines).strip()
            if section_text:
                sections.append((current_heading, section_text))

        if not sections and content.strip():
            sections = [(title or "Overview", content.strip())]

        for heading, section_text in sections:
            for part in _split_long_text(section_text, max_chars):
                chunks.append(
                    Document(
                        page_content=part,
                        metadata={
                            "file": file_name,
                            "title": title,
                            "heading": heading,
                            "source": f"{title} › {heading}",
                        },
                    )
                )
    return chunks


def _is_qdrant_client(client: Any) -> bool:
    name = client.__class__.__name__
    module = client.__class__.__module__
    return "QdrantClient" in name or module.startswith("qdrant_client")


def _pinecone_index_name() -> str:
    return os.getenv("PINECONE_INDEX", DEFAULT_PINECONE_INDEX).strip() or DEFAULT_PINECONE_INDEX


def _chunk_id(file_name: str, heading: str, index: int, text: str) -> str:
    raw = f"{file_name}|{heading}|{index}|{text}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _encode_doc_id(*, file_name: str, heading: str, source: str, index: int) -> str:
    """Encode chunk metadata into a deterministic, reversible Pinecone document ID."""
    payload = {"f": file_name, "h": heading, "s": source, "i": index}
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    encoded = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    return f"qbhelp_{encoded}"


def _decode_doc_id(doc_id: str) -> dict[str, Any]:
    """Decode chunk metadata from a Pinecone document ID."""
    if not isinstance(doc_id, str) or not doc_id.startswith("qbhelp_"):
        return {"file": "", "heading": "", "source": "", "index": -1}
    encoded = doc_id[len("qbhelp_") :]
    padding = "=" * (-len(encoded) % 4)
    try:
        raw = base64.urlsafe_b64decode((encoded + padding).encode("ascii"))
        payload = json.loads(raw.decode("utf-8"))
    except Exception:
        return {"file": "", "heading": "", "source": "", "index": -1}
    if not isinstance(payload, dict):
        return {"file": "", "heading": "", "source": "", "index": -1}
    return {
        "file": str(payload.get("f", "")),
        "heading": str(payload.get("h", "")),
        "source": str(payload.get("s", "")),
        "index": payload.get("i", -1),
    }


def _match_value(match: Any, *keys: str) -> Any:
    """Return the first matching key from a dict/object search hit."""
    if isinstance(match, dict):
        for key in keys:
            if key in match:
                return match[key]
        return None
    for key in keys:
        if hasattr(match, key):
            return getattr(match, key)
    return None


def _match_fields(match: Any) -> dict[str, Any]:
    """Return field mapping from a Pinecone search hit."""
    if isinstance(match, dict):
        fields = match.get("fields")
        if isinstance(fields, dict):
            return fields
        return match
    fields = getattr(match, "fields", None)
    if isinstance(fields, dict):
        return fields
    # Some SDK objects expose to_dict() with top-level or nested fields.
    to_dict = getattr(match, "to_dict", None)
    if callable(to_dict):
        try:
            data = to_dict()
            if isinstance(data, dict):
                nested = data.get("fields")
                if isinstance(nested, dict):
                    merged = dict(data)
                    merged.update(nested)
                    return merged
                return data
        except Exception:
            pass
    if hasattr(match, "__dict__"):
        data = vars(match)
        if isinstance(data, dict) and data:
            return data
    return {}


def _field_value(match: Any, *keys: str) -> str:
    """Read a string field from a Pinecone search hit."""
    fields = _match_fields(match)
    for key in keys:
        value = fields.get(key)
        if value is not None:
            return str(value)
    # Fallback: direct attribute/key access (supports Pinecone Document objects).
    for key in keys:
        value = _match_value(match, key)
        if value is not None:
            return str(value)
    # Fallback: dict-like get() method.
    getter = getattr(match, "get", None)
    if callable(getter):
        for key in keys:
            try:
                value = getter(key)
            except Exception:
                continue
            if value is not None:
                return str(value)
    return ""


def _is_missing_namespace_delete_error(exc: Exception) -> bool:
    """Return True only for the first-rebuild case where the namespace does not exist."""
    status = getattr(exc, "status", None)
    if status is None:
        status = getattr(exc, "status_code", None)
    try:
        status_code = int(status) if status is not None else None
    except Exception:
        status_code = None
    if status_code != 404:
        return False
    message = str(exc).lower()
    return "namespace" in message and "not found" in message


def _build_pinecone_index(client: Any, embeddings: Any, collection: str, chunks: list[Document]) -> None:
    index = client.Index(_pinecone_index_name())
    namespace = collection
    documents: list[dict[str, Any]] = []
    for i, chunk in enumerate(chunks):
        meta = chunk.metadata if isinstance(chunk.metadata, dict) else {}
        file_name = str(meta.get("file", ""))
        title = str(meta.get("title", ""))
        heading = str(meta.get("heading", ""))
        source = str(meta.get("source", ""))
        documents.append(
            {
                "_id": _encode_doc_id(file_name=file_name, heading=heading, source=source, index=i),
                "chunk_text": chunk.page_content,
                "title": title,
            }
        )

    # Refresh only the dedicated namespace; never delete/recreate the index.
    # Uses the index's configured integrated embedding (text-embedding-3-small).
    # On first rebuild the namespace may not exist yet; Pinecone returns 404.
    try:
        index.documents.delete(namespace=namespace, delete_all=True)
    except Exception as exc:
        if not _is_missing_namespace_delete_error(exc):
            raise

    if documents:
        batch_size = 96
        for start in range(0, len(documents), batch_size):
            index.documents.upsert(namespace=namespace, documents=documents[start : start + batch_size])


def _build_qdrant_index(client: Any, embeddings: Any, collection: str, chunks: list[Document]) -> None:
    from qdrant_client.http import models as qmodels

    texts = [chunk.page_content for chunk in chunks]
    vectors = embeddings.embed_documents(texts) if texts else []
    vector_size = len(vectors[0]) if vectors else len(embeddings.embed_query("dimension probe"))

    # Test-contract path for in-memory Qdrant fake: recreate collection.
    if hasattr(client, "collection_exists") and client.collection_exists(collection):
        client.delete_collection(collection)
    elif hasattr(client, "delete_collection"):
        try:
            client.delete_collection(collection)
        except Exception:
            pass
    client.create_collection(
        collection_name=collection,
        vectors_config=qmodels.VectorParams(size=vector_size, distance=qmodels.Distance.COSINE),
    )

    points: list[Any] = []
    for i, (chunk, vector) in enumerate(zip(chunks, vectors)):
        meta = chunk.metadata if isinstance(chunk.metadata, dict) else {}
        payload = {
            "text": chunk.page_content,
            "file": str(meta.get("file", "")),
            "title": str(meta.get("title", "")),
            "heading": str(meta.get("heading", "")),
            "source": str(meta.get("source", "")),
            "chunk_index": i,
        }
        points.append(qmodels.PointStruct(id=i + 1, vector=list(vector), payload=payload))
    if points:
        client.upsert(collection_name=collection, points=points)


def build_index(
    client: Any,
    embeddings: Any,
    collection: str = "quickbasket_help",
    folder: str = "data/help",
) -> dict[str, int]:
    """Build the Help Center knowledge base index.

    Production uses the approved Pinecone index and refreshes only the dedicated
    namespace. The in-memory Qdrant fake is supported for offline tests.
    """
    root = Path(folder)
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Help folder not found: {folder}")
    md_files = [p for p in sorted(root.glob("*.md")) if p.is_file()]
    if not md_files:
        raise ValueError(f"No help markdown files found in: {folder}")

    pages = load_help_pages(folder)
    chunks = split_pages(pages)
    if not chunks:
        raise ValueError(f"No help content chunks found in: {folder}")

    if _is_qdrant_client(client):
        _build_qdrant_index(client, embeddings, collection, chunks)
    else:
        _build_pinecone_index(client, embeddings, collection, chunks)

    return {"pages": len(pages), "chunks": len(chunks)}


class HelpSearch:
    """Search the Help Center knowledge base."""

    def __init__(
        self,
        client: Any,
        embeddings: Any,
        collection: str = "quickbasket_help",
        min_score: float = 0.6,
    ) -> None:
        self.client = client
        self.embeddings = embeddings
        self.collection = collection
        self.min_score = min_score

    def _search_pinecone(self, query: str) -> dict[str, Any]:
        index = self.client.Index(_pinecone_index_name())
        response = index.documents.search(
            namespace=self.collection,
            top_k=3,
            score_by=[{"type": "embed", "field": "chunk_text", "query": query}],
            include_fields=["chunk_text", "title"],
        )
        matches = response.get("matches", []) if isinstance(response, dict) else getattr(response, "matches", [])
        results: list[dict[str, Any]] = []
        for match in matches or []:
            score_value = _match_value(match, "_score", "score")
            score = float(score_value) if score_value is not None else 0.0
            doc_id = str(_match_value(match, "_id", "id") or "")
            meta = _decode_doc_id(doc_id)
            text = _field_value(match, "chunk_text", "text")
            results.append(
                {
                    "text": text,
                    "source": str(meta.get("source", "")),
                    "file": str(meta.get("file", "")),
                    "score": score,
                }
            )
        return self._apply_threshold(results)

    def _search_qdrant(self, query: str) -> dict[str, Any]:
        vector = self.embeddings.embed_query(query)
        response = self.client.query_points(
            collection_name=self.collection,
            query=list(vector),
            limit=3,
            with_payload=True,
        )
        points = getattr(response, "points", response)
        results: list[dict[str, Any]] = []
        for point in points or []:
            score = float(getattr(point, "score", 0.0) if not isinstance(point, dict) else point.get("score", 0.0))
            payload = getattr(point, "payload", None) if not isinstance(point, dict) else point.get("payload")
            payload = payload or {}
            if not isinstance(payload, dict):
                payload = dict(payload)
            results.append(
                {
                    "text": str(payload.get("text", "")),
                    "source": str(payload.get("source", "")),
                    "file": str(payload.get("file", "")),
                    "score": score,
                }
            )
        return self._apply_threshold(results)

    def _apply_threshold(self, results: list[dict[str, Any]]) -> dict[str, Any]:
        ranked = sorted(results, key=lambda item: item.get("score", 0.0), reverse=True)[:3]
        if not ranked or float(ranked[0].get("score", 0.0)) < float(self.min_score):
            return {"found": False, "results": [], "error": None}
        return {"found": True, "results": ranked, "error": None}

    def search(self, query: str) -> dict[str, Any]:
        """Search indexed Help Center chunks."""
        if not isinstance(query, str) or not query.strip():
            return {"found": False, "results": [], "error": None}
        try:
            if _is_qdrant_client(self.client):
                return self._search_qdrant(query)
            return self._search_pinecone(query)
        except Exception as exc:
            return {
                "found": False,
                "results": [],
                "error": f"Help Center search unavailable: {exc.__class__.__name__}",
            }
