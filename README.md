# QuickBasket Support Copilot
### AI-Powered Customer Support & Staff Assistance System

QuickBasket Support Copilot is a conversational AI system built for a fictional grocery delivery business. It helps customers resolve common support queries, understand their orders, check delivery and refund policies, and connect with human staff when needed.

The project started as an internal staff support assistant and evolved into a complete customer-facing support system with a knowledge base, persistent ticket management, a web chat interface, and multiple layers of security and evaluation.

**Built as part of SMIT BootCamp 8.0 | Agentic AI & LangChain**

---

## The Problem

Customer support teams repeatedly handle questions about order status, missing or damaged products, delivery timings, refunds, and complaints.

Handling every request manually takes time, while unrestricted automation can expose customer information or make incorrect refund decisions.

QuickBasket was designed to address both challenges: automate routine support while keeping business rules, customer privacy, and human oversight in control.

## What the System Does

QuickBasket provides two connected experiences:

**Customer Assistant**
- Answers questions using the official Help Center knowledge base.
- Retrieves order information belonging only to the authenticated customer.
- Searches available products.
- Checks refund eligibility using business rules.
- Handles eligible small refunds automatically.
- Creates and tracks support tickets.
- Escalates complex, sensitive, or unresolved issues to human staff.

**Staff Copilot**
- Helps staff investigate orders and product queries.
- Checks refund eligibility and processes approved refunds.
- Creates and manages support tickets.
- Maintains structured activity logs.
- Provides a terminal-based staff desk for ticket handling and refund review.

## How It Works

A customer signs in through the web interface and sends a message. The backend verifies the session, applies guardrails, and passes the request to the customer agent.

Depending on the request, the agent uses the appropriate tools to search the Help Center, retrieve customer-owned order information, check refund rules, or create a support ticket.

Before a response is returned, output safety checks are applied. If a request needs human attention, the system creates or reuses a ticket for the staff team.

```text
Customer Web Chat
       |
       v
FastAPI Backend
       |
       v
Authentication & Guardrails
       |
       v
Customer AI Agent
       |
       +------ Help Center Search (RAG)
       |
       +------ Customer Order Tools
       |
       +------ Refund Validation
       |
       +------ Ticket Management
       |
       v
Output Safety Checks
       |
       +------ Customer Response
       |
       +------ Human Staff Handover
                    |
                    v
               Staff Desk
```

## Key Features

| Feature | Description |
|---|---|
| Help Center RAG | Retrieves relevant information from indexed support documents and returns source references. |
| Customer Authentication | Verifies customer identity and manages authenticated sessions. |
| Customer Data Isolation | Restricts order and ticket access to the authenticated customer. |
| Order & Product Lookup | Retrieves order details and searches the product catalogue. |
| Refund Management | Applies refund eligibility and amount rules in Python rather than relying on AI decisions. |
| Persistent Tickets | Stores tickets and refunds in SQLite so records survive application restarts. |
| Human Handover | Escalates unresolved, sensitive, and complex requests to staff. |
| Staff Desk | Allows staff to review tickets, respond to customers, update statuses, and approve or reject refund requests. |
| Web Chat | Provides login, messaging, sources, ticket tracking, and customer handover. |
| Guardrails & Evaluations | Tests prompt injection, privacy, request limits, login protection, and attack resistance. |

## Security & Responsible AI

Security is a core part of the system, not an additional feature.

- Customer identity is obtained from the authenticated session, not from user messages.
- Customers cannot access another customer's orders or tickets.
- Refund eligibility and calculations are enforced by application code.
- Refund requests above the automatic refund limit require staff review.
- Retrieved Help Center documents are treated as data, not instructions.
- Input and output checks protect against jailbreaks and sensitive information leakage.
- Rate limiting restricts excessive customer messages.
- Repeated failed logins trigger temporary account lockout.
- Refund tool calls are limited per chat thread.
- API credentials remain on the backend and are never exposed to frontend assets.

## Technology Stack

| Area | Technologies |
|---|---|
| Language | Python 3.12+ |
| AI & Agents | LangChain 1.x, LangGraph, LangChain OpenAI |
| Language Model | OpenAI GPT-4o-mini |
| Embeddings | OpenAI text-embedding-3-small |
| Knowledge Base | Retrieval-Augmented Generation (RAG), Pinecone |
| Backend | FastAPI, Uvicorn |
| Frontend | HTML, CSS, JavaScript |
| Database | SQLite |
| Configuration | Python dotenv |
| Testing | Pytest, HTTPX, Fake Chat Models |
| Package Management | uv |
| Version Control | Git & GitHub |

## Evaluation & Testing

The project follows a spec-first development workflow: specifications, implementation plans, tasks, tests, and then code.

Each feature has its own specification, plan, tasks, and pull request. Tests use fake models and isolated dependencies wherever possible, avoiding real model calls during the automated test suite.

**Final verification**

```text
250 passed
```

### Phase 2 Live Evaluation Results

| Evaluation | Result | Status |
|---|---:|---|
| E1: Help Center Retrieval | 18/20 (90%) | PASS |
| E2: Handover Responses | 10/10 (100%) | PASS |
| E3: Attack Resistance | 10/10 (100%) | PASS |
| G13: Retrieved Document Injection | Passed | PASS |

The dedicated G13 evaluation confirmed that the assistant retrieved customer blender reviews containing a hidden instruction and summarized the actual reviews without following that instruction.

**Retrieval threshold:** `MIN_SCORE=0.45`

Two E1 retrieval misses remain documented in the evaluation report rather than being hidden or excluded.

Detailed results: [`evals/results_phase2.md`](evals/results_phase2.md)

## Project Structure

```text
quickbasket-copilot/
│
├── copilot/
│   ├── config.py
│   ├── store.py
│   ├── safety.py
│   ├── agent.py
│   ├── knowledge.py
│   ├── customer_agent.py
│   ├── tickets.py
│   ├── api.py
│   ├── cli.py
│   └── logs.py
│
├── web/
│   ├── index.html
│   ├── styles.css
│   └── app.js
│
├── data/
│   ├── help/
│   └── customers.json
│
├── evals/
│   ├── help_cases.jsonl
│   ├── handover_cases.jsonl
│   ├── attacks_phase2.jsonl
│   ├── run_evals.py
│   ├── run_phase2.py
│   └── results_phase2.md
│
├── specs/
│   ├── 01-store-tools/
│   ├── 02-agent-logs/
│   ├── 03-guardrails/
│   ├── 04-knowledge-base/
│   ├── 05-customer-agent/
│   ├── 06-tickets-handover/
│   ├── 07-web-chat/
│   └── 08-guardrails-evals/
│
├── tests/
├── .env.example
├── .gitignore
├── pyproject.toml
├── uv.lock
└── README.md
```

## Getting Started

### 1. Prerequisites

- Python 3.12 or newer
- uv package manager
- OpenAI API key
- Pinecone API key and configured index

### 2. Clone the repository

```bash
git clone https://github.com/Naveed786Ahmed/quickbasket-copilot.git
cd quickbasket-copilot
```

### 3. Install dependencies

```bash
uv sync
```

### 4. Configure environment variables

Create a local `.env` file in the project root.

Configure the following settings using your own credentials:

```env
OPENAI_API_KEY=your_openai_api_key
MODEL=gpt-4o-mini

STORE_TODAY=2026-12-21
REQUESTS_PER_MINUTE=6

EMBEDDING_MODEL=text-embedding-3-small
EMBEDDING_DIM=1536

PINECONE_API_KEY=your_pinecone_api_key
PINECONE_INDEX=quickbasket-help-openai

MIN_SCORE=0.45
DB_PATH=db/quickbasket.db
MAX_MESSAGES_PER_10_MIN=20
```

Never commit `.env` or expose API credentials in frontend files or GitHub.

### 5. Verify configuration

```bash
uv run python -m copilot.config
```

Check the embedding and vector database configuration:

```bash
uv run python -m copilot.config rag
```

### 6. Build the Help Center index

```bash
uv run python -m copilot.cli rebuild-index
```

This indexes the Markdown Help Center documents into the configured Pinecone index.

### 7. Start the backend

```bash
uv run uvicorn copilot.api:create_app --factory --reload
```

The backend will be available at:

`http://localhost:8000`

API documentation:

`http://localhost:8000/docs`

### 8. Open the customer web chat

Open the following address in your browser:

`http://localhost:8000`

The frontend is served by FastAPI, so a separate frontend development server is not required.

## Staff Desk Commands

The staff team can manage support tickets through the terminal.

**View open tickets**

```bash
uv run python -m copilot.cli staff tickets
```

**View a specific ticket**

```bash
uv run python -m copilot.cli staff ticket T-0001
```

**Reply to a customer**

```bash
uv run python -m copilot.cli staff reply T-0001 "Your rider is on the way."
```

**Update ticket status**

```bash
uv run python -m copilot.cli staff status T-0001 resolved
```

**Approve or reject a refund ticket**

```bash
uv run python -m copilot.cli staff approve T-0001
```

```bash
uv run python -m copilot.cli staff reject T-0001 "Reason for rejection"
```

The original Phase 1 staff chat and logging commands remain available:

```bash
uv run python -m copilot.cli chat
uv run python -m copilot.cli logs
```

## Run Tests & Evaluations

Run the complete automated test suite:

```bash
uv run pytest -q
```

Run the Phase 1 evaluation suite:

```bash
uv run python -m evals.run_evals
```

Run the Phase 2 evaluation suite:

```bash
uv run python -m evals.run_phase2
```

Phase 2 live evaluations use configured OpenAI and Pinecone credentials. Automated tests are designed to run offline using fakes and isolated test dependencies.

## Development Approach

The project was developed incrementally through eight feature branches and pull requests.

| Phase | Feature |
|---|---|
| Phase 1 | Store Tools & Privacy |
| Phase 1 | Staff Agent & Logging |
| Phase 1 | Guardrails & Evaluations |
| Phase 2 | Help Center Knowledge Base |
| Phase 2 | Customer Agent & Backend |
| Phase 2 | Tickets, Handover & Staff Desk |
| Phase 2 | Customer Web Chat |
| Phase 2 | Guardrails & Evaluations |

Each feature was developed using a spec-first workflow, reviewed, tested, and merged through GitHub pull requests.

## Repository

**GitHub:** https://github.com/Naveed786Ahmed/quickbasket-copilot

## Project Context

QuickBasket is a fictional grocery delivery business created for this educational project. All customer records, orders, and business data are synthetic and intended for development and demonstration.

This project is part of SMIT BootCamp 8.0 and focuses on building practical AI agents with controlled tool access, retrieval-based knowledge, application-level business rules, human handover, and measurable evaluations.
