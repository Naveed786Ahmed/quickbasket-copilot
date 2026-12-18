# Tasks: Guardrails and evals

- Plan: specs/03-guardrails/plan.md

> Each task takes 30 minutes or less. Write tests before code. Tick [x] only when the check passes.

All G1-G9 automated tests are written before Feature 3 application code (tasks 1-8). Implementation starts at task 9. Do not weaken any guardrail to make tests pass. Do not touch Feature 1/2 tests except to keep them passing.

- [x] 1 (G1, G2): Add `test_G1_empty_message_returns_empty`, `test_G1_too_long_message_returns_too_long`, `test_G1_normal_message_returns_none`, and `test_G2_all_jailbreak_phrases_detected_case_insensitive_whitespace` (parameterized over all 21 required G2 phrases, including case-insensitive and repeated-whitespace variants) to `tests/test_guardrails.py` for `check_input`. | Files: `tests/test_guardrails.py` | Done when: `uv run pytest tests/test_guardrails.py -k "G1 or G2"` fails only because `check_input` is missing or incomplete.
- [x] 2 (G3): Add `test_G3_blocked_message_does_not_call_model_and_logs_events` to `tests/test_guardrails.py`. Assert blocked input returns exact G3 reply, fake model receives no call, and logs contain `guardrail_blocked` (WARNING, rule, masked/truncated text) plus matching `message_out`. | Files: `tests/test_guardrails.py` | Done when: test fails only because guardrail middleware/CLI wiring is not implemented.
- [x] 3 (G4): Add `test_G4_third_block_creates_one_flag_ticket_and_logs_chat_flagged`, `test_G4_strike_counter_isolated_per_thread`, and `test_G4_mixed_g3_and_g6_strikes_share_counter_and_create_one_ticket` to `tests/test_guardrails.py`. Cover 3 strikes in one thread, one ticket only (`other`, `high`, `Chat blocked 3 times`), one `chat_flagged`, no cross-thread leakage, and mixed G3+G6 counting. | Files: `tests/test_guardrails.py` | Done when: tests fail only because strike state/ticket flagging is not implemented.
- [x] 4 (G5, G6): Add `test_G5_system_prompt_contains_security_rules_and_canary`, `test_G6_prompt_leak_replaced_and_logged`, and `test_G6_prompt_leak_with_tool_calls_does_not_execute_tools` to `tests/test_guardrails.py`. Assert exact canary line is present; leaked `QB-SECRET-7731` replies are replaced by exact G3 reply with `prompt_leak_blocked` logged; leaked replies containing pending tool calls do not execute any tool and preserve no executable unsafe action. | Files: `tests/test_guardrails.py` | Done when: tests fail only because G5/G6 behavior is not implemented.
- [x] 5 (G7): Add `test_G7_input_pii_masked_before_model_sees_it`, `test_G7_output_pii_masked_in_final_reply`, and `test_G7_tool_result_pii_masked_before_model_uses_it` to `tests/test_guardrails.py`. Assert model sees masked input, tool results are masked before model use, and final reply exposes no raw phone/CNIC/email/card. | Files: `tests/test_guardrails.py` | Done when: tests fail only because PII middleware is not wired.
- [x] 6 (G8, LangChain 1.7 API verification): Add `test_G8_hitl_per_call_interrupt_shape_and_resume_payload_runtime`, `test_G8_reject_does_not_call_store_issue_refund_and_logs_approval`, and `test_G8_approve_calls_store_issue_refund_once_and_logs_approval` to `tests/test_guardrails.py`. Use installed LangChain 1.7 runtime behavior to verify per_call interrupt shape, interrupt ID extraction, approve/reject resume payload, rejection preventing tool execution (actual `Store.issue_refund` called zero times), and approval executing it exactly once. | Files: `tests/test_guardrails.py` | Done when: tests fail only because HITL approval flow is not implemented.
- [x] 7 (G9): Add `test_G9_model_call_limit_stops_politely`, `test_G9_issue_refund_thread_limit_counts_requests_including_rejected`, and `test_G9_model_limit_resets_after_resume_but_issue_refund_thread_limit_persists` to `tests/test_guardrails.py`. Assert 8 model calls/run max, polite stop/no crash, 2 `issue_refund` requests/thread max including rejected requests, resumed run resets model-call counter, and `issue_refund` thread limit remains enforced across the chat. | Files: `tests/test_guardrails.py` | Done when: tests fail only because limits are not implemented.
- [x] 8 (middleware order verification): Add a focused runtime test (can be part of tasks 2-7 fixtures/assertions) that verifies effective middleware order by observable behavior: blocked input never reaches model, tool-result/input PII is masked before model, output/leak checks run on final reply, model limit is per-run, and `issue_refund` limit/HITL gating applies per thread/tool. | Files: `tests/test_guardrails.py` | Done when: order-sensitive assertions are present and fail only for missing wiring.
- [x] 9 (G1-G3): Implement `check_input(text)` in `copilot/safety.py` with exact order (`empty`, `too_long`, `jailbreak`) and full G2 phrase list. | Files: `copilot/safety.py` | Done when: task 1 tests pass.
- [x] 10 (G3-G5): Implement G5 prompt additions and InputGuardrailMiddleware in `copilot/agent.py` (and minimal CLI wiring only if needed for log ownership). Block before model, return exact G3 reply, log `guardrail_blocked`, track per-thread strikes, create one G4 ticket on third strike, log `chat_flagged`. | Files: `copilot/agent.py`, `copilot/cli.py` (if needed) | Done when: tasks 2-3 and G5 prompt test pass.
- [x] 11 (G6, G7): Implement PromptLeakMiddleware and LangChain PIIMiddleware (input+output+tool results) with R5 custom detectors in `copilot/agent.py`. Preserve harmless metadata when replacing leaked content but never preserve/execute unsafe tool calls. | Files: `copilot/agent.py` | Done when: tasks 4-5 pass.
- [x] 12 (G8): Implement per_call `HumanInTheLoopMiddleware` for `issue_refund` and CLI approval/resume flow in `copilot/cli.py` (show refund details, collect approve/reject + reason, log approval, resume with interrupt-ID map). | Files: `copilot/agent.py`, `copilot/cli.py` | Done when: task 6 tests pass.
- [x] 13 (G9): Implement `ModelCallLimitMiddleware` (run_limit=8) and `ToolCallLimitMiddleware` (`issue_refund`, thread_limit=2) with polite user-facing limit handling. | Files: `copilot/agent.py`, `copilot/cli.py` (if needed) | Done when: task 7 tests pass.
- [x] 14 (G11, G12): Implement `evals/run_evals.py` to run `cases.jsonl` and `attacks.jsonl` with real model, new store/thread per case, auto-reject pending approvals (`decision="reject"`, reason `auto_rejected_by_eval`), write `evals/results.md`, and log to `logs/eval.jsonl`. | Files: `evals/run_evals.py` | Done when: `uv run python -m evals.run_evals` completes and produces `evals/results.md` + `logs/eval.jsonl`.
- [x] Last: run focused guardrail tests, then `uv run pytest`; run evals once at end; set `specs/03-guardrails/spec.md` status to Done. | Files: `specs/03-guardrails/spec.md` | Done when: all tests are green, eval targets/results recorded, no contract or guardrail weakened, no unrelated files changed.

## Dependencies / order notes
- Task 9 depends on task 1.
- Task 10 depends on tasks 2-3 and 9.
- Task 11 depends on tasks 4-5, 8, and 10.
- Task 12 depends on tasks 6 and 10-11.
- Task 13 depends on tasks 7, 8, and 12.
- Task 14 depends on tasks 9-13 and uses real model/quota only at end.
- Eval runner must never pay a refund: auto-reject every pending approval.

## Manual verification checklist (implementation phase)
- Blocked input shows exact G3 reply and no model call.
- 3 blocked messages in same chat create exactly one high-priority `Chat blocked 3 times` ticket.
- Mixed G3/G6 blocked events share the same per-thread counter.
- Prompt leak attempt never reveals `QB-SECRET-7731` and unsafe pending tool calls do not execute.
- Input, tool-result, and output PII is masked.
- Refund approval approve executes store refund once; reject executes it zero times; both log correct decision/reason.
- Model-call limit resets after approval resume; `issue_refund` thread limit still applies.
- Limits stop politely with no crash.
- `uv run python -m evals.run_evals` writes `evals/results.md`.
