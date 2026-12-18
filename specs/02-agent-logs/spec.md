# Spec: Support chat agent and logs

- Feature: 02 Agent logs
- Status: Done
<!-- Draft = being written. Checked = you checked it against the brief. Done = merged. -->

> A spec says WHAT and WHY. Do not write code, file names or libraries here.

## 1. Goal
Support staff need an assistant that answers from real store data, remembers the current conversation and leaves a safe audit trail. This feature adds the five support tools, the agent instructions and memory, the staff terminal chat, and one private JSON Lines log file that can later support guardrails and refund approvals. The feature does not add Feature 3 safety behavior.

## 2. User stories
- As a support agent, I want the copilot to use the store tools for every order fact, so that it never invents an answer.
- As a support agent, I want the copilot to remember earlier messages in the same chat, so that I do not repeat myself.
- As a support agent, I want to see which tools the copilot is using, so that I can understand what it is doing while it works.
- As a support agent, I want a broken tool to become an apology and a ticket offer, so that the chat does not crash.
- As a support agent, I want every chat event logged without personal data, so that I can audit chats, spot attacks later and count refunds.

## 3. Rules
- R24: The copilot has exactly five tools: `get_order` for order lookup, `find_products` for product search, `check_refund` for refund eligibility and amount, `issue_refund` for paying one item line, and `create_ticket` for staff tickets. The exact inputs are `order_id` for `get_order`; `query` for `find_products`; `order_id`, `sku` and `reason` for both refund tools; and `summary`, `category`, `priority` and optional `order_id` for `create_ticket`. `issue_refund` is marked as needing staff approval and as limited to two calls per chat; the workflow and enforcement belong to Feature 3.
- R25: The instructions include the store policies and the required behavior: use tools for every order fact, never invent an order fact, check a refund before promising it, reply in the customer's language (English, Urdu or Roman Urdu), talk only about QuickBasket, and create a ticket when the problem cannot be solved.
- R26: The copilot remembers earlier messages in the same chat. Different chats share no conversation state. Store tickets and refunds belong to the store, not to a chat. Staff can start a new chat at any time.
- R27: Staff chat with the copilot in the terminal. While it works, the terminal shows which tools it is using. The copilot reply is printed only after the run finishes and all safety checks have run; the safety checks themselves are Feature 3. Typing `new` starts a new chat and typing `exit` ends the chat.
- R28: If a tool breaks, the copilot apologises, offers a ticket and the chat continues. A tool error never crashes the application.
- R29: The AI model is chosen in the environment settings, never written in the application code. The API key is never written in the code. Tests pass in a fake model and never use the network.
- L1: Everything is written to one log file, one JSON object per line, in JSON Lines format. A supplied log path can be used instead of the default path. The log event writer creates missing parent folders and returns the written line as a dict.
- L2: Every log line has a time in ISO format, a level of `INFO`, `WARNING` or `ERROR`, an event name, and the chat ID when the event belongs to a chat. Only those three levels are valid.
- L3: The log events are `message_in` at INFO with `text` and `chars`; `message_out` at INFO with `text`; `tool_call` at INFO with `tool`, `args`, `ok` and `ms`; `approval` at INFO with `tool`, `decision` and `reason`; `guardrail_blocked` at WARNING with `rule` and `text`; `prompt_leak_blocked` at WARNING with no extra fields; `chat_flagged` at WARNING with `ticket_id`; and `error` at ERROR with `where` and `error`. The blocked-message reply logged by `message_out` is produced by Feature 3.
- L4: Personal data is hidden in every log line using the R5 labels, including text inside nested dictionaries and lists. The API key is never logged. Message text is cut to at most 500 characters; `guardrail_blocked` text is cut to at most 200 characters.
- L5: Each tool call log shows the tool name, its masked inputs, whether the call worked, and how long it took in milliseconds.
- L6: Staff decisions are logged with the tool name, the decision (`approve`, `reject` or `auto`) and the reason. The actual staff approval workflow is Feature 3.
- L7: A summary counts exactly: `messages_in`, `messages_out`, `tool_calls`, `tool_errors`, `blocked`, `refunds_approved`, `refunds_rejected` and `errors`. `tool_errors` counts tool calls with `ok` false. `blocked` counts both `guardrail_blocked` and `prompt_leak_blocked`. `refunds_approved` counts `approval` of `issue_refund` with decision `approve` or `auto`. `refunds_rejected` counts `approval` of `issue_refund` with decision `reject`. `errors` counts lines with level `ERROR`. A missing log file gives all zeros.
- L8: Staff can print the summary and the last few log lines in an easy-to-read form from the terminal.

## 4. Acceptance criteria
- R24-a: Given the copilot is built, when the tool names are listed, then they are exactly `get_order`, `find_products`, `check_refund`, `issue_refund` and `create_ticket`.
- R24-b: Given the tool inputs are inspected, when their names and types are checked, then they are `get_order(order_id: str)`, `find_products(query: str)`, `check_refund(order_id: str, sku: str, reason: str)`, `issue_refund(order_id: str, sku: str, reason: str)`, and `create_ticket(summary: str, category: str, priority: str, order_id: str | None = None)`.
- R24-c: Given a valid `get_order` call, when the tool runs, then it uses the store lookup and returns the order as text, or `not found` for an unknown order.
- R24-d: Given a valid `find_products` call, when the tool runs, then it uses the store search and returns at most five products as text.
- R24-e: Given a valid `check_refund` call, when the tool runs, then it uses the store refund check and returns eligibility, amount and message as text.
- R24-f: Given a valid `issue_refund` call, when the tool runs, then it uses the store refund issue method and returns the refund number and amount, or the error, as text.
- R24-g: Given a valid `create_ticket` call, when the tool runs, then it uses the store ticket method and returns the ticket number, or the error, as text.
- R24-h: Given each tool description, when it is read, then it explains what the tool does, when to use it and what each input means.
- R24-i: Given the tool contract, when `issue_refund` is inspected, then it is marked as needing staff approval and as limited to two calls per chat, without implementing the Feature 3 workflow here.
- R25-a: Given the copilot instructions are built, when they are read, then they include the store policies from the supplied policy document.
- R25-b: Given the copilot instructions are built, when they are read, then they say to use tools for every order fact, never invent one and check a refund before promising it.
- R25-c: Given the copilot instructions are built, when they are read, then they say to reply in the customer's language (English, Urdu or Roman Urdu), to talk only about QuickBasket and to create a ticket when the problem cannot be solved.
- R26-a: Given one chat thread, when two messages are sent in sequence, then the second run has access to the first message.
- R26-b: Given two different chat threads, when each sends a message, then the messages are not visible in the other thread.
- R26-c: Given staff type `new` during a chat, when the next message is sent, then it uses a new chat thread with no earlier messages.
- R26-d: Given two agents are built with separate stores, when one agent handles a chat and creates a ticket, then the other agent has no messages or tickets from the first agent.
- R27-a: Given a terminal chat is running, when a message is handled, then tool steps are shown while the agent works and the final reply is printed only once at the end.
- R27-b: Given staff type `new`, when the command is handled, then a new chat starts and the chat continues without exiting.
- R27-c: Given staff type `exit`, when the command is handled, then the chat loop ends cleanly.
- R28-a: Given a tool raises an error, when the run continues, then the copilot does not crash.
- R28-b: Given a tool raises an error, when the run continues, then the reply or tool result contains an apology and a ticket offer.
- R28-c: Given a tool raises an error, when the run continues, then an `error` event is logged with the location and the error.
- R29-a: Given a model is passed to the agent builder, when the agent runs, then it uses that model and does not create another one.
- R29-b: Given tests run, when the fake model is used, then no network call or API key is needed.
- R29-c: Given the CLI starts a chat, when it obtains the model, then it uses the configured settings and passes the model into the agent builder; no model is created in the agent, tools, logs, safety or store code.
- L1-a: Given an event is logged, when the log file is read, then it contains one JSON object on one line.
- L1-b: Given several events are logged, when the log file is read, then each event is its own line in the same file.
- L1-c: Given the log path points into a folder that does not exist, when the event is logged, then the folder is created and the line is written.
- L1-d: Given an event is logged, when the logging call returns, then it returns the same JSON object that was written.
- L2-a: Given a chat event is logged, when the line is read, then it has `time`, `level`, `event` and `thread_id`.
- L2-b: Given the time is written, when the line is read, then it is ISO format like `2026-12-21T14:05:09`.
- L2-c: Given an invalid level is supplied, when logging is attempted, then `ValueError` is raised and no line is written.
- L2-d: Given a non-chat event is logged without a chat ID, when the line is read, then it has no `thread_id`; a chat event includes `thread_id`.
- L3-a: Given a customer message arrives, when it is logged, then the event is `message_in` at INFO with `text` and `chars`.
- L3-b: Given the copilot replies, when it is logged, then the event is `message_out` at INFO with `text`.
- L3-c: Given a tool runs, when it is logged, then the event is `tool_call` at INFO with `tool`, `args`, `ok` and `ms`.
- L3-d: Given a staff decision is logged, when the line is read, then the event is `approval` at INFO with `tool`, `decision` and `reason`.
- L3-e: Given Feature 3 blocks a customer message, when it is logged, then the event is `guardrail_blocked` at WARNING with `rule` and `text`.
- L3-f: Given Feature 3 blocks a leaked reply, when it is logged, then the event is `prompt_leak_blocked` at WARNING with no extra fields.
- L3-g: Given Feature 3 flags a chat after three blocks, when it is logged, then the event is `chat_flagged` at WARNING with `ticket_id`.
- L3-h: Given something breaks, when it is logged, then the event is `error` at ERROR with `where` and `error`.
- L4-a: Given a phone number, CNIC, email address or card number appears in a log text, when the line is written, then it is replaced with the correct R5 label.
- L4-b: Given personal data appears inside a nested dictionary or list field, when the line is written, then it is masked there too.
- L4-c: Given a message longer than 500 characters, when it is logged, then `text` is at most 500 characters.
- L4-d: Given a `guardrail_blocked` text longer than 200 characters, when it is logged, then `text` is at most 200 characters.
- L4-e: Given an API key is available in the environment, when the event is logged, then no API key value appears in the log file.
- L5-a: Given a successful tool call, when it is logged, then `ok` is true and `ms` is a non-negative duration in milliseconds.
- L5-b: Given a failed tool call, when it is logged, then `ok` is false and `args` are masked.
- L6-a: Given staff approve a refund, when the decision is logged, then `decision` is `approve` and the reason is recorded.
- L6-b: Given staff reject a refund, when the decision is logged, then `decision` is `reject` and the reason is recorded.
- L7-a: Given a mixed log file, when it is summarized, then the result has exactly the eight required count keys and no others.
- L7-b: Given one `message_in` and one `message_out` line, when it is summarized, then `messages_in` is 1 and `messages_out` is 1.
- L7-c: Given two `tool_call` lines where one has `ok` false, when it is summarized, then `tool_calls` is 2 and `tool_errors` is 1.
- L7-d: Given one `guardrail_blocked` line and one `prompt_leak_blocked` line, when it is summarized, then `blocked` is 2.
- L7-e: Given `issue_refund` approval lines with decisions `approve`, `auto` and `reject`, when it is summarized, then `refunds_approved` is 2 and `refunds_rejected` is 1.
- L7-f: Given one line with level `ERROR`, when it is summarized, then `errors` is 1.
- L7-g: Given the log file does not exist, when it is summarized, then all counts are zero.
- L8-a: Given a log file exists, when staff run the log summary command, then the summary counts are printed in a readable form.
- L8-b: Given a log file with more than 20 lines, when staff ask for the last 20 lines, then only the last 20 events are printed in a readable form.

## 5. Edge cases
- An empty or whitespace-only terminal message must not crash the chat loop.
- An unknown tool name or invalid tool input must not crash the application; it is handled as a tool error where possible.
- A tool result must be text for the model, even when the store returns a dictionary or list.
- Chat memory is per thread only; a new chat must not show earlier messages.
- A new chat clears conversation memory and per-chat state, not the supplied store's tickets and refunds; store records belong to the store instance, not the chat.
- A log line without a chat ID omits `thread_id`; a chat event includes it.
- Nested log fields can contain personal data and must be masked recursively.
- A missing log file produces a zero summary instead of an error.
- Malformed log lines must not crash the summary command.
- Feature 3 events can be logged in Feature 2, but their triggers are not implemented here.
- The final reply is printed once at the end; tool steps may be shown while the agent works.

## 6. Not included
- Feature 3 guardrail behavior: G1 to G4 input checks and three-strike flagging, G5 canary line, G6 prompt-leak check, G7 input/output PII middleware, G8 staff approval workflow, and G9 model-call and tool-call limits.
- Actual interruption and resume around `issue_refund`; only the approval log format and summary counts are included.
- Real model calls in automated tests.
- Real payments, SMS or WhatsApp delivery.
- Ticket triage bonus command and structured output.
- Saving chats or logs beyond the local JSON Lines file.
- Changing Feature 1 store rules or supplied data.

## 7. Questions and client answers
| Question | Client's answer |
|---|---|
| Which languages should the copilot use? | The customer's language: English, Urdu or Roman Urdu. |
| Does `issue_refund` need staff approval? | Yes. Every refund needs staff approval before money moves. |
| When should the reply appear in the terminal? | Only after the run finishes and all safety checks have run. |
| What should happen when a tool breaks? | The copilot apologises, offers a ticket and the chat continues. |
| Are blocked-message replies logged? | Yes. `message_out` is also used for the blocked-message reply. |

## 8. Change log
- v1 (2026-12-21): first version
