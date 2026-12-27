# Spec: Customer Web Chat

- Feature: 07 Customer Web Chat (Phase 2)
- Status: Checked

> A spec says WHAT and WHY. It maps W1–W8 requirements from `CLIENT-BRIEF-PHASE-2.md` to clear, testable acceptance criteria without altering Phase 1 or Features 4–6.

## 1. Goal and Scope

QuickBasket wants authenticated customers to use a clean, responsive web application served directly by the existing FastAPI backend to ask Help Center questions with cited sources, check their orders/refunds, hand over to human support, view their tickets and staff replies, start new chats, and log out safely.

**In scope:**
- Plain HTML, CSS, and JavaScript frontend under `web/`, served by FastAPI without any build pipeline or frontend framework dependencies.
- Full integration with existing Feature 5/6 FastAPI endpoints (`GET /api/health`, `POST /api/login`, `POST /api/logout`, `POST /api/chat`, `GET /api/tickets`).
- All eight customer web chat requirements (`W1`–`W8`).
- Responsive desktop, tablet, and phone layouts (mobile slide-over navigation drawer, viewport-fit chat composer, readable ticket list).
- Session token handling via `sessionStorage` and safe error/loading/retry states.
- Automated integration tests covering serving, static assets, auth, chat, sources, tickets, logout, error handling, and secret-free frontend files.
- Updated `README.md` with accurate setup, run, staff-reply, and test instructions.

**Non-goals:**
- React, Next.js, npm/Node build tooling, or extra Python dependencies.
- Staff web dashboard (Bonus).
- Streaming token-by-token replies (Bonus).
- Direct browser calls to OpenAI, Pinecone, or any external AI/vector service.
- Password signup/reset, real payments, SMS, WhatsApp, or email.
- Modifying Phase 1 behavior, Feature 4–6 business rules, Pinecone schema, `.env`, `.env.example`, `AGENTS.md`, or `TECH-REQUIREMENTS-PHASE-2.md`.

## 2. User Scenarios

1. **Login:** A customer enters their customer ID (e.g. `C-101`) and last 4 phone digits to sign in. Invalid credentials display a clear, non-technical error without revealing whether the ID exists.
2. **Ask a Help Center question:** The customer sends a message, sees a typing indicator while waiting, reads the formatted reply, and sees Help Center sources directly underneath the answer.
3. **Talk to a person:** The customer clicks `"Talk to a person"`. The app submits a handover message to the backend, creating or reusing a support ticket and displaying the ticket number and status prominently under the reply.
4. **Check My Tickets and staff reply:** Staff replies through the existing terminal staff desk (`copilot.cli staff reply`). The customer opens or refreshes `"My Tickets"` and sees their own ticket number, summary, updated status, and latest staff reply—never internal notes or other customers' tickets.
5. **New chat & logout:** The customer clicks `"New chat"` to start a fresh, isolated conversation with a new chat ID, or `"Log out"` to invalidate the backend token and clear browser session state.
6. **Mobile usage:** A customer on a phone-sized screen opens the drawer menu, chats without overflow, keeps the composer accessible, and reads ticket cards without horizontal scrolling.

## 3. Requirements & Acceptance Criteria (`W1`–`W8`)

- **W1 (Login screen):**
  - W1-a: Given the root URL `/` is opened without an active session, when rendered, then a branded login screen displays inputs for Customer ID and last 4 phone digits, a submit button with loading state, and client-side validation.
  - W1-b: Given valid credentials (e.g. `C-101` + `4567`), when submitted, then `POST /api/login` succeeds, the token is saved in `sessionStorage`, and the authenticated chat shell opens showing the customer's name and ID.
  - W1-c: Given invalid credentials or a locked account (401/429), when submitted, then a clear, safe customer-facing error message is displayed without leaking technical errors or confirming whether an ID exists.

- **W2 (Chat screen & typing indicator):**
  - W2-a: Given an authenticated customer, when viewing the chat screen, then the conversation history, message composer, and Send button are displayed.
  - W2-b: Given a message is sent, while awaiting `POST /api/chat`, then the Send button and handover button are disabled, duplicate submissions are prevented, and a visible typing indicator appears.
  - W2-c: Given the composer has focus, when pressing `Enter`, the message sends; pressing `Shift+Enter` inserts a newline.

- **W3 (Sources below answers):**
  - W3-a: Given `POST /api/chat` returns a non-empty `sources` array, when rendering the assistant message, then the sources are displayed directly underneath that specific answer (escaped safely as plain text).
  - W3-b: Given `sources` is empty, no empty sources box is shown.

- **W4 (Ticket display on handover/creation):**
  - W4-a: Given `POST /api/chat` returns a `ticket` object (`{"ticket_id", "status"}`), when rendering the assistant message, then the ticket number and status badge appear clearly underneath the answer with a quick action to open `"My Tickets"`.

- **W5 (My Tickets view):**
  - W5-a: Given an authenticated customer opens `"My Tickets"`, when `GET /api/tickets` succeeds, then only that customer's tickets are listed showing `ticket_id`, `summary`, `status`, optional `order_id`, and latest `staff_reply` (never internal notes or refund internals).
  - W5-b: Given staff saves a reply via `copilot.cli staff reply`, when the customer refreshes `"My Tickets"` (or waits for the active-view poll), then the new `staff_reply` and `waiting_on_customer` status appear.
  - W5-c: Given the customer has no tickets, a clean empty state is displayed with an action to return to chat.
  - W5-d: Polling runs only while authenticated and viewing `"My Tickets"` and stops immediately on view exit, hidden tab, or logout.

- **W6 (Talk to a person):**
  - W6-a: Given an authenticated customer clicks `"Talk to a person"`, when triggered, then the app sends a handover message via `POST /api/chat` (`asked_for_human`), disables repeated clicks while pending, displays the returned ticket ID/status, and does not fabricate ticket data client-side.

- **W7 (New chat & Log out):**
  - W7-a: Given an active conversation with messages, when clicking `"New chat"`, then a new unique `chat_id` is generated, the displayed conversation clears cleanly to the welcome state, and subsequent messages use the new `chat_id`.
  - W7-b: Given an authenticated session, when clicking `"Log out"`, then `POST /api/logout` is called, `sessionStorage` is cleared, active polling stops, state resets, and the login screen is shown.
  - W7-c: Given any protected API call returns `401` (expired/invalid token), the client clears `sessionStorage`, stops polling, and returns to the login screen with a safe message.

- **W8 (Security, backend-only communication & responsiveness):**
  - W8-a: Given all files in `web/` (`index.html`, `styles.css`, `app.js`), when inspected, then zero API keys, secrets, credentials, hardcoded tokens, or direct external AI/vector URLs exist.
  - W8-b: Given all dynamic values (assistant text, user text, sources, ticket summary, staff reply, customer name), when rendered in the DOM, then untrusted strings are safely escaped/inserted via `textContent` (preventing XSS).
  - W8-c: Given phone, tablet, and desktop viewports, the layout remains usable without horizontal overflow, with a slide-over mobile navigation drawer and comfortable touch targets.

## 4. Edge Cases & Security Constraints

- Network failures, non-JSON responses, or 5xx responses show a friendly error message and retry option—never raw stack traces.
- Message length/empty validation prevents blank sends without crashing.
- FastAPI serves `/`, `/styles.css`, and `/app.js` without shadowing `/api/*` endpoints; unknown `/api/*` paths still return JSON 404.
- `sessionStorage` is used for the session token (cleared on tab close or logout; never `localStorage`).
- No customer identity is trusted from frontend request bodies for authorization; all protected backend routes derive `customer_id` exclusively from the verified Bearer token.
- No existing Phase 1 or Feature 4–6 guardrails are weakened.

## 5. Change Log
- v1 (2026-12-27): Complete Feature 7 specification covering `W1`–`W8`.
- v2 (2026-12-27): Recorded evidence-based `MIN_SCORE` default calibration (`0.60` → `0.45`: `18/20` help cases / `90%` recall, `7/10` handover true negatives) and live manual browser verification results.
