# Dellivery NDR Rescue

Production-quality delivery recovery platform foundation built for the **India AI Open — Round 2 (Forward Deployed Engineer)** challenge.

> **Current milestone:** **M5 — Dellivery NDR Rescue Operations Console** complete.  
> The backend and React + TypeScript Operations Console are fully wired against PostgreSQL, including real human takeover, AI pause, operator authorization, and live updates.

## Overview

Dellivery loses margin and brand retention when cash-on-delivery (COD) shipments fail on first delivery attempt (NDRs). Task 01 establishes a clean, reliable, privacy-safe Python backend foundation and a battle-tested asynchronous client for the Dellivery TMS API:

- FastAPI + Pydantic v2 + SQLAlchemy 2 (async) + PostgreSQL + Alembic
- Async `TMSClient` built strictly against the live documented TMS API (`https://d2fx6o52qv8n2b.cloudfront.net/`)
- Concurrency-safe sliding-window rate limiting (`30 req / 60s` per API key) + shared `Retry-After` cooldown
- Exponential backoff with jitter for transient network failures, HTTP `429`, and HTTP `5xx` (never blindly retrying permanent `4xx`)
- Durable PostgreSQL-backed idempotency ledger (`tms_operations`) with `Idempotency-Key` enforcement and lost-response recovery via `GET /v1/shipments/{awb}` state verification
- Privacy-by-design: no raw customer phone numbers, names, or street addresses stored in PostgreSQL or emitted in structured JSON logs
- Exact evaluation endpoint skeletons returning HTTP `501 Not Implemented`

## Repository Structure

```text
backend/
  app/
    api/
      health.py          # GET /health
      shipments.py       # GET /api/shipments, /{awb}, /{awb}/timeline
      eval.py            # POST /api/eval/conversations, /{id}/messages (501 skeletons)
    core/
      config.py          # Environment settings (SecretStr for API key)
      logging.py         # Structured JSON logging with automatic PII/secret redaction
      security.py        # Masking, hashing, header & LLM-payload sanitization
    db/
      database.py        # Async SQLAlchemy engine/session factory
      models/            # Shipment, NDRRecord, TMSOperation, ShipmentTimelineEvent
      repositories/      # Async data access & idempotent upserts
    integrations/
      tms/
        client.py        # Reusable async TMSClient
        rate_limiter.py  # Concurrency-safe sliding-window limiter + 429 cooldown
        retry.py         # Backoff, jitter, Retry-After parser
        exceptions.py    # Typed TMS exception hierarchy
        schemas.py       # Pydantic schemas matching the actual TMS responses
    services/
      idempotency.py     # Stable key generation & PostgreSQL operation ledger
      shipment_sync.py   # Paginated NDR ingestion & timeline sync service
    main.py              # FastAPI app factory & lifespan
  alembic/
    versions/
      0001_initial_schema.py
  tests/
    unit/                # Mocked httpx, limiter, retry, idempotency, security, API tests
    integration/         # PostgreSQL tests + opt-in live TMS sandbox tests
  Dockerfile
  alembic.ini
  pyproject.toml
  requirements.txt
  .env.example
docs/
  discovery.md           # <= 2-page discovery grounded in client brief & transcript
pilot-data/              # Preserved copy of supplied pilot data
1797841775583-dellivery_pack_v1/  # Original supplied directory (untouched)
ARCHITECTURE.md
README.md
```

## Prerequisites

- Python **3.12+** (verified locally with Python **3.13.7**)
- PostgreSQL **15+** running locally (or via Docker)
- `curl` / internet access only when running optional live TMS sandbox integration tests

## Local Setup

```bash
cd backend
python3.13 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

## Environment Configuration

Copy the template and fill in your local PostgreSQL URL and sandbox TMS API key:

```bash
cp backend/.env.example backend/.env
```

Key variables (see `backend/.env.example`):

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | Async PostgreSQL connection string (`postgresql+asyncpg://...`) |
| `TMS_BASE_URL` | Dellivery TMS base URL (`https://d2fx6o52qv8n2b.cloudfront.net`) |
| `TMS_API_KEY` | Bearer token for TMS (loaded as `SecretStr`, never logged or committed) |
| `TMS_TIMEOUT_SECONDS` | Per-request httpx timeout (default `15.0`) |
| `TMS_MAX_RETRIES` | Max retry attempts after initial try (default `4`) |
| `TMS_RATE_LIMIT_REQUESTS` | Requests per window (default `30`) |
| `TMS_RATE_LIMIT_WINDOW_SECONDS` | Window length in seconds (default `60.0`) |
| `RUN_TMS_INTEGRATION_TESTS` | Set to `true` only when you intentionally want to call the live sandbox |

> `.env` and `backend/.env` are excluded via `.gitignore`. Never commit API keys.

## Database Setup

Create the database and apply Alembic migrations:

```bash
createdb dellivery_ndr
cd backend
.venv/bin/alembic upgrade head
```

## Running the Backend

```bash
cd backend
.venv/bin/uvicorn app.main:app --reload --port 8000
```

Interactive OpenAPI docs: `http://localhost:8000/docs`

### Available Endpoints (Task 01)

| Method & Path | Status | Description |
|---|---|---|
| `GET /health` | Implemented | Service health, DB connectivity check, `tms_configured` boolean (no secrets exposed) |
| `GET /api/shipments` | Implemented | Paginated list of synced shipments (`status`, `brand`, `limit`, `offset`) |
| `GET /api/shipments/{awb}` | Implemented | Shipment detail + associated NDR records (masked PII only) |
| `GET /api/shipments/{awb}/timeline` | Implemented | Deduplicated chronological shipment timeline with `actor`, `conversation_id`, `action_id`, and `operation_id` (PII & payment URLs redacted) |
| `POST /api/eval/conversations` | Implemented | Starts persistent NDR conversation (`{"awb", "tms_api_key"}` -> `{"conversation_id", "messages"}`) |
| `POST /api/eval/conversations/{id}/messages` | Implemented | Processes customer turn and awaits all TMS write-backs (`{"text"}` -> `{"messages"}`) |
| `GET /api/ops/auth/me` | Implemented | Verifies operator token & identity (`X-Operator-Token` / `Bearer` + `X-Operator-Id`) |
| `GET /api/ops/metrics` | Implemented | Real-time PostgreSQL KPI aggregates (`rescue_rate` & `median_resolution_minutes` null when insufficient data) |
| `GET /api/ops/shipments` | Implemented | Filtered, sorted, paginated NDR queue (`search`, `status`, `reason`, `language`, `control_mode`, `attention_only`) |
| `GET /api/ops/shipments/{awb}` | Implemented | PII/URL-redacted Conversation Workspace detail (messages, actions, TMS ops, timeline) |
| `POST /api/ops/conversations/{id}/takeover` | Implemented | Exclusive human takeover (`409` on concurrent conflict or STOP opt-out); pauses AI |
| `POST /api/ops/conversations/{id}/messages` | Implemented | Sends guardrail-checked human agent message (requires controlling operator) |
| `POST /api/ops/conversations/{id}/handback` | Implemented | Hands conversation back to AI and logs `HUMAN_HANDBACK` on timeline |

## Frontend Setup (Operations Console — M5)

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. Sign in using your operator name and the `OPS_API_TOKEN` configured in `backend/.env` (stored in tab-scoped `sessionStorage` only; never hardcoded in frontend code).

To run the production TypeScript + Vite build:

```bash
cd frontend
npm run build
```

Optional local demo seed (populates 12 pilot-based NDR workflows from `pilot-data/ndr_events.jsonl` via the real `ConversationEngine`):

```bash
cd backend
.venv/bin/python scripts/seed_ops_demo.py
```

## Sandbox Setup

To provision an isolated sandbox tenant key (each key receives its own copy of the 2,000 NDR events):

```bash
curl -s -X POST https://d2fx6o52qv8n2b.cloudfront.net/v1/sandbox/tenants \
  -H "Content-Type: application/json" \
  -d '{"name": "your-tenant-name"}'
```

Store the returned `api_key` in `backend/.env` as `TMS_API_KEY=...` (do not print or commit it).

## Running Tests & Evaluation

Standard unit + PostgreSQL integration tests (does **not** consume live TMS sandbox quota):

```bash
cd backend
.venv/bin/pytest -v
```

300-conversation evaluation harness (uses `GEMINI_API_KEY` if configured, otherwise deterministic fallback):

```bash
cd backend
.venv/bin/python scripts/eval_sample_conversations.py
```

Optional live TMS sandbox verification (makes a small handful of read-only calls against your sandbox tenant):

```bash
cd backend
RUN_TMS_INTEGRATION_TESTS=true .venv/bin/pytest -v tests/integration/test_tms_sandbox_live.py
```

### Latest Verified Test Results (M5)

- **Backend pytest suite:** `.venv/bin/pytest -v` → **`111 passed, 3 skipped in 4.14s`** (3 skipped = opt-in live TMS sandbox tests; all 3 live sandbox tests incl. all 5 writes previously passed in M4 with `RUN_TMS_INTEGRATION_TESTS=true`: `111 passed in 6.24s`)
- **Frontend production build:** `cd frontend && npm run build` (`tsc --noEmit && vite build`) → **clean build in `264ms`** (`270.05 kB` JS, `30.70 kB` CSS)
- **300-case benchmark (`pilot-data/sample_conversations.jsonl`):** **`300/300 (100.00%)`**, `0` guardrail violations
- **18-case unseen paraphrased & adversarial evaluation:** **`18/18 (100.0%)`**
- **Important disclosure:** `GEMINI_API_KEY` is **not** configured in this environment, so both conversation evaluations ran in **deterministic fallback mode (`RuleBasedNLU`)**. Live Gemini (`gemini-helium`) accuracy, latency, and cost have **not** been measured yet.

## M4 — TMS Write-Back & Shipment Timeline Behavior

- **Confirmed write-backs:** `reattempt`, `address_update`, `payment_mode` (`PREPAID_PENDING`), and `rto` require explicit customer confirmation; `opt_out` (`STOP`) executes immediately with an irreversible latch on both `conversations` and `shipments`.
- **Idempotency & lost responses:** Every write uses a deterministic `Idempotency-Key`, atomic `SELECT ... FOR UPDATE` row locking, durable `IN_FLIGHT` persistence before dispatch, and `GET /v1/shipments/{awb}` state verification (fixed to match live `PREPAID_PENDING` / `payment_link` responses).
- **Auditable timeline (`0003_m4_shipment_timeline`):** Records `DELIVERY_FAILED`, `CONVERSATION_STARTED`, `CUSTOMER_MESSAGE`, `AGENT_RESPONSE`, `DELIVERY_SLOT_VALIDATED`/`REJECTED`, `ADDRESS_VALIDATED`/`PINCODE_REJECTED`, `CUSTOMER_CONFIRMED`, `TMS_WRITE_INITIATED`/`COMPLETED`/`FAILED`/`UNCERTAIN`, `PAYMENT_LINK_GENERATED`, `RTO_MARKED`, `CUSTOMER_OPTED_OUT`, `REMINDER_SENT`, `ESCALATED_TO_OPS`, `CONVERSATION_CLOSED_POLITELY`, and `HUMAN_INTERVENTION` (via repository helper) with `actor`, `conversation_id`, `action_id`, and `operation_id`.
- **Redaction:** API keys, bearer tokens, phone numbers (incl. dot/space/dash grouped), emails, street addresses (`ADDRESS_UPDATED` raw `line1`), and **payment URLs** (`payment_link`, `payment_url`, free-text `https://...`) are redacted from logs, `tms_operations`, `conversation_actions`, and `shipment_timeline_events`.

## Current Feature Status

- [x] Discovery summary (`docs/discovery.md`) grounded in pilot pack
- [x] FastAPI backend foundation & structured PII/URL-safe JSON logging
- [x] PostgreSQL models & Alembic migrations (`0001_initial_schema`, `0002_conversation_engine`, `0003_m4_shipment_timeline`, `0004_m5_human_takeover`)
- [x] Async `TMSClient` with auth, pagination, rate limiting, retries, backoff, and typed exceptions
- [x] Idempotent write engine with `Idempotency-Key`, payload fingerprinting, and lost-response state verification (verified live against TMS sandbox)
- [x] Auditable chronological shipment timeline with actor & audit FK correlation
- [x] Multilingual NDR conversation engine (EN, HI, Hinglish, TA) with deterministic state machine, confirmation guards, PII masking, and outbound policy guardrails
- [x] Live `POST /api/eval/conversations` and `POST /api/eval/conversations/{id}/messages` endpoints
- [x] 300-conversation evaluation harness & adversarial/concurrency/M4/M5 regression tests
- [x] React + TypeScript Operations Console (`frontend/`) with live metrics, filterable queue, redacted Conversation Workspace, backend-authorized human takeover, AI pause, and hand-back
- [ ] Live Gemini NLU benchmark (requires `GEMINI_API_KEY`)
- [ ] Webhook receiver + background polling scheduler (future task)

## AI Usage Disclosure

An AI coding assistant (Antigravity) was used to assist with inspecting the supplied pilot pack and TMS documentation, scaffolding the repository structure, authoring Python modules, Alembic migrations, automated tests, and documentation drafts. All live TMS API contracts were probed directly against the official sandbox before finalizing schemas, and all automated tests (unit, PostgreSQL integration, and live sandbox read checks) were executed and verified in this workspace.
