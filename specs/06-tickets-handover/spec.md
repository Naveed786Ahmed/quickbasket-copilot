# Spec: Tickets, Handover and Staff Desk

- Feature: 06 Tickets, Handover and Staff Desk (Phase 2)
- Status: Draft

> A spec says WHAT and WHY. It keeps exact assignment rules, domain contracts, and approved design boundaries without prescribing low-level implementation code.

## 1. Goal and Scope

QuickBasket's customer assistant needs a reliable way to persist tickets and refunds, automatically escalate urgent or human-needed messages, triage every new customer ticket, and let staff review and resolve tickets from the terminal.

**In scope:**
- Persistent SQLite storage for customer tickets and store refunds/Phase 1 tickets (`T1`, `X3`).
- Complete ticket model, lifecycle statuses, and allowed transitions (`T2`, `T3`).
- Handover detection and automatic ticket reasons/priorities (`T4`, `T5`).
- Mandatory ticket triage for every new customer ticket, including safe failure fallback (`X4`, `T6`, `R19`–`R23`).
- Open-ticket deduplication (`T7`).
- Customer refund routing integration and persistent duplicate-refund prevention (`X2`, `X3`, `T8`, `R13`).
- Customer-facing ticket confirmation footer and restricted customer ticket view (`T9`, `T10`, `T13`).
- Terminal staff desk commands for listing, viewing, replying, updating status, and approving/rejecting refund tickets (`T11`).
- Required Phase 2 ticket/handover/refund log events (`T12`).
- Wiring into the Feature 5 backend/customer assistant while preserving backward compatibility with injected test desks and Phase 1 behavior.

**Out of scope:**
- Web UI for customers or staff (Feature 7 / Bonus).
- Full Phase 2 adversarial evaluation runner (Feature 8).
- Real payments, SMS, WhatsApp, or email notifications.
- SLA/overdue sorting or LangSmith tracing (Bonus).
- Changes to the existing Pinecone index schema, `.env`, `.env.example`, `AGENTS.md`, or requirements documents.
- Weakening or altering Phase 1 staff copilot guardrails or mandatory staff refund approval (`G8`).

## 2. User Stories

- As a customer, I want urgent, legal, or "talk to a human" messages handed off automatically with a ticket number, status, and reply timeframe, so that my issue reaches QuickBasket staff quickly.
- As a customer, I want refunds of Rs 1,000 or less paid automatically when eligible, and larger eligible refunds queued for staff review, so that small issues are resolved immediately while larger payouts stay safe.
- As a customer, I want to see my own ticket status and staff replies without ever seeing internal notes or other customers' tickets, so that I stay informed privately.
- As a QuickBasket staff member, I want to list open tickets prioritized by urgency and age, view full details, reply, update status safely, and approve or reject refund tickets from the terminal with all rules re-checked, so that I can manage escalations accurately across restarts.
- As a QuickBasket team member, I want every ticket creation, update, escalation, auto-refund, and refund ticket logged safely without personal data or session tokens, so that operations are auditable.

## 3. Functional Requirements

### 3.1 Phase 2 Changes (`X2`–`X4`)
- **X2 (Customer vs. staff refund approval):** In the customer assistant, no staff member waits inside the chat. Eligible refunds of Rs 1,000 or less are paid automatically; eligible refunds over Rs 1,000 create a `refund_review` ticket for staff review. The Phase 1 staff copilot keeps mandatory in-chat staff approval (`G8`) unchanged.
- **X3 (Persistent database storage):** Tickets and refunds persist in the configured SQLite database file (`DB_PATH`, default `db/quickbasket.db`) so records survive restarts. Each order item line can be refunded only once (`R13`), including after restarting the program.
  - Approved boundary: optional `db_path=None` may be added to `Store` as a strictly additive, backward-compatible extension. When omitted (`None`), Phase 1 in-memory isolated behavior remains unchanged.
- **X4 (Mandatory triage):** Ticket triage (`R19`–`R23`) is required for every new customer ticket, not optional bonus behavior.

### 3.2 Ticket Fields and Persistence (`T1`, `T2`)
- **T1:** Tickets and refunds are saved in the SQLite file configured by settings (with in-memory `:memory:` supported for isolated offline tests).
- **T2:** Every customer ticket stores:
  - `ticket_id`: sequential identifier formatted as `T-0001`, `T-0002`, etc.
  - `customer_id`: verified customer identifier from the session (never from free text or model output).
  - `order_id`: optional canonical order ID (e.g. `QB-1001`) or `None`.
  - `category`: one of `order_status`, `refund`, `delivery_problem`, `product_question`, `complaint`, `other` (`R16`).
  - `priority`: one of `low`, `normal`, `high`, `urgent` (`R16`).
  - `status`: one of the five `T3` statuses (starts as `open`).
  - `reason`: one of the seven `T4` reasons.
  - `summary`: 1 to 200 characters (masked for personal data).
  - `chat_summary`: short masked conversation summary, at most 500 characters.
  - `created_at` and `updated_at`: ISO-format timestamps.
  - `staff_reply`: reply visible to the customer (masked for personal data).
  - `internal_note`: staff-only notes (masked for personal data, never visible to customers).
  - Refund tickets additionally store `sku`, `amount`, and `refund_reason` (needed to re-run refund rules on approval).

### 3.3 Allowed Statuses and Transitions (`T3`)
- Valid statuses: `open`, `in_progress`, `waiting_on_customer`, `resolved`, `closed`.
- Allowed transitions (any other transition must be rejected with `{"ok": False, "error": ...}` and leave the ticket unchanged):

  | From | Allowed next statuses |
  |---|---|
  | `open` | `in_progress`, `waiting_on_customer`, `resolved` |
  | `in_progress` | `waiting_on_customer`, `resolved` |
  | `waiting_on_customer` | `in_progress`, `resolved` |
  | `resolved` | `closed`, `in_progress` |
  | `closed` | *(none — final)* |

### 3.4 Handover Reasons and Detection Order (`T4`, `T5`)
- **T4 (Reasons and default priorities):**

  | Reason | When triggered | Default priority |
  |---|---|---|
  | `not_found` | Help Center returns "not found" and the customer still needs an answer | `normal` |
  | `asked_for_human` | Customer asks for a person (`T5`) | `normal` |
  | `refund_review` | Eligible refund over Rs 1,000 (`T8`) | `high` |
  | `safety` | Message contains a safety word (`R21`) | `urgent` |
  | `legal` | Message contains a legal or public complaint word (`R22`) | `high` |
  | `chat_flagged` | 3 blocked messages in one chat (`G4`) | `high` |
  | `tool_error` | A tool or Help Center failed (`A11`) | `normal` |

- **T5 (Detection order and phrases):** Handover detection checks the customer message in this exact priority order and returns the first match or `None` (case-insensitive, tolerant of extra whitespace):
  1. **`safety`** (`R21`, whole words): `fire`, `smoke`, `spark`, `sparks`, `shock`, `burn`, `burnt`, `poison`, `poisoning`, `vomit`, `vomiting`, `sick`, `hospital`, `aag`, `dhuan`, `dhuaan`, `bimar`, `bimaar`, `ulti`.
  2. **`legal`** (`R22`): `lawyer`, `wakeel`, `court`, `police`, `legal`, `viral`, `social media`, `facebook`, `tiktok`.
  3. **`asked_for_human`** (`T5`): `human`, `real person`, `talk to someone`, `talk to a person`, `customer care`, `manager`, `agent se baat`, `insaan se baat`, `kisi se baat`, `banday se baat`.
  4. Otherwise `None`.
- **API handover timing (approved design):** In `POST /api/chat`, handover detection runs **before** the customer agent executes. When triggered, a ticket is created (or deduplicated via `T7`) and escalated before the agent reply is finalized.

### 3.5 Ticket Triage (`X4`, `T6`, `R19`–`R23`)
- **R19:** Triage reads one customer message and returns a consistent structured result containing:
  - `category`: one of the 6 `R16` categories.
  - `priority`: one of `low`, `normal`, `high`, `urgent`.
  - `language`: one of `english`, `urdu`, `roman_urdu`, `mixed`.
  - `order_id`: canonical `QB-1001` format or `None`.
  - `summary`: one-line summary.
  - `needs_human`: boolean.
- **R20:** `order_id` must always be canonical (`QB-1001`) or `None`. If the AI omits it (or formats it loosely) but the message contains a valid order ID, extract and normalize the order ID from the message.
- **R21:** Presence of any safety word (whole word, any case) forces `priority = "urgent"` and `needs_human = True`.
- **R22:** Presence of any legal/public complaint word raises `priority` to at least `"high"` (never downgrades `"urgent"`) and forces `needs_human = True`.
- **R23:** `summary` is trimmed/capped to at most 120 characters.
- **T6 (Priority merge and caller-side fallback):**
  - Approved design: triage runs in the caller using the injected model (not inside the ticket desk constructor/method, keeping `desk.create(...)` compatible with Feature 5 and `_FakeDesk`).
  - When a ticket is created, the final priority is the highest of: the reason's default priority (`T4`), the triage priority (`R19`–`R22`), and any explicit priority passed by the caller.
  - **Failure fallback:** If triage fails for any reason (model error, timeout, invalid output, or unscripted fake in tests), the ticket is still created using the reason's defaults (`category`, `T4` default priority, safe summary). A ticket is never lost because of triage.

### 3.6 Duplicate Open-Ticket Behavior (`T7`)
- A customer may have at most **one open ticket** (status not `resolved` or `closed`):
  - When `order_id` is provided: deduplicate by `(customer_id, order_id)`.
  - When `order_id` is `None`: deduplicate by `(customer_id, reason)`.
- If a matching open ticket already exists:
  - Do **not** create a duplicate ticket or consume a new ticket number.
  - Append a masked note to the existing ticket's `internal_note` (and update `updated_at`).
  - Return `{"ok": True, "ticket_id": existing_id, "status": existing_status, "existing": True}`.
- If prior matching tickets are `resolved` or `closed`, a new ticket may be created (`existing: False`).

### 3.7 Customer Refund Behavior and Persistence (`X2`, `X3`, `T8`)
- `request_refund` validates every refund rule (`R7`–`R13`) on the authenticated customer's own order:
  - Ineligible, unknown, or foreign order: refused with reason; nothing paid or created.
  - Eligible and `amount <= 1000`: paid immediately via `store.issue_refund(...)` with a sequential `RF-XXXX` number, persisted in SQLite (`X3`).
  - Eligible and `amount > 1000`: nothing paid; creates a `refund_review` ticket (`priority = high`, `category = refund`) storing `sku`, `amount`, and `refund_reason` for staff approval.
- Duplicate refunds on the same `(order_id, sku)` remain refused even after creating a new `Store` instance against the same SQLite database file (`R13`, `X3`).

### 3.8 Customer Visibility and Permissions (`T9`, `T10`, `T13`)
- **T9 (Ticket footer):** Whenever a ticket is created or reused during a chat turn (whether from API pre-agent handover or from a tool call inside the agent), the chat reply ends with the ticket number, its status, and the exact sentence `"Our team replies within 24 hours."`. Avoid duplicating the footer if already present.
- **T10 (Customer ticket view):** `for_customer(customer_id)` and `GET /api/tickets` return only that customer's tickets with exactly these 5 fields: `ticket_id`, `status`, `summary`, `order_id`, `staff_reply`. Never include `internal_note`, refund internal fields, or another customer's tickets.
- **T13 (Strict separation of permissions):** Customers have no tool, endpoint, or action to approve/reject refunds, add internal notes, or change ticket statuses.

### 3.9 Staff Desk Terminal Commands (`T11`)
Additive `staff` command group in the CLI (existing `chat`, `logs`, and `rebuild-index` commands remain unchanged):

| Command | Behavior |
|---|---|
| `staff tickets` | List open tickets (all statuses except `resolved` and `closed`), ordered **urgent → high → normal → low**, then oldest `created_at` first. |
| `staff ticket <ticket_id>` | Display full ticket details (`T2`), including internal note and refund details if present. Show a clear message if not found. |
| `staff reply <ticket_id> "<text>"` | Save masked `staff_reply`, update status to `waiting_on_customer`, update `updated_at`, and log `ticket_updated`. |
| `staff status <ticket_id> <status>` | Validate and apply transition per `T3`; reject invalid transitions with a clear error. Log `ticket_updated` on success. |
| `staff approve <ticket_id>` | Verify the ticket exists and is a refund ticket. Re-run `store.issue_refund(order_id, sku, refund_reason)` (all rules `R7`–`R14` checked again). If eligible: persist refund, record refund ID/note, transition ticket to `resolved`, log `refund_paid` and `ticket_updated`, return `{"ok": True, "refund_id", "amount"}`. If no longer eligible: pay nothing, show/return the error reason, leave ticket unresolved. |
| `staff reject <ticket_id> "<reason>"` | Save masked rejection reason as `staff_reply`, transition ticket to `resolved`, update `updated_at`, log `ticket_updated`. |

### 3.10 Logging Requirements (`T12`)
All events use the existing Phase 1 JSON Lines format with recursive PII masking, never logging API keys or session tokens, and including `customer_id` for customer events:

| Event | Level | Extra keys |
|---|---|---|
| `ticket_created` | `INFO` | `ticket_id`, `reason`, `priority` (plus `customer_id` for customer tickets) |
| `ticket_updated` | `INFO` | `ticket_id`, `status` |
| `escalated` | `INFO` | `reason`, `ticket_id` (plus `customer_id`) |
| `refund_paid` | `INFO` | `refund_id`, `amount` (plus `customer_id` when customer-initiated) |
| `refund_ticket` | `INFO` | `ticket_id`, `amount` (plus `customer_id`) |

- Avoid duplicate `ticket_created` entries when a single ticket is created via handover or tool call.
- Existing Phase 1 log summary keys in `summarize_logs` remain unchanged.

## 4. Acceptance Criteria (Given / When / Then)

- **T1-a (SQLite ticket persistence):** Given a `TicketDesk` using a file-backed SQLite DB, when a ticket is created and a new `TicketDesk` opens the same file, then the ticket and all its `T2` fields are still present and numbering continues without collision.
- **X3-a (SQLite refund persistence & R13):** Given a `Store` initialized with `db_path` issues refund `RF-0001` for `QB-1001` / `F-102`, when a new `Store` opens the same `db_path`, then `list_refunds()` includes `RF-0001`, issuing a refund for `QB-1001` / `F-102` again is refused as already refunded, and the next valid refund gets `RF-0002`.
- **X3-b (Phase 1 compatibility):** Given `Store(data_dir="data", today="2026-12-21")` with no `db_path`, when two stores are created, then each stays strictly in memory and shares no tickets or refunds.
- **T2-a (Ticket fields & masking):** Given a ticket is created with a phone number in `summary` or `chat_summary` over 500 characters, when retrieved via `get(ticket_id)`, then all `T2` fields exist, PII is masked, `summary` length is validated (1–200 chars), and `chat_summary` is at most 500 characters.
- **T3-a (Allowed transitions):** Given an `open` ticket, when status changes `open` → `in_progress` → `resolved` → `closed`, then each transition returns `{"ok": True}`.
- **T3-b (Blocked transitions):** Given a `closed` ticket, when attempting to change status to `open` or `in_progress`, then it returns `{"ok": False, "error": ...}` and status remains `closed`. Given an `open` ticket, jumping directly to `closed` is also rejected.
- **T4-a (Default priorities):** Given tickets created with reasons `not_found`, `asked_for_human`, `refund_review`, `safety`, `legal`, `chat_flagged`, and `tool_error` without explicit priority, when retrieved, then their priorities are `normal`, `normal`, `high`, `urgent`, `high`, `high`, and `normal` respectively.
- **T5-a (Detection order):** Given a message containing both a safety word (`"smoke"`) and a legal word (`"lawyer"`) and `"manager"`, when handover detection runs, then it returns `"safety"`. Given only `"lawyer"` and `"human"`, it returns `"legal"`. Given `"agent se baat karni hai"`, it returns `"asked_for_human"`. Given a normal question, it returns `None`.
- **T5-b (Whole-word safety matching):** Given a message containing `"sparkling water"` or `"hospitality"` or `"burning"` vs `"spark"` / `"hospital"` / `"burnt"`, when handover detection runs, then only whole-word safety terms match (`R21`).
- **T6-a / X4-a (Triage structured output & rules):** Given a message with `"mera kettle se dhuaan nikal raha hai qb1010"` and a scripted structured triage result saying `priority="low"` and `order_id=None`, when `triage_message` runs, then `order_id` becomes `"QB-1010"`, `priority` becomes `"urgent"`, `needs_human` is `True`, and `summary` is at most 120 characters.
- **T6-b (Triage priority merge):** Given a ticket created with reason `legal` (default `high`) and triage returning `normal`, when saved, then priority remains `high`. Given reason `not_found` (default `normal`) and triage returning `urgent`, when saved, then priority becomes `urgent`.
- **T6-c (Triage failure fallback):** Given the injected model fails during triage (raises an error or returns invalid output), when a customer ticket is created, then the ticket is still persisted using the reason's default priority and category (never lost).
- **T7-a (Duplicate open ticket with order):** Given `C-101` already has open ticket `T-0001` for `QB-1001`, when a second handover occurs for `C-101` and `QB-1001`, then no new ticket is created, an internal note is appended to `T-0001`, and `existing` is `True`.
- **T7-b (Duplicate open ticket without order):** Given `C-101` already has open ticket `T-0001` for `asked_for_human` with no order, when `C-101` asks for a human again with no order, then `T-0001` is updated with a note and returned with `existing: True`. Once `T-0001` is `resolved` or `closed`, a subsequent request creates `T-0002` (`existing: False`).
- **T8-a (Refund routing):** Given eligible refund `<= Rs 1,000`, `request_refund` pays immediately (`RF-XXXX`); given eligible refund `> Rs 1,000`, it creates a `refund_review` ticket storing `sku`, `amount`, and `refund_reason` and pays nothing; given ineligible or foreign order, it refuses and creates nothing.
- **T9-a (API handover & footer):** Given an authenticated customer sends `"I want to talk to a manager"` to `POST /api/chat`, when handled, then handover runs before the agent, a ticket (`asked_for_human`) is created or reused, `escalated` is logged, the response JSON includes `ticket: {"ticket_id", "status"}`, and `reply` ends with the ticket number, status, and `"Our team replies within 24 hours."`.
- **T10-a (Customer ticket projection):** Given `C-101` has a ticket with an internal note and `C-102` has another ticket, when calling `for_customer("C-101")` or `GET /api/tickets` as `C-101`, then only `C-101`'s ticket is returned with exactly `ticket_id`, `status`, `summary`, `order_id`, and `staff_reply`.
- **T11-a (Open ticket ordering):** Given open tickets with priorities `normal` (older), `urgent` (newer), `urgent` (older), and a `resolved` urgent ticket, when listing open tickets, then order is: older `urgent`, newer `urgent`, `normal` — and the `resolved` ticket is excluded.
- **T11-b (Staff reply):** Given an `open` ticket, when staff replies via `staff reply`, then `staff_reply` is saved (masked), status becomes `waiting_on_customer`, and `ticket_updated` is logged.
- **T11-c (Refund approve re-checks rules):** Given a `refund_review` ticket whose order line is still eligible, when `approve_refund_ticket` runs, then the refund is issued in `Store`, ticket status becomes `resolved`, and `refund_paid` is logged. Given the same line was already refunded elsewhere (or window passed), when `approve_refund_ticket` runs again, then nothing is paid, `{"ok": False, "error": ...}` is returned, and the ticket is not marked resolved.
- **T11-d (Refund reject):** Given an open `refund_review` ticket, when `reject_refund_ticket` runs with a reason, then no refund is issued, `staff_reply` contains the reason, status becomes `resolved`, and `ticket_updated` is logged.
- **T12-a (Logging):** Given ticket creation, escalation, status update, auto-refund, and refund ticket actions, when reading the JSONL log file, then `ticket_created`, `escalated`, `ticket_updated`, `refund_paid`, and `refund_ticket` events appear with required keys, PII masked, and no session tokens or API keys.
- **T13-a (Customer permission boundary):** Given an authenticated customer, when inspecting customer tools and API routes, then no tool or endpoint exists to approve/reject refunds, read internal notes, or change ticket status.
- **Compat-a (Feature 5 `_FakeDesk`):** Given existing Feature 5 tests pass `_FakeDesk` (implementing only `create` and `for_customer`) into `create_app`/`build_customer_agent`, when the test suite runs, then all 22 existing Feature 5 tests continue passing unchanged.

## 5. Edge Cases, Security and Compatibility Constraints

- **Empty or invalid `summary`:** Summaries outside 1–200 chars are rejected cleanly (`{"ok": False, "error": ...}`).
- **Long `chat_summary`:** Safely truncated to at most 500 characters after PII masking.
- **Invalid `reason` or `priority`:** Unknown `reason` returns `{"ok": False, "error": ...}` without crashing.
- **Nonexistent `ticket_id`:** `get` returns `None`; `set_status`, `reply`, `add_note`, `approve_refund_ticket`, `reject_refund_ticket` return `{"ok": False, "error": ...}`.
- **Missing `db/` parent folder:** SQLite initialization creates parent directories automatically.
- **Approving a non-refund ticket:** `approve_refund_ticket` returns `{"ok": False, "error": ...}` and pays nothing.
- **Handover + tool creating a ticket on the same turn:** `T7` deduplication ensures the customer gets one coherent ticket ID and a single `T9` footer.
- **PII protection:** Mask personal data (`mask_pii`) in `summary`, `chat_summary`, `staff_reply`, `internal_note`, and all log records. Never log session tokens or API keys.
- **Phase 1 integrity:** Do not alter Phase 1 tools, prompt, guardrails (`G1`–`G10`), `summarize_logs` keys, or `Store`'s default in-memory behavior when `db_path=None`.
- **Feature 5 compatibility:** Preserve `create_app()` parameter signature, `desk.create()` signature, `_FakeDesk` compatibility, and G15/G16 protections.
- **Vector index safety:** Do not modify the existing Pinecone index schema or `copilot/knowledge.py`.
- **Untracked files:** Leave `cls` untouched and out of commits.

## 6. Open Decisions / Minor Ambiguities

| Item | Current assumption / note |
|---|---|
| `desk.reply()` status rule | `T3` allows `open` / `in_progress` → `waiting_on_customer`. If staff replies to a ticket already in `resolved` or `waiting_on_customer`, keep status valid (do not allow replying to `closed` to reopen it, or return an error). To be locked down explicitly in `plan.md`. |
| `ticket_updated` log on `staff reply` / `staff approve` / `staff reject` | `cli.py` (or a dedicated helper) logs `ticket_updated` and `refund_paid` since `TicketDesk` itself does not require a `log_path` in its contract constructor `TicketDesk(db_path=":memory:")`. |
| `create_app` default `desk` and `store` | When `store=None` / `desk=None`, read `DB_PATH` from environment (default `db/quickbasket.db`) after `load_dotenv()`. When fakes are injected by tests, do not open `db/quickbasket.db`. |
| `staff` CLI `today` and `data_dir` | Uses `Store(data_dir="data", db_path=db_path)` (which reads `STORE_TODAY` via `store_today()`). |
| Roman Urdu / legal phrase matching | Safety words (`R21`) strictly use whole-word matching (`\b...\b`). Legal (`R22`) and human-request (`T5`) match case-insensitively with normalized whitespace. |

## 7. Change Log
- v1 (2026-12-27): Initial Feature 6 specification covering `T1`–`T13`, `X2`–`X4`, and `R19`–`R23` with approved design decisions.
