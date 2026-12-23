# Discovery Summary — Dellivery NDR Rescue Pilot

*Grounded exclusively in `pilot-data/client_brief.md`, `pilot-data/kickoff_transcript.md`, and the supplied pilot datasets.*

## 1. Users and Stakeholders

- **Ritu Malhotra** — Head of Last-Mile Operations, Dellivery (pilot sponsor, owns RTO reduction, brand promises, and unit-cost visibility).
- **Karan** — TMS Engineer (owns the legacy TMS API, NDR feed, rate limits, idempotency, webhooks, and pincode serviceability endpoint).
- **Fatima** — NDR Desk Lead (leads the 40-person Gurugram NDR desk; owns customer handling norms, language reality, non-reply escalation, and abuse de-escalation).
- **NDR Desk Agents (40-person team, Gurugram)** — operational users who view conversations, handle escalated/non-reply cases, and take over any live conversation.
- **Pilot D2C Brands** — e-commerce shippers paying INR 150–200 in two-way freight per RTO (pilot dataset spans 10 brands: Wakefit, Plum, boAt, Sugar Cosmetics, Mamaearth, Bewakoof, Lenskart Lite, Bombay Shaving Co, Snitch, The Souled Store).
- **End Customers** — COD recipients replying in English, Hindi (Devanagari), Hinglish (Roman script), or Tamil.
- **Legal & Finance** — Legal enforces zero PII leakage to third-party AI logs and strict STOP/opt-out compliance; Finance scrutinizes cost per rescued shipment (target threshold: INR 10 or less per rescued shipment requires no escalation story).

## 2. Existing Operational Process

1. Roughly **18% of COD shipments** fail on the first delivery attempt, generating an NDR (non-delivery report).
2. NDR events enter the legacy TMS (`GET /v1/ndr`, paginated at 50 events/page). A webhook exists for `ndr.created`, but it occasionally drops events, so polling remains mandatory.
3. The 40-person Gurugram desk works from a **spreadsheet** and manually calls customers.
4. Once resolved manually, outcomes must be written back into the TMS so the courier app shows updated instructions on the next run.

## 3. Current Operational Pain Points

- **Low reach rate (~35%):** Manual calling misses most customers and typically contacts them *after* the courier has already marked the shipment for RTO.
- **High RTO cost and churn:** Each RTO costs the brand **INR 150–200** in two-way freight; brands are leaving Dellivery over high RTO rates.
- **Noisy, unreliable TMS:** The sandbox/legacy TMS is rate-limited (**30 req/min/key**), slow, drops webhook events, and intermittently returns HTTP `5xx`.
- **Duplicate re-attempt risk:** A prior vendor retried a reschedule without an `Idempotency-Key` header, double-booking the same shipment on a courier's run and causing courier penalties.
- **Frequent bad pincodes / incomplete addresses:** Customers omit house numbers or landmarks, and pincodes are often invalid or unserviceable.
- **Multilingual & emotionally charged replies:** North Indian customers largely use Hinglish (Roman script), older UP/Bihar customers write in Hindi script, and Tamil Nadu customers mostly write in Tamil. Some customers are angry/abusive or claim *"I never ordered this"*.

## 4. Pilot Objectives

- Reach every NDR customer **within 30 minutes** of the failed attempt, on chat, in their preferred language.
- Fix recoverable failures: schedule a new delivery **slot** (re-attempt), collect a validated **corrected address** (house number, landmark, serviceable pincode), or switch **COD to prepaid** (TMS sends payment link).
- Write every confirmed outcome accurately into the TMS with idempotency protection so the courier app reflects it on the next run.
- Give the Gurugram desk full visibility to monitor conversations, jump in/take over any thread, and track rescued shipments and cost per rescue.

## 5. Success Metrics (4-Week Pilot Target)

| Metric | Baseline | 4-Week Target |
|---|---|---|
| RTO rate on pilot brands | 31% | **< 24%** |
| Re-attempt success rate | — | **> 70%** |
| Median time to resolve | — | **< 2 hours** |
| First customer outreach SLA | Manual spreadsheet calling (~35% reached) | Every NDR within **30 minutes** |
| Cost per rescued shipment (Finance check) | — | **≤ INR 10** target signal (flagged for Friday demo visibility) |

## 6. In Scope (Pilot)

- Reliable polling of paginated TMS NDR feed (`status=open`, 50/page) alongside safe handling of rate limits, retries, and idempotent writes.
- Multilingual customer chat workflows covering **English, Hindi, Hinglish, and Tamil** (matching the 5 pilot reason codes: `CUSTOMER_NOT_REACHABLE`, `ADDRESS_ISSUE`, `COD_NOT_READY`, `FUTURE_DELIVERY_REQUESTED`, `CUSTOMER_REFUSED`).
- Address validation checking `GET /v1/pincodes/{pincode}` before calling `POST /v1/shipments/{awb}/address`.
- Re-attempt scheduling within **today to 3 days ahead (IST)**, **excluding Sundays**, slots: `morning`, `afternoon`, `evening`.
- COD-to-prepaid conversion via `POST /v1/shipments/{awb}/payment-mode` (`{"mode": "prepaid"}`).
- RTO marking (`POST /v1/shipments/{awb}/rto`) when customer insists they never ordered / refuses delivery.
- Opt-out handling (`POST /v1/shipments/{awb}/opt-out`) immediately on `STOP`.
- One reminder for non-replies, then handoff to the NDR desk (no spamming).
- Ops console view showing every conversation, manual takeover, rescue count, and cost per rescued shipment (noted for Friday demo).

## 7. Out of Scope / Non-Scope

- Promising **refunds, discounts, or free delivery** (strictly prohibited; a prior 10% offer led to brand billing).
- Fighting or arguing with abusive customers or customers insisting they did not order (end politely / mark RTO).
- Spamming unresponsive customers beyond **one reminder**.
- Messaging customers again after they send `STOP`.
- Relying exclusively on TMS webhooks without polling (webhooks drop events).
- Replacing the legacy TMS or altering courier app internals.

## 8. Technical Constraints

- **Auth:** `Authorization: Bearer <key>` (per-tenant sandbox key created via `POST /v1/sandbox/tenants`).
- **Rate limit:** **30 requests per minute per API key** (`HTTP 429` + `Retry-After`).
- **Flakiness:** Intermittent `5xx` responses require retry with backoff.
- **Write safety:** Every mutating POST must include an `Idempotency-Key` header; TMS deduplicates only when supplied.
- **Business rules:** Re-attempt dates today to +3 days IST, no Sundays; slots `morning | afternoon | evening`; validate pincodes before address updates.
- **Task 01 boundary:** Foundation, database schema, TMS integration, discovery, and API/eval skeletons only. Conversation agent, desk UI, and LLM orchestration belong to subsequent tasks.

## 9. Privacy and Safety Risks

- **Third-party AI PII exposure (Legal):** Customer phone numbers and street addresses must **never** appear in third-party AI/LLM logs. Our foundation avoids storing raw phone numbers, names, or street addresses in PostgreSQL and automatically masks them in structured logs.
- **Opt-out violation (Legal):** Sending any message after `STOP` is a compliance breach; `shipments.opted_out` persists opt-out state locally alongside the TMS opt-out call.
- **Double-booked re-attempts (Financial/Ops):** Retrying a timed-out write with a new idempotency key risks double-booking a courier run and incurring penalties.
- **Unauthorized brand promises (Commercial):** Guardrails in the future agent must prevent any refund/discount/free-delivery promise.

## 10. Rollout Assumptions & Open Questions

- **Assumptions:** Each pilot brand continues using the existing TMS API surface; sandbox behavior mirrors legacy rate-limit/flakiness constraints; initial pilot runs on the 10-brand COD cohort reflected in `ndr_events.jsonl` (2,000 events).
- **Open items to confirm with Dellivery (not assumed):** Exact WhatsApp/chat channel provider and per-message cost to verify the INR 10/rescue target; exact SLA ownership when a write stays `uncertain` after verification; exact wording/confirmation required before marking RTO on *"never ordered"* claims; production authentication mechanism for desk agents taking over conversations.
