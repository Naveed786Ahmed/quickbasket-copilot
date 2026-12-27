# QuickBasket Support Copilot & Customer Assistant

AI-powered customer support system for QuickBasket, a fictional grocery store in Karachi. The project includes two separate assistants:

- **Phase 1 Staff Support Copilot (terminal):** Helps staff look up orders/products, check refunds, create tickets, and approve or reject every refund before money moves.
- **Phase 2 Customer Assistant (web chat + FastAPI backend):** Authenticated customers chat in a responsive browser app, receive Help Center answers with cited sources, check their own orders, auto-receive eligible refunds up to Rs 1,000, escalate larger refunds or human requests as persistent SQLite tickets, and view staff replies in **My Tickets**.

## Features
- [x] Project setup (`uv`, Python 3.12, LangChain 1.x, LangGraph, OpenAI, Pinecone)
- [x] Feature 1: Store tools and privacy (`R1`–`R18`)
- [x] Feature 2: Staff support agent and JSONL logs (`R24`–`R29`, `L1`–`L8`)
- [x] Feature 3: Guardrails and evals (`G1`–`G12`)
- [x] Phase 2 Setup: OpenAI embeddings & Pinecone configuration (`P1`–`P7`)
- [x] Feature 4: Help Center knowledge base (`K1`–`K8`)
- [x] Feature 5: Customer agent and FastAPI backend (`A1`–`A12`, `G15`–`G16`)
- [x] Feature 6: Tickets, handover, triage, SQLite persistence, and staff desk (`T1`–`T13`, `X2`–`X4`, `R19`–`R23`)
- [x] Feature 7: Customer web chat (`W1`–`W8`, plain HTML/CSS/JS served by FastAPI)
- [ ] Feature 8: Phase 2 guardrail audit & eval runner

## Environment Configuration

Create a local `.env` file using the current Phase 2 settings below (never commit `.env`):

> **Note:** The checked-in `.env.example` still contains legacy Phase 1 Gemini settings (`GOOGLE_API_KEY`, `MODEL=google_genai:gemini-3.1-flash-lite`) and `MIN_SCORE=0.6`. Do not use those values unchanged — configure your local `.env` with `OPENAI_API_KEY`, an OpenAI `MODEL`, `MIN_SCORE=0.45`, and the other Phase 2 settings shown below.

```powershell
# Phase 1 & 2 model settings
OPENAI_API_KEY=<your-openai-key>
MODEL=<your-openai-model-id>
STORE_TODAY=2026-12-21
REQUESTS_PER_MINUTE=6

# Phase 2 embeddings & Pinecone Help Center index
EMBEDDING_MODEL=text-embedding-3-small
EMBEDDING_DIM=1536
PINECONE_API_KEY=<your-pinecone-key>
PINECONE_INDEX=quickbasket-help-openai
MIN_SCORE=0.45

# Phase 2 persistence, CORS, and rate limit
DB_PATH=db/quickbasket.db
FRONTEND_ORIGIN=http://localhost:3000
MAX_MESSAGES_PER_10_MIN=20
```

Install dependencies:

```powershell
uv sync
```

## How to Run the Customer Web Chat

Start the FastAPI backend (which also serves the web chat interface from `web/`):

```powershell
uv run uvicorn copilot.api:create_app --factory --reload
```

- **Customer Web Chat:** http://127.0.0.1:8000
- **Interactive API Docs:** http://127.0.0.1:8000/docs
- **Health Check:** http://127.0.0.1:8000/api/health

### Using the Web Chat
1. **Log in** with a fictional customer ID and the last 4 digits of their phone number from `data/customers.json` (for example, `C-101` with `4567`). Invalid IDs and wrong digits return the same safe error (`"Wrong customer ID or digits."`). After 5 failed attempts in 10 minutes, the ID is locked for 10 minutes (`429`).
2. **Chat & Sources:** Ask a Help Center question (e.g., *"What is the refund time limit for fresh items?"*). While waiting, a typing indicator displays and Send is disabled. Retrieved Help Center sources appear underneath the answer.
3. **Talk to a person:** Click **Talk to a person** in the top bar to trigger handover (`asked_for_human`). The ticket number and status appear below the reply, and duplicate open requests reuse the same ticket.
4. **My Tickets:** Open **My Tickets** in the sidebar to see your own tickets, statuses, and latest staff replies. Internal notes and other customers' tickets are never exposed.
5. **New chat & Log out:** Click **New chat** to start an isolated conversation with a fresh `chat_id`. Click **Log out** to invalidate the session token and clear `sessionStorage`.

## Staff Desk & Phase 1 Commands

Manage customer tickets saved in `DB_PATH` from the terminal:

```powershell
# List open tickets (urgent first, then oldest first)
uv run python -m copilot.cli staff tickets

# View full details for one ticket (including internal note & refund details)
uv run python -m copilot.cli staff ticket T-0001

# Reply to a ticket (sets status to waiting_on_customer; visible in My Tickets)
uv run python -m copilot.cli staff reply T-0001 "Your rider is on the way."

# Change ticket status (enforces allowed transitions)
uv run python -m copilot.cli staff status T-0001 in_progress

# Approve or reject a refund review ticket (re-checks all refund rules on approve)
uv run python -m copilot.cli staff approve T-0001
uv run python -m copilot.cli staff reject T-0001 "Missing photo evidence"
```

Other project commands:

```powershell
# Phase 1 staff copilot chat (mandatory in-chat staff approval for refunds)
uv run python -m copilot.cli chat

# View log summary or last N masked log lines
uv run python -m copilot.cli logs
uv run python -m copilot.cli logs --last 20

# Check model or RAG configuration
uv run python -m copilot.config
uv run python -m copilot.config rag

# Rebuild Help Center knowledge base index
uv run python -m copilot.cli rebuild-index
```

## How to Run the Tests

All automated tests run offline using fake models and temporary SQLite databases (no API keys or network required):

```powershell
uv run pytest -q
```

## Guardrails
- **Input & output safety (`G1`–`G7`):** Blocks empty, oversized, and jailbreak messages before the model; masks phone, CNIC, email, and card numbers before and after model calls; blocks canary leaks (`QB-SECRET-7731`); flags chats after 3 blocked messages.
- **Session & isolation (`A1`–`A3`, `A7`, `G14`):** Customer identity comes exclusively from the verified Bearer session token (stored only in `sessionStorage`). Foreign orders return the same message as unknown orders.
- **Limits & lockouts (`G9`, `G15`–`G17`):** Caps model calls per run (`8`), `request_refund` calls per chat (`2`), chat messages per customer (`20` / 10 min), and locks repeated failed logins (`5` / 10 min).
- **Money & data rules (`G8`, `G10`, `G13`, `G18`, `T8`):** All refund rules execute in plain Python. Phase 1 staff copilot requires HITL approval for every refund; Phase 2 customer assistant auto-pays eligible refunds up to Rs 1,000 and routes larger ones to staff review tickets. API keys stay strictly on the backend.

## Eval scores
- Phase 1: see `evals/results.md` (when run)
- Phase 2: pending Feature 8 (`evals/run_phase2.py`)

## Made by
Naveed Ahmed — SMIT BootCamp 8.0
