# Architecture — Dellivery NDR Rescue (Task 01)

## 1. System Overview

Task 01 implements a modular monolithic FastAPI backend backed by PostgreSQL and a resilient asynchronous integration layer for the legacy Dellivery TMS API.

```mermaid
flowchart LR
    API["FastAPI Routers<br/>(health, shipments, eval 501)"] --> REPO["Repositories<br/>(shipments, ndr_records,<br/>timeline, tms_operations)"]
    SYNC["ShipmentSyncService"] --> REPO
    SYNC --> TMS["TMSClient (httpx AsyncClient)"]
    TMS --> RL["AsyncSlidingWindowRateLimiter<br/>(30 req / 60s + 429 cooldown)"]
    TMS --> RETRY["Retry Policy<br/>(exp backoff + jitter + Retry-After)"]
    TMS --> IDEM["IdempotencyService<br/>(tms_operations ledger)"]
    IDEM --> REPO
    REPO --> PG[("PostgreSQL 15+")]
    TMS --> EXT["Dellivery TMS API<br/>(Bearer Auth, Idempotency-Key)"]
    LOG["StructuredJsonFormatter<br/>(PII & Secret Redaction)"] -.-> API
    LOG -.-> TMS
```

## 2. Module Responsibilities

| Module | Responsibility |
|---|---|
| `app/core/config.py` | Loads typed configuration from environment variables (`pydantic-settings`), wrapping `TMS_API_KEY` in `SecretStr`. |
| `app/core/security.py` | Provides `mask_phone`, `mask_address`, `redact_text`, `hash_phone_for_dedup`, `sanitize_headers`, and `sanitize_for_external_llm`. |
| `app/core/logging.py` | Emits single-line JSON logs and redacts phone numbers, street addresses, and bearer tokens automatically. |
| `app/db/database.py` | Manages the async SQLAlchemy 2 engine, session factory, FastAPI dependency (`get_db_session`), and transactional `session_scope`. |
| `app/db/models/` | Defines `Shipment`, `NDRRecord`, `TMSOperation`, and `ShipmentTimelineEvent` ORM tables with indexes, FKs, and unique constraints. |
| `app/db/repositories/` | Encapsulates parameterized queries and PostgreSQL `INSERT ... ON CONFLICT` idempotent upserts. |
| `app/integrations/tms/schemas.py` | Pydantic v2 contracts verified directly against the live sandbox responses (`data`/`next_page`, `timeline[]`, `valid`/`serviceable`). |
| `app/integrations/tms/exceptions.py` | Typed error hierarchy (`TMSAuthenticationError`, `TMSRateLimitError`, `TMSValidationError`, `TMSNotFoundError`, `TMSServerError`, `TMSNetworkError`, `TMSWriteUncertainError`, `TMSIdempotencyConflictError`). |
| `app/integrations/tms/rate_limiter.py` | Concurrency-safe in-process sliding-window rate limiter with shared server cooldown on HTTP `429 Retry-After`. |
| `app/integrations/tms/retry.py` | RFC 9110 `Retry-After` parser (seconds and HTTP-date) and exponential backoff calculator with bounded jitter. |
| `app/integrations/tms/client.py` | Reusable async TMS client handling auth, pagination, retries, rate limiting, and idempotent writes with lost-response verification. |
| `app/services/idempotency.py` | Deterministic `Idempotency-Key` derivation, canonical payload SHA-256 fingerprinting, and persistent state transitions in `tms_operations`. |
| `app/services/shipment_sync.py` | Orchestrates paginated `GET /v1/ndr` ingestion and `GET /v1/shipments/{awb}` timeline sync into PostgreSQL with per-page commits. |
| `app/api/` | Thin HTTP controllers delegating persistence and domain behavior to repositories/services. |

## 3. Database Relationships

```mermaid
erDiagram
    shipments ||--o{ ndr_records : "has"
    shipments ||--o{ shipment_timeline_events : "records"
    shipments ||--o{ tms_operations : "tracks writes for"

    shipments {
        uuid id PK
        varchar awb UK
        varchar brand
        varchar status
        varchar payment_mode
        numeric cod_amount
        varchar city
        varchar pincode
        varchar preferred_language
        varchar customer_phone_hash
        varchar customer_phone_masked
        boolean opted_out
        int latest_attempt_no
        jsonb items_summary
        timestamptz last_synced_at
        timestamptz created_at
        timestamptz updated_at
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
        jsonb raw_metadata
        timestamptz created_at
        timestamptz updated_at
    }

    shipment_timeline_events {
        uuid id PK
        uuid shipment_id FK
        varchar awb
        varchar source
        varchar event_type
        varchar event_fingerprint
        timestamptz occurred_at
        text description
        jsonb metadata_sanitized
        timestamptz created_at
        timestamptz updated_at
    }

    tms_operations {
        uuid id PK
        varchar idempotency_key UK
        varchar operation_type
        uuid shipment_id FK
        varchar awb
        varchar http_method
        varchar endpoint_path
        varchar request_fingerprint
        jsonb payload_sanitized
        varchar status
        int attempt_count
        int last_http_status
        varchar last_error_type
        text last_error_message
        jsonb response_summary
        timestamptz verified_at
        text verification_note
        timestamptz next_retry_at
        timestamptz completed_at
        timestamptz created_at
        timestamptz updated_at
    }
```

Key constraints:
- `shipments.awb` is unique (`uq_shipments_awb`).
- `ndr_records.ndr_id` is unique (`uq_ndr_records_ndr_id`).
- `tms_operations.idempotency_key` is unique (`uq_tms_operations_idempotency_key`).
- `(shipment_id, event_fingerprint)` is unique on `shipment_timeline_events` (`uq_timeline_shipment_event_fp`).
- Raw customer phone numbers, full names, and street addresses (`line1`, `landmark`) are deliberately **not** stored.

## 4. TMS Integration & Verified API Contracts

Verified directly against `https://d2fx6o52qv8n2b.cloudfront.net/`:

- `POST /v1/sandbox/tenants` → `201 {"tenant_id", "api_key", "ndr_events"}`
- `GET /v1/ndr?status=open&page=1&per_page=50` → `200 {"data": [...], "page": 1, "per_page": 50, "total": 2000, "next_page": 2}` (`next_page: null` and `data: []` at end)
- `GET /v1/shipments/{awb}` → `200 {"awb", "brand", "status", "payment_mode", "cod_amount", "address", "next_attempt", "opted_out", "timeline": [{"at", "event", "detail"}]}`
- `GET /v1/pincodes/{pincode}` → `200 {"pincode", "valid", "serviceable"}`
- Error envelope → `{"error": {"code": "...", "message": "..."}}` (e.g. `401 UNAUTHORIZED`, `404 NOT_FOUND`)
- Write endpoints (all accept `Idempotency-Key`):
  - `POST /v1/shipments/{awb}/reattempt`
  - `POST /v1/shipments/{awb}/address`
  - `POST /v1/shipments/{awb}/payment-mode`
  - `POST /v1/shipments/{awb}/rto`
  - `POST /v1/shipments/{awb}/opt-out`

Pagination stops when `next_page` is `None`, when `data` is empty (defensive guard against malformed loops), or if a repeating `next_page` cursor is detected. Events are deduplicated by `ndr_id` in-flight and by `uq_ndr_records_ndr_id` in PostgreSQL.

## 5. Rate Limiting & Retry Strategy

```mermaid
flowchart TD
    START["TMSClient._request()"] --> ACQ["rate_limiter.acquire()<br/>(sliding 30 req / 60s + shared cooldown)"]
    ACQ --> SEND["HTTP request via httpx"]
    SEND -->|2xx| OK["Return parsed JSON"]
    SEND -->|Timeout / TransportError| CHK_R{"attempt < max_attempts?"}
    SEND -->|429 or 5xx| CHK_429{"429 with Retry-After?"}
    CHK_429 -->|Yes| PEN["rate_limiter.penalize(retry_after)"] --> CHK_R
    CHK_429 -->|No| CHK_R
    CHK_R -->|Yes| BACKOFF["Exponential backoff + jitter<br/>(honoring Retry-After)"] --> ACQ
    CHK_R -->|No| FAIL["Raise TMSNetworkError /<br/>TMSRateLimitError / TMSServerError"]
    SEND -->|Permanent 4xx| PERM["Fail immediately (no retry)<br/>Auth / Validation / NotFound"]
```

- Permanent `4xx` responses (`400`, `401`, `403`, `404`, `422`, etc.) fail immediately and are never retried.
- `Retry-After` supports both delay-seconds and HTTP-date formats (RFC 9110).
- On HTTP `429`, `penalize()` advances a shared `_cooldown_until` timestamp inside the limiter lock so *all* concurrent coroutines pause together rather than piling onto the TMS.

## 6. Idempotency & Lost-Response Strategy

```mermaid
sequenceDiagram
    participant Caller
    participant Idem as IdempotencyService
    participant DB as PostgreSQL (tms_operations)
    participant TMS as Dellivery TMS API

    Caller->>Idem: generate_idempotency_key(op_type, awb, scope)
    Caller->>Idem: prepare_operation(key, fingerprint, payload_sanitized)
    Idem->>DB: SELECT / INSERT (unique key)
    alt Already SUCCEEDED
        DB-->>Idem: status=succeeded
        Idem-->>Caller: deduplicated=True (no HTTP call)
    else Key reused with different payload fingerprint
        DB-->>Idem: fingerprint mismatch
        Idem-->>Caller: Raise TMSIdempotencyConflictError
    else New / RETRYABLE / UNCERTAIN
        Idem->>DB: status=in_flight, attempt_count += 1
        Idem->>TMS: POST with Idempotency-Key (exact same key & payload)
        alt 2xx
            TMS-->>Idem: 200 OK
            Idem->>DB: status=succeeded
        else Permanent 4xx
            TMS-->>Idem: 4xx
            Idem->>DB: status=failed_permanent
        else Timeout / 5xx / Lost Response
            Idem->>TMS: GET /v1/shipments/{awb} (state verification)
            alt Target state confirmed
                Idem->>DB: status=succeeded, verified_at=now()
            else Still unconfirmed or GET failed
                Idem->>DB: status=uncertain (preserve exact key)
                Idem-->>Caller: Raise TMSWriteUncertainError(same key)
            end
        end
    end
```

Rules enforced:
1. A deterministic key is generated from `(operation_type, awb, canonical_business_scope)` — never a random UUID per retry attempt.
2. Reusing a key with a mutated payload fails fast with `TMSIdempotencyConflictError`.
3. A timeout never triggers a new key and never assumes the write failed.
4. State verification checks the resulting shipment via `GET /v1/shipments/{awb}` whenever possible before escalating to `TMSWriteUncertainError`.

## 7. Known Trade-offs

- **In-process rate limiter:** `AsyncSlidingWindowRateLimiter` protects concurrency safely inside a single backend process. If horizontally scaled to multiple replicas sharing one TMS API key, a Redis/PostgreSQL token bucket should replace it in a later phase.
- **Zero raw street address storage:** `tms_operations` stores `payload_sanitized` and `request_fingerprint` rather than raw `line1`/`landmark` strings. When retrying an `uncertain` `address_update`, the caller must resupply the same payload so its SHA-256 fingerprint matches — trading automatic blind background replay of raw PII for strict legal compliance.
- **Per-page sync commits:** `ShipmentSyncService.sync_ndr_feed` commits after each page so partial progress survives flaky mid-feed failures; combined with idempotent upserts, rerunning safely resumes without duplicates.
- **No automatic webhook ingestion yet:** Because the kick-off transcript states webhooks drop events intermittently, polling is the primary foundation; a webhook receiver can be added later strictly as a latency optimization alongside polling.
