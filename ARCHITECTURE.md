# Architecture — Dellivery NDR Rescue (M1–M6)

## 1. System Architecture

Dellivery NDR Rescue is a modular monolithic FastAPI backend paired with a React + TypeScript Operations Console, backed by PostgreSQL 15+ and a resilient asynchronous integration layer for the legacy Dellivery TMS API.

```mermaid
flowchart LR
    UI["Operations Console<br/>(React + TS + Vite)"] -->|"X-Operator-Token<br/>+ X-Operator-Id"| MW
    EVAL["External Evaluator<br/>(/api/eval/*)"] --> MW

    subgraph API_LAYER["FastAPI Application"]
        MW["Middleware Stack<br/>(CORS, SecurityHeaders,<br/>413 Body Limit, 429 Rate Limit)"]
        MW --> R_OPS["/api/ops/*<br/>(metrics, queue, takeover)"]
        MW --> R_EVAL["/api/eval/*<br/>(exact contracts)"]
        MW --> R_SHP["/api/shipments/*<br/>& /health, /ready"]
    end

    R_EVAL --> ENG["ConversationEngine<br/>(State Machine + Guardrails)"]
    R_OPS --> REPO["Async Repositories<br/>(PostgreSQL)"]
    ENG --> NLU["GeminiNLUClient<br/>(store=False, PII-masked)<br/>+ RuleBasedNLU Fallback"]
    ENG --> TMS["TMSClient<br/>(Async httpx)"]
    ENG --> REPO
    TMS --> RL["AsyncSlidingWindowRateLimiter<br/>(30 req / 60s + 429 cooldown)"]
    TMS --> RETRY["Retry Policy<br/>(exp backoff + jitter + Retry-After)"]
    TMS --> IDEM["IdempotencyService<br/>(tms_operations ledger)"]
    IDEM --> REPO
    REPO --> PG[("PostgreSQL 15+")]
    TMS --> EXT["Dellivery TMS API<br/>(Bearer Auth, Idempotency-Key)"]
    LOG["StructuredJsonFormatter<br/>(PII / URL / Secret Redaction)"] -.-> API_LAYER
    LOG -.-> TMS
```

## 2. Main Components & Responsibilities

| Module | Responsibility |
|---|---|
| `app/core/config.py` | Typed `pydantic-settings` config wrapping secrets (`TMS_API_KEY`, `OPS_API_TOKEN`, `GEMINI_API_KEY`, `PHONE_HASH_SECRET`) in `SecretStr`. |
| `app/core/auth.py` | Constant-time (`hmac.compare_digest`) operator authentication for `/api/ops/*`, failing closed (`503`) if `OPS_API_TOKEN` is unset. |
| `app/core/middleware.py` | `SecurityHeadersMiddleware` (`nosniff`, `DENY`, `no-referrer`, `no-store` on `/api/ops/*` & `/api/eval/*`), `RequestSizeLimitMiddleware` (`413` above 64 KB), and `APIRateLimitMiddleware` (`429` + `Retry-After`). |
| `app/core/security.py` | Redacts bearer tokens, API key prefixes (`AIza...`, `sk-...`, `gh*...`), key=value secrets, URLs/`www.`/`upi://`, UPI IDs, emails, Indian phones (spaced/dashed/dotted), and street addresses; provides HMAC-SHA256 phone hashing. |
| `app/core/logging.py` | Single-line JSON structured logging with automatic PII and secret redaction. |
| `app/agent/states.py` | Deterministic `ConversationState` enum and `ALLOWED_TRANSITIONS` graph. |
| `app/agent/validators.py` | IST date window (`today..+3`, no Sundays), slot validation, syntax/cue pincode extraction, and local address parser (so raw street lines stay local). |
| `app/agent/guardrails.py` | Outbound safety filter blocking unauthorized promises (refund, discount, cashback, free delivery, unconditional fee waivers in EN/HI/Hinglish/TA) and premature TMS success claims. |
| `app/agent/templates.py` | Deterministic multilingual templates for EN, HI, Hinglish, and TA with language detection/switching. |
| `app/agent/llm.py` | `mask_message_for_llm()` (incl. multiline addresses, UPI, API keys), `RuleBasedNLU`, and `GeminiNLUClient` (`store=False`, schema-validated JSON, `day_offset` clamping, `"never ordered"` override, deterministic fallback). |
| `app/services/conversation_engine.py` | Orchestrates state transitions, irreversible `STOP` latch (overrides human control), AI & reminder pause during human takeover, confirmation locking, single-reminder escalation, TMS writes, and timeline logging. |
| `app/services/idempotency.py` | Deterministic `Idempotency-Key` derivation, canonical payload SHA-256 fingerprinting, and durable `in_flight` → `succeeded`/`uncertain`/`failed_permanent` state machine. |
| `app/services/shipment_sync.py` | Paginated `GET /v1/ndr` ingestion and `GET /v1/shipments/{awb}` timeline sync with per-page commits and PII/URL sanitization. |
| `app/services/credential_vault.py` | In-process vault retaining per-conversation evaluation `tms_api_key` across turns without storing it in PostgreSQL. |
| `app/integrations/tms/` | `TMSClient`, `AsyncSlidingWindowRateLimiter`, `RetryPolicy`, typed exceptions, and verified Pydantic v2 schemas. |
| `app/api/` | Thin routers: `health.py` (`/health`, `/ready`), `shipments.py`, `eval.py` (exact contracts), `ops.py` (Operations Console + human takeover). |
| `frontend/src/` | React + TypeScript + Vite + Tailwind v4 Operations Console with dark sidebar, light workspace, visibility-aware polling, and message deduplication. |

## 3. Database Entity Relationship Diagram (9 Tables)

```mermaid
erDiagram
    shipments ||--o{ ndr_records : "has"
    shipments ||--o{ shipment_timeline_events : "records"
    shipments ||--o{ tms_operations : "tracks writes"
    shipments ||--o{ conversations : "recovers"
    conversations ||--o{ conversation_messages : "contains"
    conversations ||--o{ conversation_state_transitions : "logs"
    conversations ||--o{ conversation_actions : "executes"
    conversations ||--o{ shipment_timeline_events : "correlates"
    conversation_actions ||--o{ shipment_timeline_events : "audits"
    tms_operations ||--o{ shipment_timeline_events : "traces"

    shipments {
        uuid id PK
        varchar awb UK
        varchar brand
        varchar status
        varchar payment_mode
        numeric cod_amount
        varchar city
        varchar pincode
        varchar customer_phone_hash
        varchar customer_phone_masked
        boolean opted_out
        int latest_attempt_no
        timestamptz last_synced_at
    }

    ndr_records {
        uuid id PK
        varchar ndr_id UK
        uuid shipment_id FK
        varchar awb
        varchar reason_code
        text courier_remark
        int attempt_no
        timestamptz attempted_at
        varchar status
    }

    conversations {
        uuid id PK
        uuid shipment_id FK
        varchar awb
        varchar reason_code
        varchar language
        varchar state
        varchar status
        varchar control_mode
        varchar assigned_operator
        int takeover_version
        timestamptz taken_over_at
        timestamptz handed_back_at
        int reminder_count
        boolean opted_out
        varchar pending_action
        boolean pending_action_confirmed
        jsonb collected_data
    }

    conversation_messages {
        uuid id PK
        uuid conversation_id FK
        int seq_no
        varchar role
        text text
        varchar language
        varchar intent
        varchar nlu_source
        varchar operator_id
        timestamptz created_at
    }

    conversation_state_transitions {
        uuid id PK
        uuid conversation_id FK
        varchar from_state
        varchar to_state
        varchar trigger
        text note
        timestamptz created_at
    }

    conversation_actions {
        uuid id PK
        uuid conversation_id FK
        uuid shipment_id FK
        varchar awb
        varchar action_type
        varchar status
        varchar idempotency_key
        jsonb payload_sanitized
        jsonb result_summary
        text error_message
    }

    tms_operations {
        uuid id PK
        varchar idempotency_key UK
        varchar operation_type
        uuid shipment_id FK
        varchar awb
        varchar request_fingerprint
        jsonb payload_sanitized
        varchar status
        int attempt_count
        int last_http_status
        varchar last_error_type
        jsonb response_summary
        timestamptz verified_at
    }

    shipment_timeline_events {
        uuid id PK
        uuid shipment_id FK
        varchar awb
        varchar source
        varchar actor
        varchar event_type
        varchar event_fingerprint
        uuid conversation_id FK
        uuid action_id FK
        uuid operation_id FK
        timestamptz occurred_at
        text description
        jsonb metadata_sanitized
    }
```

> Migrations: `0001_initial_schema` → `0002_conversation_engine` → `0003_m4_shipment_timeline` → `0004_m5_human_takeover`.

## 4. Conversation State Machine

```mermaid
stateDiagram-v2
    [*] --> greeting_sent
    greeting_sent --> awaiting_slot : reattempt / missing slot
    greeting_sent --> awaiting_address : address issue
    greeting_sent --> awaiting_pincode : invalid pincode
    greeting_sent --> awaiting_confirmation : valid reattempt / address / prepaid
    greeting_sent --> awaiting_refusal_confirmation : refusal / never ordered
    greeting_sent --> awaiting_reminder_reply : no reply (reminder #1)

    awaiting_reminder_reply --> escalated_ops : no reply after reminder #1
    awaiting_reminder_reply --> awaiting_confirmation : customer replies
    awaiting_reminder_reply --> awaiting_slot : needs slot/date
    awaiting_reminder_reply --> awaiting_address : needs address

    awaiting_slot --> awaiting_confirmation : valid date (today..+3, no Sun) + slot
    awaiting_address --> awaiting_pincode : invalid / unserviceable pin
    awaiting_address --> awaiting_confirmation : line1 + landmark + valid pin
    awaiting_pincode --> awaiting_confirmation : serviceable pin confirmed

    awaiting_refusal_confirmation --> confirmed_write : explicit confirm/RTO
    awaiting_refusal_confirmation --> greeting_sent : deny / cancel

    awaiting_confirmation --> confirmed_write : explicit confirm
    awaiting_confirmation --> greeting_sent : deny / cancel

    confirmed_write --> resolved : TMS write verified
    confirmed_write --> write_failed : TMS permanent error / uncertain

    greeting_sent --> opted_out : STOP / UNSUBSCRIBE
    awaiting_slot --> opted_out : STOP
    awaiting_address --> opted_out : STOP
    awaiting_pincode --> opted_out : STOP
    awaiting_confirmation --> opted_out : STOP
    awaiting_refusal_confirmation --> opted_out : STOP
    awaiting_reminder_reply --> opted_out : STOP

    greeting_sent --> closed_politely : abuse / persistent off-topic
    opted_out --> [*]
    resolved --> [*]
    escalated_ops --> [*]
    closed_politely --> [*]
```

Human takeover (`control_mode = "human"`) overlays any non-opted-out conversation without changing its underlying workflow `state`: AI responses and automated reminders pause while a human operator sends guardrail-checked messages, **except** that `STOP` / opt-out immediately latches the irreversible `opted_out` state.

## 5. TMS Integration, Rate Limiting & Idempotency Flow

Verified live against `https://d2fx6o52qv8n2b.cloudfront.net/`:
- Reads: `GET /v1/ndr`, `GET /v1/shipments/{awb}`, `GET /v1/pincodes/{pincode}`
- Writes (all with `Idempotency-Key`): `POST /v1/shipments/{awb}/reattempt`, `/address`, `/payment-mode`, `/rto`, `/opt-out`
- Sandbox provisioning: `POST /v1/sandbox/tenants`, `POST /v1/sandbox/ndr`

```mermaid
sequenceDiagram
    participant Engine as ConversationEngine
    participant DB as PostgreSQL
    participant Idem as IdempotencyService
    participant TMS as Dellivery TMS API

    Engine->>DB: Lock conversation (SELECT FOR UPDATE)<br/>Mark pending_action_confirmed = true
    Engine->>Idem: prepare_operation(deterministic_key, payload_fp)
    Idem->>DB: Insert/Lock tms_operations (status=in_flight)
    alt Already SUCCEEDED
        DB-->>Idem: deduplicated=True (skip HTTP)
    else Fingerprint mismatch
        DB-->>Idem: raise TMSIdempotencyConflictError
    else Safe to dispatch
        Idem->>TMS: POST with Idempotency-Key (30 req/60s limiter)
        alt 2xx Confirmed
            TMS-->>Idem: 200 OK
            Idem->>DB: status=succeeded
        else Permanent 4xx
            TMS-->>Idem: 4xx (no retry)
            Idem->>DB: status=failed_permanent
        else Timeout / 5xx / 409 / Lost Response
            Idem->>TMS: GET /v1/shipments/{awb}
            alt Resulting state verified
                Idem->>DB: status=succeeded, verified_at=now()
            else Ambiguous
                Idem->>DB: status=uncertain (preserve exact key)
                Idem-->>Engine: raise TMSWriteUncertainError
            end
        end
    end
```

## 6. Data Protection Boundaries

1. **Browser ↔ API (`frontend/` → `/api/ops/*`):**
   - Tab-scoped `sessionStorage` for `OPS_API_TOKEN` (never committed, never in JS bundle).
   - Server-side `redact_text()` and `sanitize_for_logging()` scrub phones, emails, UPI IDs/links, URLs/payment links, API keys, and street addresses before responses leave `/api/ops/shipments/{awb}`.
   - `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`.
2. **Backend ↔ Gemini LLM (`app/agent/llm.py`):**
   - `store=False` enforced on Interactions API calls.
   - `mask_message_for_llm()` scrubs known names, phones, emails, UPI IDs, URLs, API keys, and single- or multi-line street addresses **before** payload construction.
   - Prompt-injection patterns are blocked deterministically before hitting Gemini; structured JSON output is validated by Pydantic v2 and `"never ordered"` overrides any model attempt to return `confirm`.
3. **Backend ↔ Logs & Audit Tables:**
   - `StructuredJsonFormatter` recursively redacts sensitive keys and free-text patterns.
   - `tms_operations`, `conversation_actions`, and `shipment_timeline_events` store only sanitized payloads/summaries (no raw `line1`, `landmark`, `payment_link`, or phone numbers).
   - `EvalCredentialVault` holds evaluation `tms_api_key` values strictly in process memory, never persisted to PostgreSQL.
4. **Backend ↔ Error Responses:**
   - Global unhandled exception handler returns `{"detail": "Internal server error."}` (no stack traces, SQL, or DB URLs).

## 7. Key Engineering Trade-offs

- **In-process rate limiters & credential vault:** Keeps the pilot architecture simple with zero extra infrastructure (no Redis required). Horizontally scaled replicas sharing one TMS key should migrate rate limiting and the eval credential vault to Redis/PostgreSQL.
- **Deterministic fallback vs. live LLM:** Guarantees zero hallucinated state transitions, sub-millisecond legal/safety trigger handling (`STOP`, abuse, policy refusals), and offline testability even without `GEMINI_API_KEY`, at the trade-off of narrower coverage on highly idiomatic unseen phrasing when Gemini is disabled.
- **Shared `OPS_API_TOKEN` for pilot desk:** Simple, fail-closed, and easy for evaluators to test locally; production deployments should replace it with per-user SSO/JWT and RBAC.
- **No blind replay of raw addresses:** Storing only `payload_sanitized` and `request_fingerprint` prevents raw PII persistence in `tms_operations`; callers retrying an `uncertain` `address_update` must resupply the matching payload.
- **Raw `conversation_messages.text` for audit/context:** Kept in PostgreSQL for multi-turn recovery and dispute resolution while redacted on read for the Operations Console; production deployments should add automated retention purging and encryption at rest.
- **Polling over webhooks:** Chosen because the kick-off transcript warns that legacy TMS webhooks intermittently drop events; webhooks can later be added solely as a latency optimization alongside polling.
