# Plan: Customer Web Chat

- Spec: specs/07-web-chat/spec.md

> Plain HTML, CSS, and JavaScript served directly by FastAPI, integrated with the real Feature 5/6 backend contracts.

## 1. Architecture

```text
Browser (web/index.html, styles.css, app.js)
    │
    │  Same-origin fetch() + Authorization: Bearer <token>
    │  (token stored in sessionStorage only)
    ▼
FastAPI (copilot/api.py:create_app)
    ├── GET  /              → web/index.html (FileResponse)
    ├── GET  /styles.css    → web/styles.css (FileResponse)
    ├── GET  /app.js        → web/app.js (FileResponse)
    ├── GET  /api/health    → {"status": "ok"}
    ├── POST /api/login     → {"token", "customer_id", "name"}
    ├── POST /api/logout    → {"ok": true}
    ├── POST /api/chat      → {"chat_id", "reply", "sources", "ticket"}
    └── GET  /api/tickets   → {"tickets": [{"ticket_id", "status", "summary", "order_id", "staff_reply"}]}
```

Why this architecture:
- Matches project rules: zero Node/Next.js build pipeline, zero extra dependencies.
- Same-origin serving eliminates cross-origin credential friction and keeps API keys/configuration strictly on the backend.
- Explicit `FileResponse` routes for `/`, `/styles.css`, and `/app.js` prevent shadowing `/api/*` routes and prevent exposing unexpected files.

## 2. Files

| File | New or changed | Responsibility |
|---|---|---|
| `copilot/api.py` | Changed (minimal additive) | Adds `GET /`, `GET /styles.css`, `GET /app.js` serving `web/` assets when present and updates `DEFAULT_MIN_SCORE` fallback from `0.6` to `0.45` (preserving `MIN_SCORE` env override); keeps all `/api/*` endpoints and `create_app()` signature untouched. |
| `web/index.html` | New | Semantic HTML5 shell for Login screen, Sidebar/Mobile drawer, Chat view, and My Tickets view with crisp inline SVG icons. |
| `web/styles.css` | New | Distinctive QuickBasket design system (warm neutral canvas, deep forest emerald accent `#145A3E`, semantic status badges, clean typography, subtle shadows/borders, full desktop/tablet/mobile responsiveness). |
| `web/app.js` | New | Vanilla JS SPA controller: `sessionStorage` auth, login/logout, 401 session expiry handling, unique `chat_id` generation, safe DOM rendering (no XSS), typing indicator, duplicate-send guard, retry on failure, `"Talk to a person"` handover, and `"My Tickets"` refresh + scoped 15s polling. |
| `tests/test_web_chat.py` | New | Offline automated tests (8 total) covering frontend serving, static assets, API compatibility, auth/logout, chat thread isolation, sources, tickets, handover, staff-reply visibility, error handling, secret-free `web/` assets, and `MIN_SCORE` default/override behavior. |
| `README.md` | Changed | Accurate project documentation covering startup, web chat URL, env vars (no secrets), login, chat, My Tickets, staff CLI replies, and pytest command. |
| `specs/07-web-chat/{spec,plan,tasks}.md` | New | Feature 7 specification, plan, and task checklist including manual browser verification steps. |

*(Untouched: `copilot/agent.py`, `customer_agent.py`, `tickets.py`, `triage.py`, `store.py`, `safety.py`, `logs.py`, `config.py`, `knowledge.py`, `cli.py`, `.env`, `.env.example`, `AGENTS.md`, `TECH-REQUIREMENTS-PHASE-2.md`, and `cls`.)*

## 3. Key Design Decisions

1. **Session & Auth:** Store only `{token, customer_id, name}` in `sessionStorage` (cleared on logout, 401 expiry, or browser tab close). Send `Authorization: Bearer <token>` on `/api/logout`, `/api/chat`, and `/api/tickets`. On any `401`, clear storage and show login view with a safe expiry message.
2. **Chat IDs & Thread Isolation:** Generate unique IDs using `crypto.randomUUID()` (with safe fallback `"chat-<timestamp>-<random>"`) per `"New chat"`. Reuse the active `chat_id` for every message in that conversation. Never reuse another customer's ID.
3. **Safe Rendering (XSS Protection):** Escape HTML strictly before formatting lightweight assistant markdown (paragraphs, `**bold**`, bullet lists, inline `` `code` ``). Render customer messages, sources, ticket summaries, order IDs, and staff replies via `textContent`.
4. **Pending / Duplicate-Send Protection:** Single `state.isSending` guard disables the Send button, `"Talk to a person"` button, and quick-prompt chips while a request is pending. Shows a subtle 3-dot typing indicator bubble. On network/server failure, restores a friendly inline error bubble with a **Retry** button.
5. **Talk to a Person (`W6`):** Calls `POST /api/chat` with `"I want to talk to a real person"` on the active `chat_id` so Feature 6's real pre-agent `detect_handover` creates or reuses (`T7`) the ticket. Never simulates tickets in JS.
6. **My Tickets & Staff Replies (`W5`):** Renders only the 5 permitted API fields (`ticket_id`, `status`, `summary`, `order_id`, `staff_reply`). Provides an explicit **Refresh** button and polls gently every 15s **only** when logged in, viewing `"My Tickets"`, and `document.visibilityState === "visible"`. Stops immediately on logout or switching back to chat.
7. **Mobile UX (`W8`):** Uses `100dvh` height so mobile keyboards/address bars do not clip the composer, a slide-over sidebar drawer (`<= 768px`) with backdrop & Escape support, single-column ticket cards, and `>= 44px` touch targets.
8. **Zero External Assets:** System UI font stack and inline SVGs mean zero external CDN requests, fast startup, and clean DevTools inspection.
9. **Calibrated `MIN_SCORE` Default (`0.60` → `0.45`):** Read-only sweep on live Pinecone (`text-embedding-3-small`, cosine) showed `0.60` retrieved only `12/20` (`60%`) help cases, whereas `0.45` retrieves `18/20` (`90%` recall, clearing the `E1` ≥17/20 target) with `7/10` handover true negatives (same rejection as `0.46`/`0.48`, higher recall). `MIN_SCORE` env override remains preserved; the 3 out-of-scope cases passing retrieval (`N03`, `N06`, `N10`) will be evaluated end-to-end in Feature 8 (`E2`).
