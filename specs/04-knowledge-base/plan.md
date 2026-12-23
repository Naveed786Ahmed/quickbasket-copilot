# Plan: Help Center Knowledge Base

- Spec: specs/04-knowledge-base/spec.md

> A plan says HOW. Do not add new rules here. If a rule is missing, add it to the spec first.

## 1. Approach
<!-- How will we build it? 3 to 5 lines. -->
Implement Feature 4 as a new `copilot/knowledge.py` module that exposes the exact public contracts required by Phase 2: `load_help_pages`, `split_pages`, `build_index`, and `HelpSearch.search`. The module will use a dual-backend strategy: Pinecone for production (approved OpenAI embeddings + existing Pinecone index, dedicated Help Center namespace) and the in-memory Qdrant client only for offline tests. Rebuild will validate `data/help/`, load/split pages deterministically, refresh only the dedicated Help Center storage area, and return/print page and chunk counts. Search will embed queries with the same configured embeddings, return top 3 scored results, enforce `MIN_SCORE` as “not found”, and convert store/query failures into clear error results without crashing.

## 2. Files
| File | New or changed | What it does |
|---|---|---|
| `copilot/knowledge.py` | New | Implements Help page loading, heading/size chunking, metadata, idempotent rebuild, and HelpSearch with Pinecone production path + Qdrant offline-test path. |
| `copilot/cli.py` | Changed | Adds `rebuild-index` command that builds the Help Center knowledge base using configured embeddings/vector client and prints page/chunk counts; keeps existing `chat`/`logs` behavior unchanged. |
| `copilot/config.py` | Changed only if needed (minimal) | Reuse existing `get_embeddings()` / `get_vector_client()`; optionally expose/read the approved Pinecone index name default for knowledge/CLI wiring without changing existing behavior. |
| `tests/test_knowledge.py` | New (test task) | Offline tests for K1-K8 using `fake_embeddings()` and `memory_qdrant()`; includes mocked Pinecone behavior tests (no real network). |
| `tests/fakes.py` | No change expected | Existing Phase 2 fake helpers (`fake_embeddings`, `memory_qdrant`) are reused. |
| `specs/04-knowledge-base/spec.md` | No change | Approved WHAT/WHY source; no new rules added. |

## 3. Data
<!-- What do we store? Show its shape with one example. -->
Input help page (from `data/help/07-refund-policy.md`):
```text
# Refund policy
## Reasons we accept
Damaged, wrong item, missing, expired, not working, and changed mind.
```

Loaded page document (conceptual shape):
```python
Document(
  page_content="# Refund policy\n\n## Reasons we accept\n...",
  metadata={"file": "07-refund-policy.md", "title": "Refund policy"}
)
```

Chunk document / stored metadata (conceptual shape):
```python
{
  "id": "deterministic-chunk-id",
  "text": "## Reasons we accept\nDamaged, wrong item, missing, expired, not working, and changed mind.",
  "metadata": {
    "file": "07-refund-policy.md",
    "title": "Refund policy",
    "heading": "Reasons we accept",
    "source": "Refund policy › Reasons we accept"
  }
}
```

Search result shape (required contract):
```python
{
  "found": True,
  "results": [
    {"text": "...", "source": "Refund policy › Reasons we accept", "file": "07-refund-policy.md", "score": 0.91}
  ],
  "error": None
}
```

Not-found / failure shapes:
```python
{"found": False, "results": [], "error": None}
{"found": False, "results": [], "error": "Help Center search is unavailable."}
```

## 4. Functions
| Function | Input | Output | Rules |
|---|---|---|---|
| `load_help_pages(folder="data/help")` | folder path string | `list[Document]` (one per `.md` file) | K1. Read only `*.md` files from folder, sorted deterministically. Extract first `# ` title; use safe fallback if missing. Metadata includes `file` and `title`. Missing folder is a clear error for rebuild flow; loader validates input and does not guess outside `data/help/`. |
| `split_pages(pages, max_chars=800)` | page `Document`s, max chunk size | `list[Document]` chunks | K2. Split by `## ` headings first. For overlong sections, split again to <=800 chars with small overlap. Preserve text meaning/metadata. Every chunk metadata includes `file`, `title`, `heading`, `source` (`"Title › Heading"`). |
| `build_index(client, embeddings, collection="quickbasket_help", folder="data/help")` | vector client, embeddings, collection/namespace name, folder | `{"pages": int, "chunks": int}` | K1-K5. Validate folder exists and contains `.md` pages; missing/empty => clear error and no silent empty refresh. Load+split pages. Compute embeddings with configured embeddings. **Pinecone production path:** use existing index handle only (no index delete/create), refresh only dedicated namespace (`collection`), deterministic IDs + namespace clear/upsert for idempotent no-duplicate/no-stale rebuild. **Qdrant offline-test path:** when client is in-memory Qdrant fake, follow required collection rebuild behavior for that test contract. Return counts. |
| `HelpSearch.__init__(client, embeddings, collection="quickbasket_help", min_score=0.6)` | vector client, embeddings, collection/namespace, min score | `HelpSearch` instance | K3-K8. Store config; select backend by client type/capability (Pinecone production vs Qdrant fake). No global mutable state. |
| `HelpSearch.search(query)` | query string | `{"found": bool, "results": [{"text","source","file","score"}], "error": str|None}` | K3,K6-K8. Empty/whitespace query => `found False`, empty results, no crash. Embed query with same embeddings. Retrieve top 3 best matches from dedicated Help storage. If no results or best score < `min_score`, return not found with empty results. On unavailable store/query/embed error, return clear `error` and no crash. |

## 5. Screens
<!-- What does the user see and click? -->
No new customer/staff screen in Feature 4.

- Developer/staff terminal: run `uv run python -m copilot.cli rebuild-index` and see printed page and chunk counts (or a clear error).
- Developer terminal: run `uv run python -m copilot.config rag` (existing Phase 2 setup check) to confirm embeddings/vector config.

## 6. Test plan
| Test name | Checks criterion | Test file |
|---|---|---|
| `test_K1_load_help_pages_reads_only_help_folder` | K1-a: loads `.md` help pages with file/title metadata from `data/help/` only | `tests/test_knowledge.py` |
| `test_K1_missing_help_folder_rebuild_errors` | K1/K5 edge: missing folder gives clear error, no crash/empty refresh | `tests/test_knowledge.py` |
| `test_K2_split_pages_keeps_metadata_and_source` | K2-a: heading chunks keep file/title/heading/source | `tests/test_knowledge.py` |
| `test_K2_long_section_split_max_800_with_overlap` | K2-b: long sections split to <=800 with small overlap and preserved metadata | `tests/test_knowledge.py` |
| `test_K3_build_and_search_use_same_embeddings` | K3-a/b: rebuild embeds chunks and search embeds query via same embeddings object | `tests/test_knowledge.py` |
| `test_K4_qdrant_fake_offline_build_and_search` | K4-b contract: in-memory Qdrant fake works offline for public contract | `tests/test_knowledge.py` |
| `test_K4_pinecone_backend_uses_namespace_and_no_index_recreate` | K4-a (approved runtime): mocked Pinecone uses existing index handle + dedicated namespace; no index delete/create | `tests/test_knowledge.py` |
| `test_K5_rebuild_returns_counts_and_is_idempotent` | K5-a/b: rebuild prints/returns counts; rerun same counts, no duplicates | `tests/test_knowledge.py` |
| `test_K5_empty_help_folder_rebuild_errors_without_refresh` | K5 edge: empty folder clear error; no silent empty refresh | `tests/test_knowledge.py` |
| `test_K6_search_returns_top3_best_first_with_required_fields` | K6-a/b: top 3 best-first results include text/source/file/score | `tests/test_knowledge.py` |
| `test_K7_below_min_score_returns_not_found` | K7-a: best score below MIN_SCORE => not found, empty results | `tests/test_knowledge.py` |
| `test_K7_min_score_boundary_is_found` | K7-b: score equal to MIN_SCORE is treated as found | `tests/test_knowledge.py` |
| `test_K8_search_vector_store_error_returns_clear_error` | K8-a: unavailable store/query error => clear error result, no crash | `tests/test_knowledge.py` |
| `test_K8_rebuild_vector_store_error_returns_clear_error` | K8-b: rebuild failure => clear error, no crash | `tests/test_knowledge.py` |
| `test_search_empty_query_returns_not_found` | Edge: empty/whitespace query => not found, no crash | `tests/test_knowledge.py` |

Testing strategy:
- **Offline Qdrant tests (required contract):** use `fake_embeddings()` (`DeterministicFakeEmbedding(size=64)`) and `memory_qdrant()` (`QdrantClient(":memory:")`) only. No network, no real Pinecone, no real OpenAI.
- **Mocked Pinecone tests (approved runtime):** use a fake Pinecone client/index object with recorded calls (`Index`, `delete`, `upsert`, `query`) and `monkeypatch` env/config as needed. Assert existing-index-handle use, namespace passed, no index create/delete API called, top-3/min-score/error mapping. No network.
- **Phase 1 safety:** run full `uv run pytest` after Feature 4 tasks to confirm no regressions.

## 7. Risks
<!-- What could go wrong, and how will we notice? -->
- **Contract conflict (K5 literal text):** Phase 2 tech requirements say “delete the collection, create it again.” Approved architecture forbids deleting/recreating the existing Pinecone index. Plan uses a safe equivalent for Pinecone (refresh dedicated namespace only) while keeping the Qdrant fake path compatible with test contracts. This will be documented in code/tests/notes; do not silently change the public signature.
- **Contract conflict (K4/Qdrant wording):** Tech requirements name Qdrant collection/client; approved runtime is Pinecone. Plan preserves public function names/signatures and uses backend dispatch so tests can pass Qdrant fake clients while production uses Pinecone.
- **Signature preservation risk:** `build_index`/`HelpSearch` accept `client`; passing a Pinecone client is compatible with the signature but not with the doc's Qdrant-only wording. Hidden tests may assume Qdrant-specific behavior; Qdrant path must remain functional.
- **Stale/duplicate chunks:** mitigated by deterministic chunk IDs and namespace-scoped refresh before upsert.
- **Wrong score threshold behavior:** mitigated by explicit `best_score < min_score` tests including boundary (`== min_score` found).
- **Error handling drift:** any store/embed/query exception must become a clear error result/exception message as appropriate; tests will force failures.
- **Phase 1 regression:** keep changes additive (`knowledge.py`, CLI subcommand only), no edits to Phase 1 tools/guardrails/store behavior; verify with full pytest run.
- **Unresolved assumption:** Pinecone index name comes from approved config (`PINECONE_INDEX`, default `quickbasket-help-openai`) and `collection` maps to dedicated namespace in Pinecone path. If hidden tests require different config names, report conflict rather than silently changing contracts.
