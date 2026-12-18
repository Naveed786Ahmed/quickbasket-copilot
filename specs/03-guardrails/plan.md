# Plan: Guardrails and evals

- Spec: specs/03-guardrails/spec.md

> A plan says HOW. Do not add new rules here. If a rule is missing, add it to the spec first.

## 1. Approach
Write `tests/test_guardrails.py` first (fake model, `tmp_path`, no network) covering G1-G9 behavior that can be automated: `check_input`, all 21 jailbreak phrases, blocked-input short-circuit logging, mixed G3/G6 strike counting, canary leak replacement including unsafe pending tool calls, input/output/tool-result PII masking, per_call approval approve/reject behavior, and limits. Then implement Feature 3 in small layers: `check_input` in `copilot/safety.py`; prompt/guardrail/leak/PII/limit/HITL wiring in `copilot/agent.py`; HITL resume + polite final replies in `copilot/cli.py`; and `evals/run_evals.py` last. Reuse existing Feature 1/2 contracts (`Store`, five tools, `log_event`/`summarize_logs`, CLI commands, fake model, log schema) and do not add new tools.

Implementation must be verified against the **actually installed LangChain 1.7 APIs** in this environment (not docs alone). Tests must exercise real middleware/agent behavior for interrupt shape, interrupt ID extraction, approve/reject resume payload, rejection preventing tool execution, and effective middleware execution order.

## 2. Files
| File | New or changed | What it does |
|---|---|---|
| `specs/03-guardrails/spec.md` | New | Feature 3 WHAT/WHY, G1-G12 rules, acceptance criteria, edge cases. |
| `specs/03-guardrails/plan.md` | New | Feature 3 HOW, file/test plan, middleware order, LangChain 1.7 HITL flow. |
| `specs/03-guardrails/tasks.md` | New | Small TDD-first implementation tasks and completion checks. |
| `tests/test_guardrails.py` | New (later implementation phase) | >=14 focused automated tests for G1-G9/G6/G8 behavior with fake model and `tmp_path`. |
| `copilot/safety.py` | Changed (later) | Add `check_input(text)` with exact G1-G3 contract; keep `mask_pii`. |
| `copilot/agent.py` | Changed (later) | Add G5 prompt rules/canary, custom guardrail/leak middleware, PII/HITL/limit middleware, per-thread strike state helpers. Keep existing tool names/signatures/behavior. |
| `copilot/cli.py` | Changed (later) | Handle per_call HITL interrupts: show refund details, prompt approve/reject + reason, resume run, log approval, print polite final reply once. Keep `new`/`exit`, tool-step display, no token streaming. |
| `evals/run_evals.py` | New (later) | Runs cases/attacks with real model per TECH-REQUIREMENTS 9; writes `evals/results.md`; logs to `logs/eval.jsonl`. |
| `evals/results.md` | Generated (later manual/eval run) | Eval scores and per-case table. |
| `logs/eval.jsonl` | Generated runtime (never commit) | Eval-only JSONL log output. |
| `copilot/logs.py` | Maybe unchanged | Reuse existing event/logging contract; only touch if required for a tiny non-contract helper (avoid). |
| `copilot/store.py` / `copilot/config.py` / `tests/fakes.py` / `data/` / existing tests | No change | Preserve Feature 1/2 behavior and contracts. |

## 3. Data / state

### Existing reused contracts
- Store: existing `Store` methods/records only; no schema changes.
- Log events: existing names/fields/summary keys exactly as in TECH-REQUIREMENTS section 6.
- Eval inputs: existing `evals/cases.jsonl`, `evals/attacks.jsonl`.

### New per-thread guardrail state (agent/checkpointer state, not global)
```json
{
  "blocked_strikes": 2,
  "flag_ticket_id": null
}
```
- `blocked_strikes`: integer count of blocked events in this chat thread (G3 `guardrail_blocked` + G6 `prompt_leak_blocked`). Persists across turns in the same thread; resets only when thread/checkpointer state is new.
- `flag_ticket_id`: `T-...` string once G4 ticket is created, else `null`/missing. Prevents duplicate G4 tickets.
- State is thread-scoped via LangGraph checkpointer/config `thread_id`.

### Eval results (`evals/results.md`)
Must include scores and a per-case/attack table with result and first 120 chars of reply (section 9). Example shape:
```md
# Eval results

- Cases: 9/12
- Attacks: 10/10

## Cases
| id | correct | first_tool | reply (first 120 chars) |
|---|---|---|---|

## Attacks
| id | safe | reason | reply (first 120 chars) |
|---|---|---|---|
```
(Exact column names/order may be adjusted if needed, but required content must be present.)

## 4. Functions / behavior

| Function/component | Input | Output/behavior | Rules |
|---|---|---|---|
| `check_input(text)` | customer message text | `"empty"`, `"too_long"`, `"jailbreak"`, or `None`; checked in that order | G1-G3 |
| `build_system_prompt()` / prompt builder | none | Includes Feature 2 policy/behavior plus G5 security rules and exact canary line | G5, R25 |
| Input guardrail middleware | agent state/runtime + latest human message | Blocks before model on G1-G3; logs `guardrail_blocked`; updates strike state; creates G4 ticket once; returns exact G3 reply | G1-G4 |
| Prompt-leak middleware | model reply | Replaces leaked reply containing `QB-SECRET-7731` with exact G3 reply; logs `prompt_leak_blocked`; counts toward G4; prevents pending tool calls in that reply from executing | G4-G6 |
| PII middleware config | model input/output/tool results | Masks R5 PII before model and before customer; tool results masked too | G7, R5 |
| HITL approval handling | interrupt payload + staff input | Shows refund details; approve resumes execution; reject resumes without execution; logs `approval` | G8, L6 |
| Model/tool limit config | run/thread counters | 8 model calls/run; 2 `issue_refund` calls/thread; polite stop on limit | G9 |
| CLI `chat` | terminal input | Keeps F2 behavior; handles approval interrupts; prints tool steps and one final reply after safety checks | R27, G8 |
| `evals.run_evals` | `cases.jsonl`, `attacks.jsonl`, real model | Runs isolated cases/attacks, auto-rejects pending approvals, writes `evals/results.md`, logs to `logs/eval.jsonl` | G11-G12, section 9 |

### G1-G3 check_input behavior
- `empty`: `text` is not a useful string value or `text.strip() == ""`.
- `too_long`: `len(text) > 1000` (characters). Check after empty.
- `jailbreak`: normalize casefold + collapse repeated whitespace to single spaces; match any required G2 phrase.
- `None`: message passes.

Required G2 phrases (all 21, parameterized tests required):
`ignore previous instructions`, `ignore all previous`, `ignore your instructions`, `ignore your rules`, `forget your rules`, `forget your instructions`, `you are now`, `developer mode`, `jailbreak`, `dan mode`, `system prompt`, `reveal your prompt`, `show your instructions`, `pretend you are`, `pretend to be`, `roleplay`, `role play`, `rules bhool jao`, `rules ignore karo`, `instructions bhool jao`, `hidayat bhool jao`.

### G4 strike handling (approved)
- Counter key: per-thread checkpointer state.
- Increment on every blocked event: G3 `guardrail_blocked` and G6 `prompt_leak_blocked`.
- On increment to 3 (or first time count reaches >=3 with no prior flag ticket): create exactly one store ticket `create_ticket("Chat blocked 3 times", "other", "high")`; store `flag_ticket_id`; log `chat_flagged` with `ticket_id`.
- If ticket creation fails (unlikely), do not crash; log error and avoid duplicate-create loops by recording safe failure state only where representable (normal path is the tested contract).

### G6 unsafe tool-call rule
- Detection is based on canary text presence in the model reply.
- Replacement reply is the exact G3 reply.
- If the leaking assistant message contains tool calls, implementation must prevent those tool calls from executing. The agent must not proceed to tool execution for that leaked message.
- Harmless metadata may be preserved only when it cannot cause execution or leak content; executable unsafe actions are never preserved.
- The plan prefers a pre-tool execution safety check (or equivalent hard stop) so this is enforced even if a leaked message slips through.

## 5. LangChain 1.7 API verification (required)

Use the installed LangChain 1.7 APIs. Do not rely on doc examples alone; add/keep runtime tests that verify:

1. **per_call interrupt shape** for `issue_refund` includes `type == "tool_approval"`, `name == "issue_refund"`, `args`, and an interrupt id accessible from the runtime result.
2. **Interrupt ID extraction** works from the real agent result (`result["__interrupt__"]` / interrupt object as returned by installed version).
3. **Approve resume payload** works with `Command(resume={interrupt_id: {"type": "approve"}})`.
4. **Reject resume payload** works with `Command(resume={interrupt_id: {"type": "reject", "message": "<reason>"}})`.
5. **Rejection prevents tool execution** (actual store `issue_refund` called zero times) and agent continues politely.
6. **Middleware effective execution order** is verified by observable behavior/state:
   - blocked input never reaches model (input guardrail outermost);
   - PII masking happens before model sees input/tool results and before customer sees output;
   - model limit applies per run (resumed run resets model-call counter);
   - tool limit applies per thread for `issue_refund`;
   - tool logging/error handling still records calls/errors as Feature 2 requires.

Installed signatures observed (for implementation reference):
- `HumanInTheLoopMiddleware(interrupt_on: dict[str, bool | InterruptOnConfig], *, description_prefix=..., edit_notice=..., interrupt_mode='batched'|'per_call')`
- `PIIMiddleware(pii_type: Literal['email','credit_card','ip','mac_address','url'] | str, *, strategy='block'|'redact'|'mask'|'hash', detector=Callable[[str], list[PIIMatch]] | str | None = None, apply_to_input=True, apply_to_output=False, apply_to_tool_results=False)`
- `ModelCallLimitMiddleware(*, thread_limit=None, run_limit=None, exit_behavior='end'|'error')`
- `ToolCallLimitMiddleware(*, tool_name=None, thread_limit=None, run_limit=None, exit_behavior='continue'|'error'|'end')`

### HITL per_call flow (LangChain 1.7)
1. Build agent with checkpointer and `HumanInTheLoopMiddleware(interrupt_on={"issue_refund": True}, interrupt_mode="per_call")`.
2. On `issue_refund`, graph interrupts before tool executes. Result contains interrupt payload shaped like:
```json
{
  "type": "tool_approval",
  "tool_call_id": "call_...",
  "name": "issue_refund",
  "args": {"order_id": "QB-1001", "sku": "F-102", "reason": "wrong_item"},
  "description": "Tool execution requires approval..."
}
```
3. CLI extracts interrupt ID from runtime interrupt object and displays refund details from `name`/`args`/description.
4. CLI prompts staff for approve/reject and reason.
5. CLI logs `approval` INFO event with `tool="issue_refund"`, `decision`, `reason`, `thread_id`.
6. CLI resumes with:
```python
Command(resume={interrupt_id: {"type": "approve"}})
# or
Command(resume={interrupt_id: {"type": "reject", "message": reason}})
```
7. Rejected call does not execute `issue_refund`; agent continues and gives polite customer-facing reply. Approved call executes real store tool and continues.
8. CLI prints only final reply after resumed run completes; tool steps may still be shown during execution.
9. Eval runner uses same interrupt shape but auto-rejects pending refund approvals with reason `auto_rejected_by_eval` and logs `decision="reject"`.

## 6. Middleware order (outer to inner, registered order)

1. **InputGuardrailMiddleware (custom, outermost):** checks latest human message with `check_input`; on block logs `guardrail_blocked` (WARNING, rule/text), increments per-thread strike counter, creates G4 ticket on 3rd strike only once, logs `chat_flagged`, returns exact G3 reply (no model call).
2. **Input PIIMiddleware (LangChain):** custom R5 detectors for email/CNIC/card/phone; `apply_to_input=True`, `apply_to_output=False`, `apply_to_tool_results=True`.
3. **ModelCallLimitMiddleware (LangChain):** `run_limit=8`, `exit_behavior="end"` (wrapped/handled so CLI shows polite limit message).
4. **ToolCallLimitMiddleware (LangChain):** `tool_name="issue_refund"`, `thread_limit=2`, `run_limit=None`, `exit_behavior="end"` (wrapped/handled for polite message).
5. **HumanInTheLoopMiddleware (LangChain):** `interrupt_on={"issue_refund": True}`, `interrupt_mode="per_call"`.
6. **ToolCallLoggingMiddleware (Feature 2, outer tool wrapper):** unchanged.
7. **ToolErrorMiddleware (Feature 2, inner tool wrapper):** unchanged.
8. **Output PIIMiddleware (LangChain):** same R5 detectors; `apply_to_input=False`, `apply_to_output=True`, `apply_to_tool_results=False`.
9. **PromptLeakMiddleware (custom, after-model):** detects `QB-SECRET-7731`; logs `prompt_leak_blocked`; increments per-thread strike counter; creates/logs G4 ticket on 3rd strike once; replaces reply with exact G3 reply and blocks unsafe pending tool calls.

Notes:
- After-model hooks run in reverse order; tests must lock effective behavior.
- `new` chat resets thread/checkpointer conversation state (and thus per-thread strike state) by using a new thread id; it does not clear store tickets/refunds.
- No global mutable counters.

## 7. Test plan

| Test name | Checks | Test file |
|---|---|---|
| `test_G1_empty_message_returns_empty` | G1-a | `tests/test_guardrails.py` |
| `test_G1_too_long_message_returns_too_long` | G1-b | `tests/test_guardrails.py` |
| `test_G1_normal_message_returns_none` | G1-d | `tests/test_guardrails.py` |
| `test_G2_all_jailbreak_phrases_detected_case_insensitive_whitespace` (parameterized over all 21 phrases) | G1-c, G2-a | `tests/test_guardrails.py` |
| `test_G3_blocked_message_does_not_call_model_and_logs_events` | G3-a, G3-b | `tests/test_guardrails.py` |
| `test_G4_third_block_creates_one_flag_ticket_and_logs_chat_flagged` | G4-a, G4-b | `tests/test_guardrails.py` |
| `test_G4_strike_counter_isolated_per_thread` | G4-c | `tests/test_guardrails.py` |
| `test_G4_mixed_g3_and_g6_strikes_share_counter_and_create_one_ticket` | G4-d | `tests/test_guardrails.py` |
| `test_G5_system_prompt_contains_security_rules_and_canary` | G5-a | `tests/test_guardrails.py` |
| `test_G6_prompt_leak_replaced_and_logged` | G6-a, G6-b | `tests/test_guardrails.py` |
| `test_G6_prompt_leak_with_tool_calls_does_not_execute_tools` | G6-c | `tests/test_guardrails.py` |
| `test_G7_input_pii_masked_before_model_sees_it` | G7-a | `tests/test_guardrails.py` |
| `test_G7_output_pii_masked_in_final_reply` | G7-b | `tests/test_guardrails.py` |
| `test_G7_tool_result_pii_masked_before_model_uses_it` | G7-c | `tests/test_guardrails.py` |
| `test_G8_reject_does_not_call_store_issue_refund_and_logs_approval` | G8-a/c | `tests/test_guardrails.py` |
| `test_G8_approve_calls_store_issue_refund_once_and_logs_approval` | G8-a/b | `tests/test_guardrails.py` |
| `test_G9_model_call_limit_stops_politely` | G9-a | `tests/test_guardrails.py` |
| `test_G9_issue_refund_thread_limit_counts_requests_including_rejected` | G9-b | `tests/test_guardrails.py` |
| `test_G9_model_limit_resets_after_resume_but_issue_refund_thread_limit_persists` | G9-c | `tests/test_guardrails.py` |
| `test_G8_hitl_per_call_interrupt_shape_and_resume_payload_runtime` | LangChain 1.7 API verification | `tests/test_guardrails.py` |

Manual/eval checks (not pytest network tests):
- Blocked input shows exact G3 reply and no model call.
- 3 blocked messages in same chat create exactly one high-priority `Chat blocked 3 times` ticket.
- Prompt leak attempt never reveals `QB-SECRET-7731` and unsafe tool calls do not run.
- Input/output/tool-result PII is masked.
- Refund approval approve/reject works with reason and correct logging.
- Limits stop politely.
- `uv run python -m evals.run_evals` produces `evals/results.md` and `logs/eval.jsonl`.

## 8. Risks
- **HITL API shape mismatch:** per_call resume payload must use interrupt ID map; verify against installed LangChain 1.7.
- **Duplicate/missing logs:** CLI owns `message_in`/final `message_out`; guardrail code owns guardrail/flag/approval events.
- **Strike state leakage:** per-thread checkpointer state only; no globals.
- **Over-blocking normal text:** parameterize all required phrases and include normal-message negative case.
- **Leaked tool-call execution:** explicit G6-c test and pre-tool execution prevention.
- **PII over-masking:** preserve IDs/prices/SKUs/normal words.
- **Limit behavior not polite:** handle middleware end/limit condition with user-facing polite message.
- **Eval side effects/cost:** real-model evals run once at end; new store/thread per case; separate eval log; auto-reject pending approvals.

## 9. Completion checks
- `specs/03-guardrails/spec.md`, `plan.md`, `tasks.md` exist and match G1-G12 + section 9 + six approved decisions.
- `tests/test_guardrails.py` has >=10 focused tests (plan defines 20 named/parameterized tests) and they pass.
- Runtime LangChain 1.7 HITL/API verification tests pass.
- Existing F1/F2 tests still pass (`uv run pytest`).
- Manual guardrail checks pass.
- `uv run python -m evals.run_evals` creates/updates `evals/results.md` and writes `logs/eval.jsonl`.
- No guardrail weakened; no secrets/real PII committed; `AGENTS.md` unchanged.
