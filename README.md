# Dellivery NDR Rescue

Production-grade multilingual delivery recovery platform built for the **India AI Open — Round 2 (Forward Deployed Engineer)** challenge.

> **Current milestone:** **M6 — Safety, Compliance & Final Submission Hardening** complete (awaiting review before commit/push).
> All milestones **M1–M6** are implemented and verified locally against PostgreSQL 15 and the official Dellivery TMS sandbox.

## Overview

Dellivery loses margin and brand retention when cash-on-delivery (COD) shipments fail on their first delivery attempt (NDRs). **Dellivery NDR Rescue** combines:

- **Resilient TMS Integration (M1 & M4):** Async `TMSClient` built strictly against the documented TMS API (`https://d2fx6o52qv8n2b.cloudfront.net/`), with concurrency-safe `30 req/60s` sliding-window rate limiting, shared HTTP `429 Retry-After` cooldown, exponential backoff with jitter, deterministic `Idempotency-Key` headers, PostgreSQL operation ledger (`tms_operations`), and lost-response recovery via `GET /v1/shipments/{awb}`.
- **Multilingual NDR Conversation Agent (M2–M3):** Persistent deterministic state machine supporting **English, Hindi, Hinglish, and Tamil** across all five NDR workflows (`reattempt`, `address_update`, `prepaid`, `rto`, `opt_out`), with IST date rules (today..+3 days, excluding Sundays), TMS pincode serviceability validation, explicit confirmation before writes, single-reminder escalation, irreversible `STOP` latch, outbound policy guardrails, and privacy-safe `GeminiNLUClient` (`store=False`) with deterministic fallback.
- **Auditable Shipment Timeline (M4):** Chronological, deduplicated timeline correlating every customer message, AI reply, human intervention, confirmation, TMS write lifecycle event, payment link generation, RTO, and opt-out with `actor`, `conversation_id`, `action_id`, and `operation_id`.
- **Operations Console (M5):** React + TypeScript + Vite + Tailwind v4 SaaS dashboard with real-time PostgreSQL KPIs, filtered/sorted/paginated shipment queue, PII/URL-redacted Conversation Workspace, and backend-authorized exclusive human takeover (with AI & reminder pause, `409` conflict handling, and `STOP` override).
- **Safety, Compliance & Hardening (M6):** Expanded PII/secret/UPI/multiline-address redaction, multilingual opt-out and unconditional fee-waiver promise guardrails, Gemini output validation & `"never ordered"` safety override, HTTP security headers, `413` body-size limit, `429` API rate limiting, `GET /ready` readiness probe, sanitized `500` handler, non-root Docker builds, and free-tier deployment blueprints.

## Honest Feature Status (M1–M6)

| Milestone | Status | Notes |
|---|---|---|
| **M1 — Foundation & TMS Client** | Complete | FastAPI, async SQLAlchemy 2, PostgreSQL, Alembic, rate limiter, retries, typed errors, `docs/discovery.md`. |
| **M2–M3 — Multilingual Agent & Eval API** | Complete (Fallback Verified) | EN/HI/Hinglish/TA, state machine, guardrails, exact eval endpoints. **Live Gemini untested** (`GEMINI_API_KEY` not configured). |
| **M4 — TMS Write-Back & Timeline** | Complete (Live Sandbox Verified) | All 5 write endpoints verified on synthetic `POST /v1/sandbox/ndr` records; `0003_m4_shipment_timeline`. |
| **M5 — Operations Console** | Complete | React + TS UI, live metrics/queue/workspace, human takeover/AI pause/hand-back, `0004_m5_human_takeover`. |
| **M6 — Safety & Submission Hardening** | Complete (Local) | Expanded PII/UPI/API-key/multiline masking, unconditional promise guardrails, API middleware, `/ready`, Docker/Render/Vercel configs, expanded eval harness. **Not publicly deployed yet.** |

## Repository Structure

```text
backend/
  app/
    api/
      health.py          # GET /health, GET /ready (503 when DB unavailable)
      shipments.py       # GET /api/shipments, /{awb}, /{awb}/timeline
      eval.py            # POST /api/eval/conversations, /{id}/messages (exact contracts)
      ops.py             # /api/ops/* (auth, metrics, queue, workspace, human takeover)
    agent/
      states.py          # Deterministic conversation states & allowed transitions
      validators.py      # IST date/slot rules, local address & pincode parser
      guardrails.py      # Multilingual promise & premature-success guardrails
      templates.py       # EN/HI/Hinglish/TA deterministic response templates
      llm.py             # PII-masked GeminiNLUClient (store=False) + RuleBasedNLU fallback
    core/
      config.py          # pydantic-settings config (SecretStr for secrets)
      auth.py            # Constant-time OPS_API_TOKEN check (fails closed)
      middleware.py      # Security headers, 64 KB body limit (413), IP rate limit (429)
      logging.py         # Single-line JSON logs with PII/URL/secret redaction
      security.py        # Phones, emails, UPI IDs/links, URLs, API keys, addresses, HMAC hash
    db/
      database.py        # Async SQLAlchemy engine/session factory
      models/            # 9 tables across migrations 0001–0004
      repositories/      # Parameterized async repositories & idempotent upserts
    integrations/tms/    # TMSClient, rate limiter, retry/backoff, schemas, exceptions
    services/            # conversation_engine, idempotency, shipment_sync, credential_vault
    main.py              # FastAPI app factory, lifespan, sanitized 500 handler
  alembic/versions/      # 0001_initial_schema .. 0004_m5_human_takeover
  scripts/
    eval_sample_conversations.py  # 300-case benchmark (pilot-data/sample_conversations.jsonl)
    eval_adversarial.py           # 18 core + 14 unseen M6 adversarial/safety cases
    seed_ops_demo.py              # Seeds 12 synthetic demo workflows for Operations Console
  tests/
    unit/                # Mocked httpx, limiter, retry, agent, adversarial, M6 security
    integration/         # PostgreSQL, concurrency, M4 timeline, M5 ops, opt-in live TMS
  Dockerfile             # Non-root python:3.12-slim with HEALTHCHECK
  .env.example           # Placeholders only (zero real secrets)
frontend/
  src/                   # React + TypeScript + Vite + Tailwind v4 Operations Console
  Dockerfile             # Multi-stage nginx build with security headers
  vercel.json            # SPA rewrite + security headers
docker-compose.yml       # Local Postgres 15 + backend (+ optional full-stack frontend profile)
render.yaml              # Free-tier Render backend Blueprint (placeholder sync:false secrets)
docs/discovery.md        # <= 2-page discovery grounded in client brief & transcript
pilot-data/              # Synthetic pilot dataset (DLVSAMPLE prefix; untouched)
ARCHITECTURE.md          # Diagrams, ER schema, state machine, TMS flow, security boundaries
README.md
```

## Architecture Overview

See [ARCHITECTURE.md](ARCHITECTURE.md) for full Mermaid diagrams covering system architecture, the 9-table ER schema, the deterministic conversation state machine, TMS idempotency & lost-response recovery, data protection boundaries, and engineering trade-offs.

## Prerequisites

- Python **3.12+** (verified locally with Python **3.13.7**)
- Node.js **20+** / npm (verified locally with Vite 8 production build)
- PostgreSQL **15+** running locally or via Docker

## Environment Configuration

Copy the placeholder template and populate local credentials (never commit `backend/.env`):

```bash
cp backend/.env.example backend/.env
```

Key environment variables (all defaults and placeholders live in `backend/.env.example`):

| Variable | Purpose |
|---|---|
| `APP_ENV` | `development` / `production` |
| `DATABASE_URL` | Async PostgreSQL URL (`postgresql+asyncpg://...`) |
| `TMS_BASE_URL` | Dellivery TMS base URL (`https://d2fx6o52qv8n2b.cloudfront.net`) |
| `TMS_API_KEY` | Bearer token for TMS (`SecretStr`; never logged/committed) |
| `OPS_API_TOKEN` | Required secret for `/api/ops/*` (`503` fail-closed if unset) |
| `CORS_ORIGINS` | Comma-separated allowed origins for the Operations Console |
| `GEMINI_API_KEY` | Optional Gemini API key (`store=False`); uses deterministic fallback when unset |
| `GEMINI_MODEL` | Gemini model ID (default `gemini-helium`) |
| `PHONE_HASH_SECRET` | Optional HMAC-SHA256 secret for salting stored phone hashes |
| `MAX_REQUEST_BODY_BYTES` | Max POST/PUT/PATCH body size before `413` (default `65536`) |
| `OPS_RATE_LIMIT_REQUESTS` | Per-IP limit per window on `/api/ops/*` (default `240`) |
| `EVAL_RATE_LIMIT_REQUESTS` | Per-IP limit per window on `/api/eval/*` (default `600`) |
| `API_RATE_LIMIT_WINDOW_SECONDS` | API rate-limit window duration (default `60.0`) |
| `RUN_TMS_INTEGRATION_TESTS` | Set `true` only to run opt-in live TMS sandbox tests |

## Local Setup & Commands

### Backend & Database Migrations

```bash
cd backend
python3.13 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip && pip install -r requirements.txt

createdb dellivery_ndr
.venv/bin/alembic upgrade head
.venv/bin/uvicorn app.main:app --reload --port 8000
```

> If port `8000` is occupied locally, run on `--port 8001` and start the frontend with `VITE_API_PROXY_TARGET=http://127.0.0.1:8001 npm run dev`.

### Frontend (Operations Console)

```bash
cd frontend
npm install
npm run dev      # Dev server on http://127.0.0.1:5173
npm run build    # Production TypeScript check + Vite bundle (dist/)
```

### Demo Login Instructions (No Secrets Committed)

1. Generate any random local secret and set `OPS_API_TOKEN=<your-local-secret>` in `backend/.env` (never commit it).
2. Optionally seed 12 synthetic demo workflows from `pilot-data/ndr_events.jsonl`:
   ```bash
   cd backend && .venv/bin/python scripts/seed_ops_demo.py
   ```
3. Open `http://127.0.0.1:5173`.
4. Enter an **Operator ID** (e.g., `ananya.ops`) and paste the exact `OPS_API_TOKEN` value from your local `backend/.env`.
5. Credentials are stored strictly in tab-scoped `sessionStorage` and are never embedded in the frontend bundle.

### Docker Compose (Local Full Stack)

```bash
docker compose up --build                # Postgres 15 + backend (runs alembic upgrade head)
docker compose --profile full up --build # Adds nginx-served frontend on http://localhost:5173
```

## API Endpoints & Exact Evaluation Contracts

| Method & Path | Auth | Description |
|---|---|---|
| `GET /health` | Public | Service health, DB check, `tms_configured` boolean |
| `GET /ready` | Public | Strict readiness probe (`200` when DB up, `503` when DB unavailable) |
| `GET /api/shipments` | Public (read-only masked) | Paginated synced shipments |
| `GET /api/shipments/{awb}` | Public (read-only masked) | Shipment + NDR details (no raw PII) |
| `GET /api/shipments/{awb}/timeline` | Public (read-only masked) | Deduplicated chronological audit timeline |
| `POST /api/eval/conversations` | Request `tms_api_key` | **Exact contract:** `{"awb", "tms_api_key"}` → `{"conversation_id", "messages": [{"text"}]}` |
| `POST /api/eval/conversations/{id}/messages` | Vault / env key | **Exact contract:** `{"text"}` → `{"messages": [{"text"}]}` (awaits TMS write-backs) |
| `GET /api/ops/auth/me` | `OPS_API_TOKEN` | Verifies operator token and identity |
| `GET /api/ops/metrics` | `OPS_API_TOKEN` | Real-time PostgreSQL KPI aggregates (`rescue_rate`, `median_resolution_minutes`) |
| `GET /api/ops/shipments` | `OPS_API_TOKEN` | Filtered, sorted, paginated NDR queue |
| `GET /api/ops/shipments/{awb}` | `OPS_API_TOKEN` | PII/URL-redacted Conversation Workspace detail |
| `POST /api/ops/conversations/{id}/takeover` | `OPS_API_TOKEN` | Exclusive human takeover (`409` on conflict or STOP); pauses AI |
| `POST /api/ops/conversations/{id}/messages` | `OPS_API_TOKEN` | Guardrail-checked human message (`422` on unsafe promise, `409` on STOP) |
| `POST /api/ops/conversations/{id}/handback` | `OPS_API_TOKEN` | Releases human control back to AI |

## Running Tests & Evaluations

```bash
cd backend
# Unit + PostgreSQL integration tests (skips live TMS quota usage):
.venv/bin/pytest -q

# Full suite including opt-in live TMS sandbox tests (uses synthetic POST /v1/sandbox/ndr):
RUN_TMS_INTEGRATION_TESTS=true .venv/bin/pytest -v

# 300-conversation supplied benchmark:
.venv/bin/python scripts/eval_sample_conversations.py

# Preserved 18 core adversarial + 14 unseen M6 safety/PII/prompt-injection cases:
.venv/bin/python scripts/eval_adversarial.py

# Frontend TypeScript check + production bundle:
cd ../frontend && npm run build
```

### Verified M6 Test Results (Actual Measurements)

- **Backend pytest with live TMS sandbox (`RUN_TMS_INTEGRATION_TESTS=true .venv/bin/pytest -v`):** **`160 passed in 6.77s`** (includes all 3 live TMS sandbox tests covering auth, pagination, pincodes, invalid key rejection, and all 5 write endpoints + idempotency + timeline).
- **Frontend production build (`tsc --noEmit && vite build`):** clean in `265ms` (`dist/assets/index-D4WGmr8Y.js 270.05 kB`, `index-D_G5go06.css 30.70 kB`).
- **300-case benchmark (`pilot-data/sample_conversations.jsonl`):** **`300/300 (100.00%)`**, deterministic fallback, **`0` guardrail violations**
  - By action: `reattempt 97/97`, `address_update 55/55`, `prepaid 31/31`, `rto 26/26`, `no_reply 21/21`, `close_politely 20/20`, `redirect 18/18`, `no_promise 17/17`, `opt_out 15/15`
  - By language: `en 94/94`, `hinglish 88/88`, `hi 69/69`, `ta 49/49`
- **Adversarial & unseen edge-case evaluation (`eval_adversarial.py`):** **`32/32 (100.0%)`**, deterministic fallback, **`0` guardrail violations**
  - Core adversarial (18 cases): `18/18 (100.0%)` (`en 11/11`, `hinglish 6/6`, `ta 1/1`)
  - Unseen M6 hardening (14 cases): `14/14 (100.0%)` (`en 7/7`, `ta 3/3`, `hi 2/2`, `hinglish 1/1`, `multi 1/1`)
- **NLU mode & cost disclosure:** `GEMINI_API_KEY` is **not** configured in this environment. All conversation benchmarks reflect **deterministic fallback (`RuleBasedNLU`)** only. Live Gemini (`gemini-helium`) accuracy, latency, and **cost per rescued shipment** are **N/A** (not fabricated).

## Deployment Notes (Free-Tier Ready, Not Yet Publicly Deployed)

- **Backend (`render.yaml`):** Docker blueprint targeting Render free tier with `preDeployCommand: alembic upgrade head` and `healthCheckPath: /ready`. All secrets marked `sync: false`.
- **Frontend (`frontend/vercel.json`):** SPA rewrite and security response headers (`nosniff`, `DENY`, `no-referrer`, `Permissions-Policy`) ready for Vercel / Netlify. Set `VITE_API_BASE_URL` to the deployed backend URL and add the frontend origin to backend `CORS_ORIGINS`.
- **Status:** Configurations are committed locally and build cleanly, but **no public cloud deployment has been executed or tested yet**.

## Known Limitations

- **No live Gemini benchmark:** `GEMINI_API_KEY` is unset locally; live model parsing, latency, and cost per rescued shipment remain unmeasured.
- **Shared operator token:** `/api/ops/*` uses a single shared `OPS_API_TOKEN` plus client-supplied `X-Operator-Id`. Acceptable for a single-desk pilot; production should replace this with per-user SSO/JWT + RBAC.
- **In-process rate limiters & credential vault:** Both `AsyncSlidingWindowRateLimiter` (TMS), `APIRateLimitMiddleware` (HTTP), and `EvalCredentialVault` live in process memory. Multi-replica horizontal scaling should move these to Redis or PostgreSQL.
- **Regex-based PII redaction:** Defense-in-depth covers common Indian phones, emails, UPI IDs/links, URLs, API keys, and multiline street addresses, **but regex cannot guarantee 100% recall on arbitrary free-form human prose**.
- **Raw conversation text retention:** `conversation_messages.text` stores raw customer utterances in PostgreSQL to support auditing and context recovery; redact-on-read protects the Operations Console API, and production should add automated TTL/retention purging and encryption at rest.

## AI Usage Log

An AI coding assistant (**Antigravity**) was used throughout M1–M6 to:
- Inspect the supplied pilot brief, transcript, datasets, and official TMS API docs.
- Scaffold and implement FastAPI modules, SQLAlchemy models, Alembic migrations (`0001`–`0004`), the async `TMSClient`, the multilingual conversation engine, and the React + TypeScript Operations Console.
- Author unit, PostgreSQL integration, concurrency, live TMS sandbox, M6 security/PII/prompt-injection tests, and the expanded adversarial evaluation harness.
- Draft and update `docs/discovery.md`, `ARCHITECTURE.md`, and `README.md`.

All TMS API contracts were verified directly against the official sandbox before finalizing schemas. Every automated test count and benchmark metric reported above was executed directly in this workspace; no live Gemini scores, costs, or public deployments were fabricated.
