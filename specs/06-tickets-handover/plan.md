# Plan: Tickets, Handover and Staff Desk

- Spec: specs/06-tickets-handover/spec.md

> A plan says HOW. It follows the approved spec and finalized decisions without adding new rules.

## 1. Approach

Implement Feature 6 in clean, strictly additive modules following the exact contracts in `TECH-REQUIREMENTS-PHASE-2.md`:
1. **`copilot/triage.py`** (new): `TicketTriage` Pydantic schema, `apply_priority_rules(triage, text)`, and `triage_message(text, model)` using whole-word/complete-phrase matching for `R21` safety and `R22` legal words, canonical order-ID extraction (`R20`), and 120-character summary cap (`R23`).
2. **`copilot/tickets.py`** (new): `REASONS`, `STATUSES`, `MOVES`, `detect_handover(text)` (exact order: `safety` → `legal` → `asked_for_human` → `None`), SQLite-backed `TicketDesk(db_path=":memory:")`, `approve_refund_ticket(desk, store, ticket_id)`, and `reject_refund_ticket(desk, ticket_id, reason)`.
3. **`copilot/store.py`** (minimal additive change): add optional `db_path=None` to `Store(data_dir="data", today=None, db_path=None)`. When `None`, keep exact Phase 1 in-memory behavior; when provided, persist and reload refunds, `_refunded_lines`, and Phase 1 tickets in SQLite.
4. **Integration wiring (minimal backward-compatible updates):**
   - `copilot/customer_agent.py`: run caller-side triage safely when creating tickets (keeping reason defaults on failure; never losing a ticket) while keeping `_FakeDesk` compatibility.
   - `copilot/api.py`: resolve `DB_PATH` after `load_dotenv()` (default `db/quickbasket.db`), default `store` and `desk` to SQLite-backed instances when omitted (never opening DB when fakes are injected), run `detect_handover(message)` before the agent in `POST /api/chat`, log `escalated` and `ticket_created` without duplicates, and append the `T9` footer whenever a ticket is created or reused.
   - `copilot/cli.py`: add the `staff` subcommand group (`tickets`, `ticket`, `reply`, `status`, `approve`, `reject`) owning `ticket_updated` and staff-triggered `refund_paid` logging.

## 2. Files

| File | New or changed | What it does |
|---|---|---|
| `copilot/triage.py` | New | `TicketTriage`, `SAFETY_WORDS`, `LEGAL_PHRASES`, `apply_priority_rules`, `triage_message` (`X4`, `R19`–`R23`). |
| `copilot/tickets.py` | New | `REASONS`, `STATUSES`, `MOVES`, `detect_handover`, `TicketDesk`, `approve_refund_ticket`, `reject_refund_ticket` (`T1`–`T7`, `T10`, `T11`). |
| `copilot/store.py` | Changed (additive) | Optional `db_path=None` on `Store.__init__`; SQLite tables for Phase 1 `store_refunds` and `store_tickets` (`X3`, `R13`). |
| `copilot/customer_agent.py` | Changed (minimal) | Optional caller-side `triage_message` helper when creating tickets (safe fallback to reason defaults); preserves `desk.create` signature and `_FakeDesk`. |
| `copilot/api.py` | Changed (minimal) | Resolve `DB_PATH` after `load_dotenv()`; default `Store(db_path=...)` and `TicketDesk(db_path=...)`; pre-agent `detect_handover`; safe triage; `escalated` + `ticket_created` logging (no duplicates); `T9` footer (`T4`, `T6`, `T9`, `T12`). |
| `copilot/cli.py` | Changed (additive) | Adds `staff` subcommands (`tickets`, `ticket`, `reply`, `status`, `approve`, `reject`) and logs `ticket_updated` and staff-triggered `refund_paid` (`T11`, `T12`). |
| `tests/test_triage.py` | New | Unit tests for `TicketTriage`, `apply_priority_rules`, `triage_message` (`R19`–`R23`). |
| `tests/test_tickets.py` | New | Unit & integration tests (≥12) for `TicketDesk`, SQLite persistence/restart, `Store(db_path=...)`, `detect_handover`, dedup, transitions, refund approve/reject, staff CLI, API handover + `T9` footer, logging, and permission boundary (`T1`–`T13`, `X2`–`X4`). |

*(No edits to `copilot/agent.py`, `copilot/safety.py`, `copilot/logs.py`, `copilot/config.py`, `copilot/knowledge.py`, `.env`, `.env.example`, `AGENTS.md`, `TECH-REQUIREMENTS-PHASE-2.md`, or `cls`.)*

## 3. Data & SQLite Persistence

One SQLite file (`DB_PATH`, default `db/quickbasket.db`, parent dir created automatically; `:memory:` uses a single persistent `sqlite3.Connection` owned by the `TicketDesk` instance — zero global mutable state).

### 3.1 `tickets` table (`TicketDesk`)
```sql
CREATE TABLE IF NOT EXISTS tickets (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id TEXT UNIQUE NOT NULL,
    customer_id TEXT NOT NULL,
    order_id TEXT,
    category TEXT NOT NULL,
    priority TEXT NOT NULL,
    status TEXT NOT NULL,
    reason TEXT NOT NULL,
    summary TEXT NOT NULL,
    chat_summary TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    staff_reply TEXT NOT NULL DEFAULT '',
    internal_note TEXT NOT NULL DEFAULT '',
    refund_sku TEXT,
    refund_amount INTEGER,
    refund_reason TEXT
);
```
- Sequential IDs: `f"T-{seq:04d}"` derived from SQLite `AUTOINCREMENT` (or `INSERT` + `UPDATE` within one transaction) so numbering never collides after restart.
- All text fields (`summary`, `chat_summary`, `staff_reply`, `internal_note`) pass through `mask_pii()` before saving.
- `chat_summary` is truncated to `<= 500` chars after masking.
- `summary` must be 1–200 chars (rejected cleanly otherwise).
- `desk.get(ticket_id)` returns a dict with `T2` keys plus `refund` (`{"sku", "amount", "refund_reason"}` or `None`) and `sku` / `amount` / `refund_reason` convenience values as appropriate (clean consistent shape).
- `desk.for_customer(customer_id)` selects **only** `ticket_id`, `status`, `summary`, `order_id`, `staff_reply` (`T10`).
- `desk.open_tickets()` filters `status NOT IN ('resolved', 'closed')` and orders by priority rank (`urgent=0, high=1, normal=2, low=3`) then `created_at ASC, seq ASC` (`T11`).

### 3.2 `store_refunds` and `store_tickets` tables (`Store` with `db_path`)
```sql
CREATE TABLE IF NOT EXISTS store_refunds (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    refund_id TEXT UNIQUE NOT NULL,
    order_id TEXT NOT NULL,
    sku TEXT NOT NULL,
    reason TEXT NOT NULL,
    amount INTEGER NOT NULL,
    UNIQUE(order_id, sku)
);

CREATE TABLE IF NOT EXISTS store_tickets (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id TEXT UNIQUE NOT NULL,
    summary TEXT NOT NULL,
    category TEXT NOT NULL,
    priority TEXT NOT NULL,
    order_id TEXT
);
```
- When `db_path is None`: `Store` runs identically to Phase 1 (purely in memory, no SQLite connection created).
- When `db_path` is provided: creates parent directory, initializes tables, loads existing rows into `_refunds`, `_refunded_lines` (using normalized uppercase SKU), `_refund_count`, `_tickets`, `_ticket_count`.
- On `issue_refund` / `create_ticket`: writes the row in SQLite immediately inside a transaction (and updates in-memory lists/sets). `UNIQUE(order_id, sku)` provides a DB-level backstop for `R13`.
- Re-opening a new `Store(data_dir=..., today=..., db_path=same_path)` reloads persisted refunds and tickets, refuses duplicate refunds on `(order_id, sku)`, and continues numbering `RF-XXXX` / `T-XXXX` cleanly.
- If `Store` and `TicketDesk` share the same `db_path`, their table names are completely disjoint (`store_refunds`/`store_tickets` vs. `tickets`).

## 4. Modules, Functions & Finalized Rules

### 4.1 `copilot/triage.py`
| Symbol | Signature / Value | Behavior |
|---|---|---|
| `SAFETY_WORDS` | exact tuple of 19 `R21` terms | Whole-word case-insensitive regex (`(?<!\w)term(?!\w)` with `\s+` tolerance for phrases) |
| `LEGAL_PHRASES` | exact tuple of 9 `R22` terms | Complete-phrase case-insensitive word-boundary regex |
| `HUMAN_PHRASES` | exact tuple of 10 `T5` phrases | Complete-phrase case-insensitive word-boundary regex (tolerant of extra spaces) |
| `TicketTriage` | Pydantic `BaseModel` | `category`, `priority`, `language`, `order_id: str | None = None`, `summary: str`, `needs_human: bool` with exact `R16`/`R19` `Literal` types |
| `has_safety_word(text)` | `str -> bool` | Reused by `detect_handover` and `apply_priority_rules` |
| `has_legal_phrase(text)` | `str -> bool` | Reused by `detect_handover` and `apply_priority_rules` |
| `has_human_phrase(text)` | `str -> bool` | Reused by `detect_handover` |
| `apply_priority_rules(triage, text)` | `(TicketTriage, str) -> TicketTriage` | `R20` order ID fallback using regex + `normalize_order_id`; `R21` safety → `urgent` + `needs_human=True`; `R22` legal → min `high` + `needs_human=True`; `R23` summary stripped & capped at 120 chars |
| `triage_message(text, model)` | `(str, BaseChatModel) -> TicketTriage` | Calls `model.with_structured_output(TicketTriage).invoke(...)` once, then `apply_priority_rules` |

### 4.2 `copilot/tickets.py`
- `REASONS`: `{"not_found": "normal", "asked_for_human": "normal", "refund_review": "high", "safety": "urgent", "legal": "high", "chat_flagged": "high", "tool_error": "normal"}`
- `STATUSES`: `("open", "in_progress", "waiting_on_customer", "resolved", "closed")`
- `MOVES`: exact `T3` allowed-transition mapping.
- `detect_handover(text)`: checks `has_safety_word` → `"safety"`, `has_legal_phrase` → `"legal"`, `has_human_phrase` → `"asked_for_human"`, else `None`.
- `TicketDesk(db_path=":memory:")`:
  - `create(customer_id, reason, summary, category="other", priority=None, order_id=None, chat_summary="", refund=None)`:
    - Validates `reason` in `REASONS`, `summary` 1–200 chars, `category` in `TICKET_CATEGORIES` (fallback `"other"` if invalid? No — validate explicitly and return `{"ok": False, "error": ...}`), `priority` if provided must be in `TICKET_PRIORITIES`.
    - Computes final priority = max rank of `REASONS[reason]` and provided `priority` (`T6`).
    - Normalizes `order_id` if provided.
    - Checks `T7` dedup for open tickets (`status NOT IN ('resolved', 'closed')`): by `(customer_id, order_id)` when `order_id` is not `None`, else by `(customer_id, reason)`. If found, appends masked note, updates `updated_at`, returns `{"ok": True, "ticket_id", "status", "existing": True}`.
    - Otherwise inserts new ticket with sequential `T-XXXX` and returns `{"ok": True, "ticket_id", "status": "open", "existing": False}`.
  - `get(ticket_id)`: returns full `T2` dict (with `refund` dict or `None`), or `None`.
  - `for_customer(customer_id)`: returns list of dicts with only `ticket_id`, `status`, `summary`, `order_id`, `staff_reply`.
  - `open_tickets()`: returns open tickets ordered urgent→high→normal→low, then oldest first.
  - `set_status(ticket_id, status)`: checks ticket exists, validates `status in STATUSES` and `status in MOVES[current]`; updates status + `updated_at` and returns `{"ok": True}` or `{"ok": False, "error": ...}`.
  - `reply(ticket_id, text)`: finalized decision:
    - missing ticket → `{"ok": False, "error": "ticket not found"}`.
    - `closed` ticket → `{"ok": False, "error": "cannot reply to a closed ticket"}` (no status change).
    - `resolved` ticket → `{"ok": False, "error": "cannot reply to a resolved ticket"}` (no status change).
    - `open`, `in_progress`, `waiting_on_customer` → saves masked `staff_reply`, sets status to `waiting_on_customer`, updates `updated_at`, returns `{"ok": True}`.
  - `add_note(ticket_id, text)`: appends masked text (newline-separated) to `internal_note`, updates `updated_at`, returns `{"ok": True}` or `{"ok": False, "error": ...}`.
- `approve_refund_ticket(desk, store, ticket_id)`:
  - Loads ticket via `desk.get(ticket_id)`; rejects missing, non-refund (`reason != "refund_review"` or missing `refund`), or closed/resolved tickets without paying.
  - Calls `store.issue_refund(order_id, sku, refund_reason)` (re-runs all `R7`–`R14` rules).
  - If refused (`ok` is False): leaves ticket unresolved, returns `{"ok": False, "error": result["error"]}`.
  - If paid: records internal note with `refund_id`, sets status to `resolved` (valid from `open`, `in_progress`, `waiting_on_customer`), returns `{"ok": True, "refund_id": ..., "amount": ...}`.
- `reject_refund_ticket(desk, ticket_id, reason)`:
  - Loads ticket; rejects missing, non-refund, or closed/resolved tickets.
  - Saves masked rejection reason as `staff_reply`, transitions status to `resolved`, returns `{"ok": True}`.

### 4.3 Compatibility with Feature 5 (`desk` Injection & Triage)
- `desk.create(...)` keeps the **exact** Feature 5 signature (`customer_id, reason, summary, category="other", priority=None, order_id=None, chat_summary="", refund=None`).
- `_FakeDesk` in `tests/test_customer_agent.py` continues working untouched because:
  - `customer_agent.py` and `api.py` call only `desk.create(...)` and `desk.for_customer(...)`.
  - Caller-side triage helper `_safe_triage(message, model)` catches any exception (including `FakeChatModel` with empty `structured_responses`) and falls back to reason defaults so no ticket is lost and existing Feature 5 tests remain green.
  - Triage runs **only** when a ticket is actually being created (never on normal chat turns), so `model.received_messages` indexes in existing tests (e.g. `test_A6`) are untouched.

### 4.4 `copilot/api.py` Wiring
- Helper `_resolve_db_path()` called **after** `load_dotenv()`: returns `os.getenv("DB_PATH", "db/quickbasket.db").strip() or "db/quickbasket.db"`.
- When `store is None`: `Store(db_path=resolved_db_path)`.
- When `desk is None`: `TicketDesk(db_path=resolved_db_path)`.
- When fakes are passed (`store=...`, `desk=...`), `create_app` uses the injected fakes directly and never opens `db/quickbasket.db`.
- In `POST /api/chat` (after auth & G15 rate limit, before agent runs):
  1. Call `handover_reason = detect_handover(payload.message)`.
  2. If triggered: run `_safe_triage(payload.message, resolved_model)`; build safe summary (`<= 200` chars) and masked `chat_summary` (`<= 500` chars); verify `order_id` from triage actually belongs to `customer_id` before attaching it (`A3`/`A7` safety — never attach another customer's order ID to a ticket!). Call `desk.create(...)`. Log `escalated` (`reason`, `ticket_id`, `customer_id`) and, when `existing is False`, log `ticket_created` (`ticket_id`, `reason`, `priority`, `customer_id`).
  3. Run `chat_once(agent, customer_id, payload.chat_id, payload.message)` as before (catching unexpected errors with apology).
  4. Resolve effective `ticket`: prefer tool ticket from this turn if handover didn't create one, otherwise use the handover ticket.
  5. If effective `ticket` is present, append the `T9` footer if not already present:
     `\n\nTicket {ticket_id} ({status}). Our team replies within 24 hours.`
- Duplicate log prevention: `ticket_created` is logged **once** per newly created ticket (`existing is False`) — `api.py` logs for pre-agent handover, `customer_agent.py` logs for tool-created tickets (checking `result.get("existing") is not True`).

### 4.5 `copilot/cli.py` Staff Commands (`T11`, `T12`)
Add `staff` subparser with 6 subcommands (keeping `chat`, `logs`, and `rebuild-index` unchanged):
- Helper `_staff_deps()` resolves `DB_PATH` after `load_dotenv()`, instantiates `TicketDesk(db_path=db_path)` and `Store(data_dir=DEFAULT_DATA_DIR, db_path=db_path)`.
- `staff tickets`: prints open tickets (`urgent` first, then oldest first).
- `staff ticket <ticket_id>`: prints all `T2` fields (plus refund details if present).
- `staff reply <ticket_id> <text>`: calls `desk.reply(...)`; on success logs `ticket_updated` (`ticket_id`, `status="waiting_on_customer"`) to `DEFAULT_LOG_PATH`.
- `staff status <ticket_id> <status>`: calls `desk.set_status(...)`; on success logs `ticket_updated` (`ticket_id`, `status`).
- `staff approve <ticket_id>`: calls `approve_refund_ticket(desk, store, ticket_id)`; on success logs `refund_paid` (`refund_id`, `amount`, `customer_id` if known) and `ticket_updated` (`ticket_id`, `status="resolved"`). On failure prints error, pays nothing, logs nothing as paid.
- `staff reject <ticket_id> <reason>`: calls `reject_refund_ticket(desk, ticket_id, reason)`; on success logs `ticket_updated` (`ticket_id`, `status="resolved"`).

## 5. Implementation Sequence

1. **`copilot/triage.py`** (RED → GREEN): phrase matchers, `TicketTriage`, `apply_priority_rules`, `triage_message`.
2. **`copilot/store.py`** (RED → GREEN): optional `db_path=None` SQLite persistence + restart tests (`X3`, `R13`).
3. **`copilot/tickets.py`** (RED → GREEN): `REASONS`, `STATUSES`, `MOVES`, `detect_handover`, `TicketDesk`, `approve_refund_ticket`, `reject_refund_ticket` (`T1`–`T7`, `T10`, `T11`).
4. **`copilot/customer_agent.py`** (RED → GREEN): safe caller-side triage + `existing` check on `ticket_created` log.
5. **`copilot/api.py`** (RED → GREEN): `DB_PATH` resolution, default SQLite `Store`/`TicketDesk`, pre-agent `detect_handover`, `escalated` log, `T9` footer (`T4`, `T6`, `T9`, `T12`).
6. **`copilot/cli.py`** (RED → GREEN): additive `staff` commands with `ticket_updated` and staff-triggered `refund_paid` logging (`T11`, `T12`).
7. **Verification:** manual CLI + API verification, full `uv run pytest -v`, `git diff --check`, confirm Phase 1/protected files untouched.

## 6. Test Plan

| Test area | Key scenarios | File |
|---|---|---|
| Triage (`R19`–`R23`) | Structured output shape, order ID regex fallback, whole-word safety (`spark` vs `sparkling`, `dhuaan`), legal min `high` (never downgrades `urgent`), 120-char summary cap, phrase boundaries | `tests/test_triage.py` |
| Store SQLite persistence (`X3`, `R13`) | Refund persists across new `Store(db_path=...)`, duplicate refund refused after restart, `RF-0002` numbering continues, Phase 1 `db_path=None` remains isolated in memory | `tests/test_tickets.py` |
| TicketDesk core (`T1`–`T4`, `T7`, `T10`) | SQLite persistence/restart, all `T2` fields & masking, length limits, allowed/blocked `T3` transitions, `T4` default priorities, `T7` dedup with & without `order_id` (+ post-resolve new ticket), `T10` 5-field customer projection, `reply` rejected on `closed`/`resolved` and sets `waiting_on_customer` on `open`/`in_progress`/`waiting_on_customer` | `tests/test_tickets.py` |
| Handover (`T5`) | Detection order (`safety` > `legal` > `asked_for_human` > `None`), Roman Urdu phrases, case/whitespace tolerance, whole-word/complete-phrase boundaries | `tests/test_tickets.py` |
| Refund approval/rejection (`T11`) | `open_tickets` urgency+age ordering, `approve_refund_ticket` re-checks rules & resolves (and refuses/doesn't pay if already refunded), `reject_refund_ticket` saves reply & resolves, non-refund ticket rejected | `tests/test_tickets.py` |
| Triage integration & fallback (`T6`, `X4`) | Higher priority merged (`legal`+`normal`→`high`, `not_found`+`urgent`→`urgent`), triage exception still creates ticket with defaults, foreign `order_id` from triage never attached to ticket | `tests/test_tickets.py` |
| API handover + footer + logs (`T9`, `T12`, `T13`) | Pre-agent handover creates/reuses ticket, logs `escalated` + single `ticket_created`, appends `T9` footer once, no customer route/tool to approve refunds or change status, `DB_PATH` default used when uninjected | `tests/test_tickets.py` |
| Staff CLI (`T11`, `T12`) | `staff tickets`, `ticket`, `reply`, `status` (valid & invalid), `approve` (ok & refused), `reject`, logs `ticket_updated` and `refund_paid` | `tests/test_tickets.py` |
| Regression | All existing Phase 1, Phase 2 setup, Feature 04, and Feature 05 tests pass unchanged (`_FakeDesk` compatible) | Full `uv run pytest -v` |

## 7. Risks

- **Order ID leak via triage (`A3`/`A7`):** If a customer mentions another customer's order ID (`QB-1002`) in a handover message, `triage_message` extracts `QB-1002`. Mitigated by verifying `order_id` is owned by `customer_id` before attaching it to a customer ticket created via `POST /api/chat`.
- **SQLite file locking on Windows:** Mitigated by closing connections cleanly (`with conn:` context / explicit close helper on `Store` operations) and keeping `:memory:` connections scoped to a single `TicketDesk` instance.
- **Duplicate `ticket_created` logs:** Mitigated by checking `result.get("existing") is not True` before logging and assigning logging strictly to the layer performing `desk.create` (API handover, `customer_agent` tool, CLI staff commands).
- **Existing test disruption (`FakeChatModel`):** Mitigated by running triage only when creating a ticket and catching exceptions with safe fallback to reason defaults.
- **Phase 1 regression:** Mitigated by making `db_path=None` strictly opt-in in `Store` and adding `staff` as a separate subparser in `cli.py`.
