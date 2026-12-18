# Plan: Support chat agent and logs

- Spec: specs/02-agent-logs/spec.md

> A plan says HOW. Do not add new rules here. If a rule is missing, add it to the spec first.

## 1. Approach
Write every acceptance test first in `tests/test_logs.py` and `tests/test_agent.py` using `tmp_path` for logs and the fake model from `tests/fakes.py`; no application implementation starts until all `L1` to `L8` and `R24` to `R29` tests exist. Implement `copilot/logs.py` before the agent because tool logging and the CLI both depend on it. Build the five tools inside `copilot/agent.py` so each agent captures its own store and log path, pass the injected model directly to LangChain 1.x `create_agent`, and use an in-memory checkpointer when none is supplied. The CLI is the only place that calls `get_model()`; `chat` prints tool steps while the run works and prints the final reply only after the run completes. Feature 2 implements only tool logging and tool-error middleware; Feature 3 will add the remaining guardrails around the documented order below.

Documented middleware order, from outer to inner:

1. Input guardrail and input PII masking (Feature 3)
2. Model-call limit per run (Feature 3)
3. Tool-call limit per chat thread (Feature 3)
4. Refund approval interruption (Feature 3)
5. Tool-call logging wrapper (Feature 2, outer): start a timer, call the inner tool handler, and write `tool_call` with masked `args`, `ok` and `ms`; a normal `ToolMessage` logs `ok` true and an error-status `ToolMessage` logs `ok` false.
6. `ToolErrorMiddleware` with `on_error` (Feature 2, inner): catch tool exceptions, write the `error` event with `where` and `error`, and return a safe apology/ticket-offer `ToolMessage` to the outer logging wrapper.
7. Output PII masking and prompt-leak check (Feature 3)

After-model hooks run in the reverse order used by LangChain; Feature 3 tests will lock the full order. Feature 2 must not insert steps 1 to 4 or step 7 into the agent. This inner/outer order is required so a failed tool call is logged as `tool_call` with `ok` false before the safe tool message returns to the model.

## 2. Files
| File | New or changed | What it does |
|---|---|---|
| `tests/test_logs.py` | New | One pytest test for every criterion in `L1-a` to `L8-b`; no model or network calls. |
| `tests/test_agent.py` | New | One pytest test for every criterion in `R24-a` to `R29-c`; uses the fake model and temporary log files. |
| `copilot/logs.py` | New | Provides `log_event(path, event, level="INFO", **fields)` and `summarize_logs(path)` with exact JSON Lines format, recursive R5 masking, truncation and exact summary keys. |
| `copilot/agent.py` | New | Provides `TOOL_NAMES`, `build_agent(model, store, checkpointer=None, log_path="logs/copilot.jsonl")`, the five tools, the system prompt from the store policies, an outer tool-call logging wrapper, and inner `ToolErrorMiddleware` for broken tools. |
| `copilot/cli.py` | New | Provides the `chat`, `logs` and `logs --last N` terminal commands. The bonus `triage` command is not implemented in Feature 2. |
| `specs/02-agent-logs/spec.md` | Changed at the end | Status changes from Draft to Done only after all Feature 2 tests pass. |

No changes are planned for `copilot/config.py`, `copilot/safety.py`, `copilot/store.py`, `tests/fakes.py`, `data/` or any Feature 1 file.

## 3. Data
Each log file line is one JSON object with the exact event fields from section 6 of the technical requirements. Example:

```json
{
  "time": "2026-12-21T14:05:09",
  "level": "INFO",
  "event": "tool_call",
  "thread_id": "3f2a...",
  "tool": "get_order",
  "args": {"order_id": "QB-1001"},
  "ok": true,
  "ms": 4
}
```

`log_event(path, event, level="INFO", **fields)` adds `time`, raises `ValueError` for any `level` other than `INFO`, `WARNING` or `ERROR` and writes no line, writes one UTF-8 JSON line, makes the parent folder if needed, hides personal data in every text field including nested dictionaries and lists with `mask_pii(text)`, omits API key fields and values, and returns the written line as a dict. `message_in` and `message_out` text is cut to at most 500 characters; `guardrail_blocked` text is cut to at most 200 characters. `message_in.chars` records the original message length before truncation.

Summary shape:

```json
{
  "messages_in": 0,
  "messages_out": 0,
  "tool_calls": 0,
  "tool_errors": 0,
  "blocked": 0,
  "refunds_approved": 0,
  "refunds_rejected": 0,
  "errors": 0
}
```

Tool results returned to the model are text, for example JSON:

```json
{
  "order_id": "QB-1001",
  "phone": "0300-*****67"
}
```

An unknown order is returned as the text `not found`. Per-agent in-memory state is limited to the checkpointer's chat messages and the tool closures' references to the supplied store and log path; there is no global mutable application data. A new chat replaces the thread ID and its conversation state; it does not replace the supplied store, so tickets and refunds remain store records owned by that store instance.

## 4. Functions
| Function | Input | Output | Rules |
|---|---|---|---|
| `log_event(path, event, level="INFO", **fields)` | file path, event name, level, any extra fields | one JSON line written and returned as a dict; raises `ValueError` for invalid level | `L1`-`L6` |
| `summarize_logs(path)` | file path | dict with exactly `messages_in`, `messages_out`, `tool_calls`, `tool_errors`, `blocked`, `refunds_approved`, `refunds_rejected`, `errors` | `L7` |
| `TOOL_NAMES` | none | exact list `["get_order", "find_products", "check_refund", "issue_refund", "create_ticket"]` | `R24` |
| `get_order(order_id: str)` | order ID in any customer form | the order text or `not found` | `R24` |
| `find_products(query: str)` | product query | at most five products as text | `R24` |
| `check_refund(order_id: str, sku: str, reason: str)` | order ID, SKU, reason | eligibility, amount and message as text | `R24` |
| `issue_refund(order_id: str, sku: str, reason: str)` | order ID, SKU, reason | refund number and amount, or error, as text | `R24` |
| `create_ticket(summary: str, category: str, priority: str, order_id: str \| None = None)` | ticket fields | ticket number or error as text | `R24` |
| `build_agent(model, store, checkpointer=None, log_path="logs/copilot.jsonl")` | injected model, store, optional checkpointer and log path | LangChain `create_agent` agent with five tools, system prompt, logging and tool-error middleware | `R24`-`R28`, `R29-a` |
| CLI `chat` | terminal input | staff chat with `new` and `exit` commands | `R26`, `R27`, `R29` |
| CLI `logs` | terminal input | readable summary | `L8` |
| CLI `logs --last N` | terminal input | readable last `N` log lines | `L8` |

The tools are created inside `build_agent`, call the same-named `Store` methods, return JSON text to the model, have clear docstrings and log every call with `tool`, masked `args`, `ok` and `ms`. On a tool exception, `ToolErrorMiddleware` with an `on_error` function returns a safe apology and ticket-offer tool message, logs an `error` event, and lets the agent continue. Actual approval and call-limit enforcement are left for Feature 3.

## 5. Screens
Staff chat screen:

```text
You: Where is order qb1001?
[tool] get_order {"order_id": "qb1001"}
[tool] done in 3ms
Copilot: Order QB-1001 was delivered on 2026-12-20.
You: exit
```

The final reply is printed only after the run completes; tool steps may be printed while the agent works. Typing `new` starts a new chat thread and prints a short confirmation. Typing `exit` stops the loop.

Log summary screen:

```text
messages_in: 4
messages_out: 4
tool_calls: 3
tool_errors: 0
blocked: 0
refunds_approved: 0
refunds_rejected: 0
errors: 0
```

Recent-log screen:

```text
2026-12-21T14:05:09 INFO message_in Where is order QB-1001?
2026-12-21T14:05:09 INFO tool_call get_order ok=true 4ms
2026-12-21T14:05:10 INFO message_out Order QB-1001 was delivered.
```

## 6. Test plan
| Test name | Checks criterion | Test file |
|---|---|---|
| `test_L1_one_json_line_per_event` | `L1-a`, `L1-b` | `tests/test_logs.py` |
| `test_L1_creates_parent_folder_and_returns_dict` | `L1-c`, `L1-d` | `tests/test_logs.py` |
| `test_L2_required_fields_present` | `L2-a`, `L2-b` | `tests/test_logs.py` |
| `test_L2_omits_thread_id_for_non_chat_event` | `L2-d` | `tests/test_logs.py` |
| `test_L2_rejects_invalid_level` | `L2-c` | `tests/test_logs.py` |
| `test_L3_event_levels_and_extra_keys` | `L3-a` to `L3-h` | `tests/test_logs.py` |
| `test_L4_masks_pii_in_nested_fields` | `L4-a`, `L4-b` | `tests/test_logs.py` |
| `test_L4_truncates_message_text` | `L4-c` | `tests/test_logs.py` |
| `test_L4_truncates_guardrail_text_to_200` | `L4-d` | `tests/test_logs.py` |
| `test_L4_never_logs_api_key` | `L4-e` | `tests/test_logs.py` |
| `test_L5_tool_call_log_contains_tool_args_ok_ms` | `L5-a`, `L5-b` | `tests/test_logs.py` |
| `test_L6_approval_log_contains_decision_and_reason` | `L6-a`, `L6-b` | `tests/test_logs.py` |
| `test_L7_summary_counts_events` | `L7-a` to `L7-f` | `tests/test_logs.py` |
| `test_L7_missing_log_returns_zero_summary` | `L7-g` | `tests/test_logs.py` |
| `test_L8_cli_logs_commands_are_readable` | `L8-a`, `L8-b` | `tests/test_logs.py` |
| `test_R24_exactly_five_tools_are_registered` | `R24-a` | `tests/test_agent.py` |
| `test_R24_tool_inputs_match_contract` | `R24-b` | `tests/test_agent.py` |
| `test_R24_tools_call_matching_store_methods` | `R24-c` to `R24-g` | `tests/test_agent.py` |
| `test_R24_tool_docstrings_are_clear` | `R24-h` | `tests/test_agent.py` |
| `test_R24_issue_refund_approval_and_limit_are_documented_only` | `R24-i` | `tests/test_agent.py` |
| `test_R25_instructions_include_policies_and_behavior` | `R25-a` to `R25-c` | `tests/test_agent.py` |
| `test_R26_same_thread_remembers_messages` | `R26-a` | `tests/test_agent.py` |
| `test_R26_different_threads_are_isolated` | `R26-b` | `tests/test_agent.py` |
| `test_R26d_two_agents_do_not_share_chats_or_store_state` | `R26-d` | `tests/test_agent.py` |
| `test_R26_cli_new_starts_new_thread` | `R26-c` | `tests/test_agent.py` |
| `test_R27_cli_shows_tool_steps_then_final_reply` | `R27-a` | `tests/test_agent.py` |
| `test_R27_cli_new_and_exit_commands` | `R27-b`, `R27-c` | `tests/test_agent.py` |
| `test_R28_tool_error_does_not_crash_chat` | `R28-a` to `R28-c`; agent-level, no terminal chat loop | `tests/test_agent.py` |
| `test_R29_build_agent_uses_injected_model` | `R29-a`, `R29-b` | `tests/test_agent.py` |
| `test_R29_cli_uses_configured_model` | `R29-c` | `tests/test_agent.py` |

## 7. Risks
- Hidden tests depend on exact names, signatures, tool inputs, event names and summary keys; do not rename or add keys.
- `log_event` must mask personal data recursively, must not log API keys, and must raise `ValueError` for invalid levels without writing a line.
- Message text and guardrail text have different truncation limits; test both.
- `summarize_logs` must count `errors` from level `ERROR` and `tool_errors` from `tool_call.ok` false; these are different counts.
- The approval event is a logging contract in Feature 2; adding the actual interrupt/resume workflow would implement Feature 3 early.
- Feature 3 guardrails, canary text, leak checks, PII middleware and call limits must stay out of Feature 2.
- Tool errors must become safe tool messages without exposing raw exception details or crashing the CLI.
- `create_agent` and middleware must be LangChain 1.x APIs only.
- The middleware order must be preserved so Feature 3 can insert its layers without reordering tool logging and error handling.
- Chat memory must be thread-scoped through the checkpointer; no global mutable state may hold chats, tickets or refunds. Two agents built with separate stores must not share conversation state or store records.
- A new chat resets only conversation state and per-chat state; it must not replace the injected store or clear store tickets and refunds.
- The CLI must show tool activity but must not stream the final reply word by word.
- Tests must use the fake model and `tmp_path`; no test needs `.env` or a network call.
