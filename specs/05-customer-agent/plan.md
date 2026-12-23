# Plan: Customer Agent and Backend

- Spec: specs/05-customer-agent/spec.md

> A plan says HOW. Do not add new rules here. If a rule is missing, add it to the spec first.

## 1. Approach
Build Feature 5 as two focused, modular files matching `TECH-REQUIREMENTS-PHASE-2.md`:
1. `copilot/customer_agent.py`: customer loader, login verifier, `CustomerContext`, the exact 8 tools bound to `store`/`desk`/`search`/`customers` via `ToolRuntime`, A5 system prompt (with G13 data-not-instructions and Phase 1 canary/security rules), `build_customer_agent(...)` reusing Phase 1 guardrail/PII/logging middleware helpers without changing Phase 1, and `chat_once(...)` returning `{"reply", "sources", "ticket"}` from the current turn's tool results only.
2. `copilot/api.py`: `create_app(...)` FastAPI factory calling `load_dotenv()` first, with instance-local session token store (`secrets.token_urlsafe`), per-customer G15 sliding-window message rate limiter (defaulting to `MAX_MESSAGES_PER_10_MIN` / `20` when `max_messages=None`, never disabled), per-customer G16 failed-login tracker & 10-minute lockout (5 failures in 10 min → 429; bounded tracking dicts with `MAX_CUSTOMER_ID_LENGTH=64` and `MAX_TRACKED_LOGIN_IDS=1000`), Bearer auth dependency, CORS restricted to `frontend_origin` (`GET`, `POST`, `OPTIONS`; `Authorization`, `Content-Type`), endpoints `/api/health`, `/api/login`, `/api/logout`, `/api/chat`, `/api/tickets`, graceful error handling returning a polite apology (never crashing), and safe JSONL logging with `customer_id` and never session tokens.

No Phase 1 files are modified. Feature 6 (`copilot/tickets.py`, `copilot/triage.py`, SQLite `Store(db_path=...)`, staff CLI) and Feature 7 (`web/`) are not implemented here; `desk` is accepted via injection and mocked/faked in tests.

## 2. Files
| File | New or changed | What it does |
|---|---|---|
| `copilot/customer_agent.py` | New | `load_customers`, `check_login`, `CustomerContext`, `CUSTOMER_TOOL_NAMES`, `build_customer_agent`, `chat_once`, 8 customer tools, A5 prompt, customer-aware G1–G7/G9/G17 middleware wiring. |
| `copilot/api.py` | New | `create_app(...)` FastAPI backend with session tokens, auth, CORS, 5 endpoints, safe error handling, customer-scoped logging. |
| `tests/test_customer_agent.py` | New | Offline unit & API tests (≥10 tests, target ~16) using `FakeChatModel`, fake `HelpSearch`, fake `desk`, `Store`, and FastAPI `TestClient`. |
| `specs/05-customer-agent/spec.md` | New | Approved Feature 5 specification. |
| `specs/05-customer-agent/plan.md` | New | This implementation plan. |
| `specs/05-customer-agent/tasks.md` | New | Task checklist (each ≤30 min, tests before code). |

*(No edits to `copilot/agent.py`, `copilot/store.py`, `copilot/safety.py`, `copilot/logs.py`, `copilot/config.py`, `copilot/knowledge.py`, `copilot/cli.py`, `.env`, `.env.example`, `AGENTS.md`, or requirements docs.)*

## 3. Data
Customer record (`data/customers.json`):
```json
{
  "customer_id": "C-101",
  "name": "Ayesha Siddiqui",
  "phone": "0300-1234567",
  "area": "Gulshan-e-Iqbal",
  "order_ids": ["QB-1001"]
}
```

Session & guardrail state (instance-local inside `create_app`, never global mutable state):
```python
sessions: dict[str, str]              # token -> customer_id
message_times: dict[str, deque[float]] # customer_id -> timestamps in last 600s (G15)
failed_logins: dict[str, deque[float]] # customer_id -> failed login timestamps in last 600s (G16)
locked_until: dict[str, float]         # customer_id -> monotonic/epoch unlock timestamp (G16)
```

`chat_once` return value:
```json
{
  "reply": "From: Refund time limits › Fresh items ...",
  "sources": ["Refund time limits › Fresh items"],
  "ticket": {"ticket_id": "T-0001", "status": "open"}
}
```

API responses:
- `GET /api/health` → `{"status": "ok"}`
- `POST /api/login` → `200 {"token": "...", "customer_id": "C-101", "name": "Ayesha Siddiqui"}` or `401 {"detail": "Wrong customer ID or digits."}`
- `POST /api/logout` → `200 {"ok": true}` or `401`
- `POST /api/chat` → `200 {"chat_id": "chat-1", "reply": "...", "sources": [...], "ticket": ...}` or `401`
- `GET /api/tickets` → `200 {"tickets": [{"ticket_id", "status", "summary", "order_id", "staff_reply"}]}` or `401`

Injected `desk` interface (provided by Feature 6 at runtime or fake in tests):
- `desk.create(customer_id, reason, summary, category="other", priority=None, order_id=None, chat_summary="", refund=None) -> dict`
- `desk.for_customer(customer_id) -> list[dict]`

## 4. Functions
| Function | Input | Output | Rules |
|---|---|---|---|
| `load_customers(path="data/customers.json")` | path string/Path | `dict[str, dict]` keyed by `customer_id` | A1 |
| `check_login(customers, customer_id, last4)` | customers dict, id, last4 | `bool` (True only if ID exists and `last4` is 4 digits matching last 4 digits of phone) | A1 |
| `CustomerContext` | `customer_id: str` | dataclass for `ToolRuntime` context schema | A3, G14 |
| `CUSTOMER_TOOL_NAMES` | constant | exact 8 tool names | A4 |
| `build_customer_system_prompt()` | none | system prompt string with A5, G5, G13 rules | A5, G5, G13 |
| `build_customer_agent(model, store, desk, search, customers, checkpointer=None, log_path="logs/copilot.jsonl")` | injected deps | LangChain `create_agent` graph with `context_schema=CustomerContext` and middleware | A3–A7, A11–A12, G1–G7, G9, G17 |
| `chat_once(agent, customer_id, chat_id, message)` | agent, customer_id, chat_id, text | `{"reply": str, "sources": list[str], "ticket": {"ticket_id", "status"} | None}` | A3, A6, A9, A11 |
| `create_app(model=None, store=None, desk=None, search=None, customers=None, log_path="logs/copilot.jsonl", frontend_origin=None, max_messages=None)` | optional injected deps | `FastAPI` app with instance-local sessions & CORS | A1–A3, A8–A12 |

Middleware order in `build_customer_agent` (reusing Phase 1 helpers without modifying `copilot/agent.py`):
1. Customer input guardrail (reuses `check_input`, `G3_REPLY`, `log_event` with `customer_id`; tracks 3 strikes per thread and calls `desk.create(..., reason="chat_flagged")` when `desk` is available).
2. `PIIInputMiddleware()` (reused directly from `copilot.agent`).
3. `LimitMessageMiddleware()` (reused directly from `copilot.agent`).
4. `ModelCallLimitMiddleware(run_limit=8, exit_behavior="end")` (G9).
5. `ToolCallLimitMiddleware(tool_name="request_refund", thread_limit=2, exit_behavior="end")` (G17).
6. Customer `ToolCallLoggingMiddleware` (logs `tool_call` with `thread_id` and `customer_id`, masks args).
7. `ToolErrorMiddleware` (logs `error` with `customer_id`, returns polite apology + ticket offer, A11).
8. Customer output safety middleware (canary leak check using G3 reply + strike update, PII masking on output, limit message normalization, logs with `customer_id`).

*Note:* No `HumanInTheLoopMiddleware` (per X2). No global mutable state (sessions live inside `create_app` closure; tools close over injected instances).

## 5. Screens
No UI screens in Feature 5 (web UI is Feature 7). Endpoints are testable via `TestClient` and FastAPI `/docs`.

## 6. Test plan
| Test name | Checks criterion | Test file |
|---|---|---|
| `test_A1_login_success_and_same_error_message` | A1-a, A1-b | `tests/test_customer_agent.py` |
| `test_A2_token_is_unguessable_and_logout_invalidates` | A2-a, A2-b | `tests/test_customer_agent.py` |
| `test_A3_customer_id_comes_from_session_not_message` | A3-a | `tests/test_customer_agent.py` |
| `test_A4_agent_has_exact_8_customer_tools` | A4-a | `tests/test_customer_agent.py` |
| `test_A5_system_prompt_has_required_rules` | A5-a | `tests/test_customer_agent.py` |
| `test_A6_chat_memory_isolated_by_chat_and_customer` | A6-a, A6-b | `tests/test_customer_agent.py` |
| `test_A7_foreign_order_matches_nonexistent_order` | A7-a | `tests/test_customer_agent.py` |
| `test_A8_health_and_my_tickets_endpoints` | A8-a, A8-b | `tests/test_customer_agent.py` |
| `test_A9_chat_response_returns_sources_and_ticket_for_turn_only` | A9-a | `tests/test_customer_agent.py` |
| `test_A10_protected_endpoints_401_and_cors_origin` | A10-a, A10-b | `tests/test_customer_agent.py` |
| `test_A11_tool_or_help_error_returns_apology_no_crash` | A11-a | `tests/test_customer_agent.py` |
| `test_A12_logs_include_customer_id_and_never_token` | A12-a | `tests/test_customer_agent.py` |
| `test_refund_auto_pays_up_to_1000` | Refund-a | `tests/test_customer_agent.py` |
| `test_refund_over_1000_creates_ticket_no_payment` | Refund-b | `tests/test_customer_agent.py` |
| `test_refund_ineligible_or_foreign_is_refused` | Refund-c | `tests/test_customer_agent.py` |
| `test_G15_rate_limit_default_20_and_custom_limit` | G15-a, G15-b | `tests/test_customer_agent.py` |
| `test_G16_login_lockout_after_5_failed_attempts` | G16-a | `tests/test_customer_agent.py` |
| `test_refund_boundary_1000_auto_pays_and_1001_creates_ticket` | Refund-a, Refund-b boundary | `tests/test_customer_agent.py` |
| `test_G15_custom_invalid_zero_and_window_expiry` | G15 custom/invalid/expiry | `tests/test_customer_agent.py` |
| `test_G16_lockout_expiry_and_reset_on_success` | G16 expiry/reset | `tests/test_customer_agent.py` |
| `test_create_ticket_rejects_foreign_order_and_logs_priority` | A7, A12 priority logging | `tests/test_customer_agent.py` |
| `test_create_ticket_rejects_disallowed_reason` | Edge: disallowed reason | `tests/test_customer_agent.py` |

*(22 tests total; exceeds minimum 10. All offline using `FakeChatModel`, fake `HelpSearch`, fake `desk`, `tmp_path` logs, and `TestClient`.)*

## 7. Risks
- **Feature 6 dependency gap:** `copilot/tickets.py` (`TicketDesk`, `detect_handover`) and `copilot/triage.py` (`triage_message`) do not exist yet. Mitigated by accepting `desk` as an injected dependency matching the Phase 2 contract and failing cleanly (not crashing) if `desk=None` when a default runtime app is invoked before Feature 6 is merged.
- **No accidental Phase 1 mutation:** Mitigated by keeping all Phase 1 files untouched and running the full `uv run pytest` suite at the end.
- **Session token leakage in logs:** Mitigated by never passing `token` or `Authorization` headers to `log_event(...)` and verifying via `test_A12_logs_include_customer_id_and_never_token`.
- **Cross-turn source/ticket leakage:** `chat_once` inspects only messages appended during the current invocation (after the new `HumanMessage`) so old sources/tickets do not bleed into later turns.
- **Cross-customer order ID format bypass:** Both `get_order` and `check_refund` / `request_refund` normalize order IDs with `normalize_order_id` before checking ownership against `customers[customer_id]["order_ids"]`.
- **G15/G16 defaults:** When `max_messages=None`, `create_app` resolves `MAX_MESSAGES_PER_10_MIN` from environment or defaults to `20`; invalid values fall back or fail clearly and never silently disable limiting. Both limiters are instance-local per `create_app` app so tests stay isolated.
