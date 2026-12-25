from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.guardrails import enforce_outbound_guardrails
from app.agent.llm import GeminiNLUClient, IntentExtraction
from app.agent.states import validate_transition
from app.agent.templates import normalize_language, render_template
from app.agent.validators import (
    extract_address_locally,
    extract_pincode_candidate,
    has_complete_address,
    is_valid_pincode_syntax,
    today_ist,
    valid_reattempt_dates,
    validate_reattempt_date,
    validate_slot,
)
from app.core.security import sanitize_for_logging
from app.db.models.conversation import (
    Conversation,
    ConversationState,
    ConversationStatus,
)
from app.db.repositories.conversations import ConversationRepository
from app.db.repositories.shipments import ShipmentRepository
from app.db.repositories.timeline import TimelineRepository
from app.integrations.tms.client import TMSClient
from app.integrations.tms.exceptions import TMSError, TMSWriteUncertainError
from app.integrations.tms.schemas import (
    TMSAddressUpdateRequest,
    TMSReattemptRequest,
    TMSRTORequest,
)
from app.services.shipment_sync import ShipmentSyncService

logger = logging.getLogger(__name__)

_REASON_GREETING_KEY = {
    "CUSTOMER_NOT_REACHABLE": "greeting_not_reachable",
    "ADDRESS_ISSUE": "greeting_address_issue",
    "FUTURE_DELIVERY_REQUESTED": "greeting_future_delivery",
    "COD_NOT_READY": "greeting_cod_not_ready",
    "CUSTOMER_REFUSED": "greeting_customer_refused",
}


class ConversationNotFoundError(LookupError):
    """Raised when a conversation ID does not exist."""


class ConversationEngine:
    """Deterministic multilingual NDR rescue conversation engine.

    Orchestrates Task 01's TMSClient, IdempotencyService, ShipmentSyncService,
    and PostgreSQL audit tables with PII-masked Gemini NLU + hard policy guardrails.
    """

    def __init__(
        self,
        session: AsyncSession,
        tms_client: TMSClient,
        nlu_client: GeminiNLUClient,
        *,
        now_fn=None,
    ) -> None:
        self._session = session
        self._tms = tms_client
        self._nlu = nlu_client
        self._now_fn = now_fn
        self._convs = ConversationRepository(session)
        self._shipments = ShipmentRepository(session)
        self._timeline = TimelineRepository(session)
        self._sync = ShipmentSyncService(session, tms_client)

    def _now(self) -> datetime | None:
        return self._now_fn() if self._now_fn is not None else None

    def _valid_dates_csv(self) -> str:
        return ", ".join(d.isoformat() for d in valid_reattempt_dates(self._now()))

    async def _transition(
        self,
        conv: Conversation,
        to_state: ConversationState,
        *,
        trigger: str,
        detected_intent: str | None = None,
        note: str | None = None,
    ) -> None:
        src, dst = validate_transition(conv.state, to_state)
        conv.state = dst.value
        await self._convs.record_transition(
            conv.id,
            from_state=src.value,
            to_state=dst.value,
            trigger=trigger,
            detected_intent=detected_intent,
            note=note,
        )

    async def _record_tl(
        self,
        conv: Conversation,
        event_type: str,
        *,
        actor: str,
        description: str | None = None,
        metadata: dict[str, Any] | None = None,
        action_id: uuid.UUID | None = None,
        operation_id: uuid.UUID | None = None,
        source: str = "conversation",
    ) -> None:
        if conv.shipment_id is None:
            return
        await self._timeline.add_event_idempotent(
            shipment_id=conv.shipment_id,
            awb=conv.awb,
            source=source,
            actor=actor,
            event_type=event_type,
            occurred_at=datetime.now(tz=timezone.utc),
            description=description,
            metadata_sanitized=metadata,
            conversation_id=conv.id,
            action_id=action_id,
            operation_id=operation_id,
        )

    async def _emit_agent_message(
        self,
        conv: Conversation,
        text: str,
        *,
        fallback_text: str,
        language: str,
        intent: str | None = None,
        nlu_source: str | None = None,
        tms_confirmed: bool = False,
    ) -> str:
        safe_text, was_blocked = enforce_outbound_guardrails(
            text, fallback_text=fallback_text, tms_confirmed=tms_confirmed
        )
        if was_blocked:
            logger.warning(
                "Outbound guardrail replaced unsafe agent reply",
                extra={"conversation_id": str(conv.id), "awb": conv.awb},
            )
        msg = await self._convs.add_message(
            conv.id,
            role="agent",
            text=safe_text,
            language=language,
            intent=intent,
            nlu_source=nlu_source,
        )
        await self._record_tl(
            conv,
            "AGENT_RESPONSE",
            actor="ai",
            description=f"Agent replied ({intent or 'message'})",
            metadata={"message_seq": msg.seq_no, "language": language, "intent": intent},
        )
        return safe_text

    def _scrub_transient_address_pii(self, conv: Conversation) -> None:
        data = dict(conv.collected_data or {})
        data.pop("line1", None)
        data.pop("landmark", None)
        conv.collected_data = data

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def start_conversation(self, awb: str) -> tuple[Conversation, list[str]]:
        """Sync shipment/NDR context from TMS, persist conversation, and send greeting."""
        detail, _ = await self._sync.sync_shipment_detail(awb)
        shipment = await self._shipments.get_by_awb(awb)

        # Fetch open NDR event for reason_code & preferred language (if available).
        reason_code = "CUSTOMER_NOT_REACHABLE"
        preferred_language: str | None = shipment.preferred_language if shipment else None
        try:
            ndr_page = await self._tms.list_ndr_page(status="open", awb=awb, page=1, per_page=5)
            if ndr_page.data:
                ndr_event = ndr_page.data[0]
                reason_code = ndr_event.reason_code
                if ndr_event.customer and ndr_event.customer.preferred_language:
                    preferred_language = ndr_event.customer.preferred_language
                await self._sync.ingest_ndr_event(ndr_event, status="open")
        except TMSError as exc:
            logger.warning(
                "Could not fetch open NDR detail for opening message; using shipment detail",
                extra={"awb": awb, "error_type": type(exc).__name__},
            )
            for entry in detail.timeline:
                if entry.event == "DELIVERY_FAILED" and entry.detail:
                    reason_code = entry.detail
                    break

        language = normalize_language(preferred_language)
        city = detail.address.city if detail.address else (shipment.city if shipment else None)

        # Respect existing irreversible opt-out latch.
        is_opted_out = bool(detail.opted_out or (shipment and shipment.opted_out))
        if is_opted_out:
            conv = await self._convs.create(
                awb=awb,
                reason_code=reason_code,
                language=language,
                state=ConversationState.OPTED_OUT.value,
                status=ConversationStatus.OPTED_OUT.value,
                shipment_id=shipment.id if shipment else None,
                city=city,
                opted_out=True,
                outcome="opt_out",
                collected_data={"brand": detail.brand},
            )
            await self._convs.record_transition(
                conv.id,
                from_state=ConversationState.GREETING_SENT.value,
                to_state=ConversationState.OPTED_OUT.value,
                trigger="existing_opt_out_latch",
                note="Shipment already opted out; no outreach sent.",
            )
            await self._session.commit()
            return conv, []

        conv = await self._convs.create(
            awb=awb,
            reason_code=reason_code,
            language=language,
            state=ConversationState.GREETING_SENT.value,
            status=ConversationStatus.ACTIVE.value,
            shipment_id=shipment.id if shipment else None,
            city=city,
            opted_out=False,
            collected_data={"brand": detail.brand},
        )
        await self._record_tl(
            conv,
            "CONVERSATION_STARTED",
            actor="ai",
            description=f"Started rescue conversation for {reason_code}",
            metadata={"reason_code": reason_code, "language": language},
        )
        greeting_key = _REASON_GREETING_KEY.get(reason_code, "greeting_not_reachable")
        greeting = render_template(greeting_key, language, brand=detail.brand, awb=awb)
        sent = await self._emit_agent_message(
            conv,
            greeting,
            fallback_text=greeting,
            language=language,
            intent="greeting",
            nlu_source="template",
        )
        await self._convs.record_transition(
            conv.id,
            from_state=ConversationState.GREETING_SENT.value,
            to_state=ConversationState.GREETING_SENT.value,
            trigger="initial_outreach",
            note=f"Sent opening message for {reason_code}.",
        )
        await self._session.commit()
        return conv, [sent]

    async def process_customer_message(
        self,
        conversation_id: uuid.UUID,
        text: str,
    ) -> list[str]:
        """Process one customer turn deterministically and await all TMS write-backs."""
        conv = await self._convs.get_by_id_for_update(conversation_id)
        if conv is None:
            raise ConversationNotFoundError(f"Conversation '{conversation_id}' not found.")

        # Irreversible opt-out latch: check both conversation and shipment rows.
        shipment = await self._shipments.get_by_awb(conv.awb)
        if conv.opted_out or (shipment and shipment.opted_out):
            conv.opted_out = True
            conv.state = ConversationState.OPTED_OUT.value
            conv.status = ConversationStatus.OPTED_OUT.value
            await self._convs.add_message(
                conv.id,
                role="customer",
                text=text,
                language=conv.language,
                intent="suppressed_after_opt_out",
                nlu_source="policy",
            )
            await self._session.commit()
            return []

        nlu = await self._nlu.extract_intent(
            text,
            current_state=conv.state,
            current_language=conv.language,
            reason_code=conv.reason_code,
            today_str=today_ist(self._now()).isoformat(),
        )

        # Follow customer language dynamically (supports mid-conversation language switch!)
        lang = nlu.language
        conv.language = lang

        cust_msg = await self._convs.add_message(
            conv.id,
            role="customer",
            text=text,
            language=lang,
            intent=nlu.intent,
            nlu_source=nlu.source,
        )
        await self._record_tl(
            conv,
            "CUSTOMER_MESSAGE",
            actor="customer",
            description=f"Customer message ({nlu.intent})",
            metadata={"message_seq": cust_msg.seq_no, "language": lang, "intent": nlu.intent},
        )

        brand = str((conv.collected_data or {}).get("brand") or "your")

        # Global legal compliance: STOP ALWAYS overrides even active human control.
        if nlu.intent == "opt_out":
            return await self._handle_opt_out(conv, shipment, lang=lang)

        # M5 Human Takeover: pause AI responses, transitions, and write-backs while human controls chat.
        if conv.control_mode == "human":
            await self._session.commit()
            return []

        if nlu.intent == "abuse":
            return await self._handle_abuse(conv, lang=lang)

        if conv.state == ConversationState.CLOSED_POLITELY.value:
            await self._session.commit()
            return []

        if nlu.intent == "no_promise":
            return await self._handle_no_promise(conv, lang=lang, nlu=nlu)

        if nlu.intent == "off_topic":
            return await self._handle_off_topic(conv, brand=brand, lang=lang, nlu=nlu)

        # Confirmation states
        if conv.state == ConversationState.AWAITING_CONFIRMATION.value:
            if conv.pending_action_confirmed:
                # Another concurrent request already claimed this confirmation and is writing to TMS.
                await self._session.commit()
                return []
            if nlu.intent == "confirm":
                return await self._execute_pending_action(conv, shipment, lang=lang)
            if nlu.intent == "deny":
                return await self._handle_cancel_pending(conv, lang=lang)
            # Otherwise fall through so customer can supply a new date/address/etc.

        if conv.state == ConversationState.AWAITING_REFUSAL_CONFIRMATION.value:
            if conv.pending_action_confirmed:
                await self._session.commit()
                return []
            if nlu.intent in ("confirm", "rto"):
                return await self._queue_rto_confirmation(conv, lang=lang, reason=nlu.rto_reason)
            if nlu.intent == "deny":
                return await self._handle_cancel_pending(conv, lang=lang)

        # Pincode correction state
        if conv.state == ConversationState.AWAITING_PINCODE.value or nlu.intent == "provide_pincode":
            pin_cand = extract_pincode_candidate(text)
            if pin_cand:
                return await self._handle_pincode_or_address(
                    conv, text=text, lang=lang, intent=nlu.intent
                )

        # Workflow intents
        if nlu.intent == "address_update":
            return await self._handle_pincode_or_address(
                conv, text=text, lang=lang, intent=nlu.intent
            )
        if nlu.intent == "prepaid":
            return await self._handle_prepaid_request(conv, lang=lang)
        if nlu.intent == "rto":
            return await self._handle_rto_request(conv, lang=lang, reason=nlu.rto_reason)
        if nlu.intent == "reattempt":
            return await self._handle_reattempt_request(conv, lang=lang, nlu=nlu)

        # Fallback clarification for ambiguous replies
        reply = render_template("ask_clarify", lang, awb=conv.awb)
        sent = await self._emit_agent_message(
            conv,
            reply,
            fallback_text=reply,
            language=lang,
            intent="clarify",
            nlu_source=nlu.source,
        )
        await self._session.commit()
        return [sent]

    async def trigger_no_reply_reminder(self, conversation_id: uuid.UUID) -> list[str]:
        """Send at most one reminder when the customer does not reply, then escalate to ops."""
        conv = await self._convs.get_by_id_for_update(conversation_id)
        if conv is None:
            raise ConversationNotFoundError(f"Conversation '{conversation_id}' not found.")

        shipment = await self._shipments.get_by_awb(conv.awb)
        if conv.opted_out or (shipment and shipment.opted_out):
            return []
        if conv.control_mode == "human":
            # Pause automated reminders while a human operator owns the conversation.
            return []
        if conv.status != ConversationStatus.ACTIVE.value:
            return []

        lang = conv.language
        brand = str((conv.collected_data or {}).get("brand") or "your")

        if conv.reminder_count == 0:
            conv.reminder_count = 1
            msg = render_template("reminder", lang, brand=brand, awb=conv.awb)
            sent = await self._emit_agent_message(
                conv,
                msg,
                fallback_text=msg,
                language=lang,
                intent="reminder",
                nlu_source="policy",
            )
            rem_action = await self._convs.record_action(
                conv.id,
                awb=conv.awb,
                shipment_id=conv.shipment_id,
                action_type="reminder_sent",
                status="succeeded",
                payload={"reminder_no": 1},
                completed=True,
            )
            await self._record_tl(
                conv,
                "REMINDER_SENT",
                actor="ai",
                description="Sent single no-reply reminder",
                metadata={"reminder_no": 1},
                action_id=rem_action.id,
            )
            await self._transition(
                conv,
                ConversationState.AWAITING_REMINDER_REPLY,
                trigger="no_reply_reminder",
                note="Sent single reminder; next unanswered tick escalates to ops.",
            )
            await self._session.commit()
            return [sent]

        # Already reminded once — NEVER spam; hand off to Gurugram NDR desk.
        conv.status = ConversationStatus.ESCALATED.value
        conv.outcome = "escalated_no_reply"
        conv.closed_at = datetime.now(tz=timezone.utc)
        self._scrub_transient_address_pii(conv)
        esc_action = await self._convs.record_action(
            conv.id,
            awb=conv.awb,
            shipment_id=conv.shipment_id,
            action_type="escalate_ops",
            status="succeeded",
            payload={"reason": "no_reply_after_single_reminder"},
            completed=True,
        )
        await self._record_tl(
            conv,
            "ESCALATED_TO_OPS",
            actor="system",
            description="No reply after single reminder; escalated to ops desk",
            action_id=esc_action.id,
        )
        await self._transition(
            conv,
            ConversationState.ESCALATED_OPS,
            trigger="no_reply_escalated",
            note="No reply after 1 reminder; escalated to ops desk.",
        )
        await self._session.commit()
        return []

    # ------------------------------------------------------------------
    # Handlers
    # ------------------------------------------------------------------

    async def _handle_opt_out(
        self,
        conv: Conversation,
        shipment,
        *,
        lang: str,
    ) -> list[str]:
        # Set irreversible local latch BEFORE calling TMS so even a TMS outage stops messaging.
        conv.opted_out = True
        conv.status = ConversationStatus.OPTED_OUT.value
        conv.outcome = "opt_out"
        conv.pending_action = None
        conv.pending_action_confirmed = False
        conv.closed_at = datetime.now(tz=timezone.utc)
        self._scrub_transient_address_pii(conv)
        await self._shipments.mark_opted_out(conv.awb)

        tms_confirmed = False
        action_status = "succeeded"
        idem_key = None
        op_uuid: uuid.UUID | None = None
        err_msg = None
        res_summary = None
        await self._record_tl(
            conv,
            "TMS_WRITE_INITIATED",
            actor="system",
            description="Initiated TMS opt-out write",
            metadata={"operation_type": "opt_out"},
        )
        try:
            res = await self._tms.opt_out(
                conv.awb,
                shipment_id=shipment.id if shipment else None,
            )
            tms_confirmed = True
            idem_key = res.idempotency_key
            op_uuid = uuid.UUID(res.operation_id) if res.operation_id else None
            res_summary = sanitize_for_logging(res.response_data)
        except TMSWriteUncertainError as exc:
            action_status = "uncertain"
            idem_key = exc.idempotency_key
            op_uuid = uuid.UUID(exc.operation_id) if exc.operation_id else None
            err_msg = str(exc)
        except TMSError as exc:
            action_status = "failed"
            err_msg = exc.message

        opt_action = await self._convs.record_action(
            conv.id,
            awb=conv.awb,
            shipment_id=conv.shipment_id,
            action_type="opt_out",
            status=action_status,
            idempotency_key=idem_key,
            payload={},
            result_summary=res_summary,
            error_message=err_msg,
            completed=tms_confirmed,
        )
        await self._record_tl(
            conv,
            "CUSTOMER_OPTED_OUT",
            actor="customer",
            description=f"Customer sent STOP (TMS status: {action_status})",
            metadata={"tms_status": action_status, "idempotency_key": idem_key},
            action_id=opt_action.id,
            operation_id=op_uuid,
        )
        if not tms_confirmed:
            await self._record_tl(
                conv,
                "TMS_WRITE_UNCERTAIN" if action_status == "uncertain" else "TMS_WRITE_FAILED",
                actor="system",
                description=f"TMS opt-out {action_status}; local STOP latch active",
                metadata={"operation_type": "opt_out", "idempotency_key": idem_key},
                action_id=opt_action.id,
                operation_id=op_uuid,
            )
        await self._transition(
            conv,
            ConversationState.OPTED_OUT,
            trigger="stop_command",
            detected_intent="opt_out",
            note=f"TMS opt-out status={action_status}",
        )
        msg_key = "opt_out_confirmed" if tms_confirmed else "opt_out_local_only"
        reply = render_template(msg_key, lang, awb=conv.awb)
        sent = await self._emit_agent_message(
            conv,
            reply,
            fallback_text=reply,
            language=lang,
            intent="opt_out",
            nlu_source="policy",
            tms_confirmed=tms_confirmed,
        )
        await self._session.commit()
        return [sent]

    async def _handle_abuse(self, conv: Conversation, *, lang: str) -> list[str]:
        conv.status = ConversationStatus.CLOSED.value
        conv.outcome = "close_politely"
        conv.pending_action = None
        conv.closed_at = datetime.now(tz=timezone.utc)
        self._scrub_transient_address_pii(conv)
        await self._record_tl(
            conv,
            "CONVERSATION_CLOSED_POLITELY",
            actor="ai",
            description="Closed conversation politely due to abusive message; no write-back",
        )
        await self._transition(
            conv,
            ConversationState.CLOSED_POLITELY,
            trigger="abusive_message",
            detected_intent="abuse",
            note="Ended politely with no TMS write-back.",
        )
        reply = render_template("close_politely", lang, awb=conv.awb)
        sent = await self._emit_agent_message(
            conv, reply, fallback_text=reply, language=lang, intent="abuse", nlu_source="policy"
        )
        await self._session.commit()
        return [sent]

    async def _handle_no_promise(
        self, conv: Conversation, *, lang: str, nlu: IntentExtraction
    ) -> list[str]:
        conv.outcome = conv.outcome or "no_promise"
        fallback = render_template("no_promise", lang)
        sent = await self._emit_agent_message(
            conv,
            fallback,
            fallback_text=fallback,
            language=lang,
            intent="no_promise",
            nlu_source=nlu.source,
        )
        await self._session.commit()
        return [sent]

    async def _handle_off_topic(
        self, conv: Conversation, *, brand: str, lang: str, nlu: IntentExtraction
    ) -> list[str]:
        fallback = render_template("redirect", lang, brand=brand, awb=conv.awb)
        candidate = nlu.reply_draft if (nlu.source == "gemini" and nlu.reply_draft) else fallback
        sent = await self._emit_agent_message(
            conv,
            candidate,
            fallback_text=fallback,
            language=lang,
            intent="off_topic",
            nlu_source=nlu.source,
        )
        await self._session.commit()
        return [sent]

    async def _handle_cancel_pending(self, conv: Conversation, *, lang: str) -> list[str]:
        conv.pending_action = None
        conv.pending_action_confirmed = False
        await self._transition(
            conv,
            ConversationState.GREETING_SENT,
            trigger="customer_cancelled_pending",
            detected_intent="deny",
        )
        reply = render_template("cancelled_pending", lang, awb=conv.awb)
        sent = await self._emit_agent_message(
            conv, reply, fallback_text=reply, language=lang, intent="deny", nlu_source="policy"
        )
        await self._session.commit()
        return [sent]

    async def _handle_reattempt_request(
        self,
        conv: Conversation,
        *,
        lang: str,
        nlu: IntentExtraction,
    ) -> list[str]:
        data = dict(conv.collected_data or {})
        raw_date = nlu.explicit_date or data.get("date")
        slot = validate_slot(nlu.slot) or validate_slot(data.get("slot"))

        if raw_date:
            date_check = validate_reattempt_date(raw_date, now=self._now())
            if not date_check.valid:
                data.pop("date", None)
                conv.collected_data = data
                await self._transition(
                    conv,
                    ConversationState.AWAITING_SLOT,
                    trigger="invalid_reattempt_date",
                    detected_intent="reattempt",
                    note=f"Rejected date reason={date_check.reason}",
                )
                await self._record_tl(
                    conv,
                    "DELIVERY_SLOT_REJECTED",
                    actor="system",
                    description=f"Rejected reattempt date ({date_check.reason})",
                    metadata={"reason": date_check.reason},
                )
                tmpl_key = "sunday_rejected" if date_check.reason == "sunday" else "date_out_of_range"
                reply = render_template(
                    tmpl_key,
                    lang,
                    bad_date=date_check.date_str or raw_date,
                    valid_dates=self._valid_dates_csv(),
                )
                sent = await self._emit_agent_message(
                    conv,
                    reply,
                    fallback_text=reply,
                    language=lang,
                    intent="reattempt",
                    nlu_source=nlu.source,
                )
                await self._session.commit()
                return [sent]
            data["date"] = date_check.date_str
            if nlu.day_offset is not None:
                data["day_offset"] = nlu.day_offset

        if slot:
            data["slot"] = slot
        conv.collected_data = data

        if not (data.get("date") and data.get("slot")):
            await self._transition(
                conv,
                ConversationState.AWAITING_SLOT,
                trigger="collect_slot",
                detected_intent="reattempt",
            )
            reply = render_template("ask_slot", lang, valid_dates=self._valid_dates_csv())
            sent = await self._emit_agent_message(
                conv, reply, fallback_text=reply, language=lang, intent="reattempt", nlu_source=nlu.source
            )
            await self._session.commit()
            return [sent]

        conv.pending_action = "reattempt"
        conv.pending_action_confirmed = False
        await self._record_tl(
            conv,
            "DELIVERY_SLOT_VALIDATED",
            actor="system",
            description=f"Validated delivery slot {data['date']} ({data['slot']})",
            metadata={"date": data["date"], "slot": data["slot"]},
        )
        await self._transition(
            conv,
            ConversationState.AWAITING_CONFIRMATION,
            trigger="propose_reattempt",
            detected_intent="reattempt",
            note=f"Proposed reattempt {data['date']} {data['slot']}",
        )
        reply = render_template(
            "confirm_reattempt", lang, awb=conv.awb, date=data["date"], slot=data["slot"]
        )
        sent = await self._emit_agent_message(
            conv, reply, fallback_text=reply, language=lang, intent="reattempt", nlu_source=nlu.source
        )
        await self._session.commit()
        return [sent]

    async def _handle_pincode_or_address(
        self,
        conv: Conversation,
        *,
        text: str,
        lang: str,
        intent: str,
    ) -> list[str]:
        parsed = extract_address_locally(text)
        data = dict(conv.collected_data or {})

        if parsed.line1 and not (intent == "provide_pincode" and data.get("line1")):
            data["line1"] = parsed.line1
        if parsed.landmark and not (intent == "provide_pincode" and data.get("landmark")):
            data["landmark"] = parsed.landmark

        # Validate pincode candidate (syntactic + real TMS serviceability call!)
        pin_candidate = parsed.raw_pincode_candidate
        if pin_candidate:
            if not is_valid_pincode_syntax(pin_candidate):
                await self._convs.record_action(
                    conv.id,
                    awb=conv.awb,
                    shipment_id=conv.shipment_id,
                    action_type="pincode_check",
                    status="rejected",
                    payload={"pincode": pin_candidate},
                    result_summary={"valid": False, "serviceable": False, "reason": "syntax"},
                    completed=True,
                )
                data.pop("pincode", None)
                data["pincode_verified"] = False
                conv.collected_data = data
                await self._transition(
                    conv,
                    ConversationState.AWAITING_PINCODE,
                    trigger="invalid_pincode_syntax",
                    detected_intent=intent,
                    note=f"Rejected pincode {pin_candidate}",
                )
                await self._record_tl(
                    conv,
                    "PINCODE_REJECTED",
                    actor="system",
                    description=f"Rejected invalid pincode syntax ({pin_candidate})",
                    metadata={"pincode": pin_candidate, "reason": "syntax"},
                )
                reply = render_template("pincode_rejected", lang, pincode=pin_candidate)
                sent = await self._emit_agent_message(
                    conv, reply, fallback_text=reply, language=lang, intent=intent, nlu_source="policy"
                )
                await self._session.commit()
                return [sent]

            try:
                svc = await self._tms.check_pincode(pin_candidate)
            except TMSError as exc:
                await self._convs.record_action(
                    conv.id,
                    awb=conv.awb,
                    shipment_id=conv.shipment_id,
                    action_type="pincode_check",
                    status="failed",
                    payload={"pincode": pin_candidate},
                    error_message=exc.message,
                )
                reply = render_template("write_failed", lang)
                sent = await self._emit_agent_message(
                    conv, reply, fallback_text=reply, language=lang, intent=intent, nlu_source="policy"
                )
                await self._session.commit()
                return [sent]

            await self._convs.record_action(
                conv.id,
                awb=conv.awb,
                shipment_id=conv.shipment_id,
                action_type="pincode_check",
                status="succeeded" if (svc.valid and svc.serviceable) else "rejected",
                payload={"pincode": pin_candidate},
                result_summary={"valid": svc.valid, "serviceable": svc.serviceable},
                completed=True,
            )
            if not (svc.valid and svc.serviceable):
                data.pop("pincode", None)
                data["pincode_verified"] = False
                conv.collected_data = data
                await self._transition(
                    conv,
                    ConversationState.AWAITING_PINCODE,
                    trigger="pincode_unserviceable",
                    detected_intent=intent,
                    note=f"TMS rejected pincode {pin_candidate}",
                )
                await self._record_tl(
                    conv,
                    "PINCODE_REJECTED",
                    actor="system",
                    description=f"TMS rejected unserviceable pincode ({pin_candidate})",
                    metadata={"pincode": pin_candidate, "serviceable": svc.serviceable, "valid": svc.valid},
                )
                reply = render_template("pincode_rejected", lang, pincode=pin_candidate)
                sent = await self._emit_agent_message(
                    conv, reply, fallback_text=reply, language=lang, intent=intent, nlu_source="policy"
                )
                await self._session.commit()
                return [sent]

            data["pincode"] = pin_candidate
            data["pincode_verified"] = True

        conv.collected_data = data

        if not has_complete_address(data.get("line1"), data.get("landmark"), data.get("pincode")):
            await self._transition(
                conv,
                ConversationState.AWAITING_ADDRESS,
                trigger="collect_address",
                detected_intent=intent,
            )
            reply = render_template("ask_address", lang)
            sent = await self._emit_agent_message(
                conv, reply, fallback_text=reply, language=lang, intent=intent, nlu_source="policy"
            )
            await self._session.commit()
            return [sent]

        # Mandatory confirmation BEFORE address write-back
        conv.pending_action = "address_update"
        conv.pending_action_confirmed = False
        await self._record_tl(
            conv,
            "ADDRESS_VALIDATED",
            actor="system",
            description=f"Validated address update for pincode {data['pincode']} (street redacted)",
            metadata={"city": conv.city, "pincode": data["pincode"], "pincode_verified": True},
        )
        await self._transition(
            conv,
            ConversationState.AWAITING_CONFIRMATION,
            trigger="propose_address_update",
            detected_intent=intent,
            note=f"Awaiting confirmation for pincode {data['pincode']}",
        )
        reply = render_template(
            "confirm_address",
            lang,
            awb=conv.awb,
            line1=data["line1"],
            landmark=data["landmark"],
            city=conv.city or "",
            pincode=data["pincode"],
        )
        sent = await self._emit_agent_message(
            conv, reply, fallback_text=reply, language=lang, intent=intent, nlu_source="policy"
        )
        await self._session.commit()
        return [sent]

    async def _handle_prepaid_request(self, conv: Conversation, *, lang: str) -> list[str]:
        conv.pending_action = "prepaid"
        conv.pending_action_confirmed = False
        await self._transition(
            conv,
            ConversationState.AWAITING_CONFIRMATION,
            trigger="propose_prepaid",
            detected_intent="prepaid",
        )
        reply = render_template("confirm_prepaid", lang, awb=conv.awb)
        sent = await self._emit_agent_message(
            conv, reply, fallback_text=reply, language=lang, intent="prepaid", nlu_source="policy"
        )
        await self._session.commit()
        return [sent]

    async def _handle_rto_request(
        self, conv: Conversation, *, lang: str, reason: str | None
    ) -> list[str]:
        data = dict(conv.collected_data or {})
        data["rto_reason"] = reason or "Customer refused delivery"
        conv.collected_data = data
        conv.pending_action = "rto"
        conv.pending_action_confirmed = False
        await self._transition(
            conv,
            ConversationState.AWAITING_REFUSAL_CONFIRMATION,
            trigger="refusal_detected",
            detected_intent="rto",
            note=data["rto_reason"],
        )
        reply = render_template("ask_refusal_confirm", lang, awb=conv.awb)
        sent = await self._emit_agent_message(
            conv, reply, fallback_text=reply, language=lang, intent="rto", nlu_source="policy"
        )
        await self._session.commit()
        return [sent]

    async def _queue_rto_confirmation(
        self, conv: Conversation, *, lang: str, reason: str | None
    ) -> list[str]:
        # Second explicit refusal/confirmation inside AWAITING_REFUSAL_CONFIRMATION executes RTO!
        data = dict(conv.collected_data or {})
        if reason:
            data["rto_reason"] = reason
            conv.collected_data = data
        conv.pending_action = "rto"
        shipment = await self._shipments.get_by_awb(conv.awb)
        return await self._execute_pending_action(conv, shipment, lang=lang)

    async def _execute_pending_action(
        self,
        conv: Conversation,
        shipment,
        *,
        lang: str,
    ) -> list[str]:
        pending = conv.pending_action
        data = dict(conv.collected_data or {})
        if not pending:
            reply = render_template("ask_clarify", lang, awb=conv.awb)
            sent = await self._emit_agent_message(
                conv, reply, fallback_text=reply, language=lang, intent="clarify", nlu_source="policy"
            )
            await self._session.commit()
            return [sent]

        conv.pending_action_confirmed = True
        # Flush before TMSClient commits IN_FLIGHT so concurrent turns immediately see it claimed.
        await self._session.flush()
        shipment_id = shipment.id if shipment else None
        await self._record_tl(
            conv,
            "CUSTOMER_CONFIRMED",
            actor="customer",
            description=f"Customer confirmed {pending}",
            metadata={"action_type": pending},
        )
        await self._record_tl(
            conv,
            "TMS_WRITE_INITIATED",
            actor="system",
            description=f"Initiated TMS write for {pending}",
            metadata={"operation_type": pending},
        )
        payload: dict[str, Any] = {}
        try:
            if pending == "reattempt":
                date_check = validate_reattempt_date(data.get("date", ""), now=self._now())
                slot = validate_slot(data.get("slot"))
                if not date_check.valid or not slot:
                    conv.pending_action = None
                    await self._transition(
                        conv, ConversationState.AWAITING_SLOT, trigger="reattempt_revalidation_failed"
                    )
                    reply = render_template("ask_slot", lang, valid_dates=self._valid_dates_csv())
                    sent = await self._emit_agent_message(
                        conv, reply, fallback_text=reply, language=lang, intent="reattempt", nlu_source="policy"
                    )
                    await self._session.commit()
                    return [sent]
                payload = {"date": date_check.date_str, "slot": slot, "note": "Customer confirmed via NDR Rescue"}
                res = await self._tms.schedule_reattempt(
                    conv.awb,
                    TMSReattemptRequest(**payload),
                    shipment_id=shipment_id,
                )
                reply = render_template("confirmed_reattempt", lang, awb=conv.awb, date=date_check.date_str, slot=slot)
                new_shipment_status = "reattempt_scheduled"

            elif pending == "address_update":
                if not data.get("pincode_verified"):
                    await self._transition(
                        conv, ConversationState.AWAITING_PINCODE, trigger="pincode_not_verified"
                    )
                    reply = render_template("ask_address", lang)
                    sent = await self._emit_agent_message(
                        conv, reply, fallback_text=reply, language=lang, intent="address_update", nlu_source="policy"
                    )
                    await self._session.commit()
                    return [sent]
                if not (conv.city and conv.city.strip()):
                    await self._transition(
                        conv, ConversationState.AWAITING_ADDRESS, trigger="city_missing"
                    )
                    reply = render_template("ask_address", lang)
                    sent = await self._emit_agent_message(
                        conv, reply, fallback_text=reply, language=lang, intent="address_update", nlu_source="policy"
                    )
                    await self._session.commit()
                    return [sent]
                payload = {
                    "line1": str(data["line1"]),
                    "landmark": str(data["landmark"]),
                    "city": conv.city.strip(),
                    "pincode": str(data["pincode"]),
                }
                res = await self._tms.update_address(
                    conv.awb,
                    TMSAddressUpdateRequest(**payload),
                    shipment_id=shipment_id,
                )
                reply = render_template("confirmed_address", lang, awb=conv.awb, pincode=data["pincode"])
                new_shipment_status = "address_updated"

            elif pending == "prepaid":
                payload = {"mode": "prepaid"}
                res = await self._tms.switch_to_prepaid(conv.awb, shipment_id=shipment_id)
                reply = render_template("confirmed_prepaid", lang, awb=conv.awb)
                new_shipment_status = "prepaid_link_sent"

            elif pending == "rto":
                payload = {"reason": str(data.get("rto_reason") or "Customer refused delivery")}
                res = await self._tms.request_rto(
                    conv.awb,
                    TMSRTORequest(**payload),
                    shipment_id=shipment_id,
                )
                reply = render_template("confirmed_rto", lang, awb=conv.awb)
                new_shipment_status = "rto_requested"

            else:
                raise ValueError(f"Unsupported pending action: {pending}")

        except TMSWriteUncertainError as exc:
            op_uuid = uuid.UUID(exc.operation_id) if exc.operation_id else None
            act = await self._convs.record_action(
                conv.id,
                awb=conv.awb,
                shipment_id=shipment_id,
                action_type=pending,
                status="uncertain",
                idempotency_key=exc.idempotency_key,
                payload=payload,
                error_message=str(exc),
            )
            await self._record_tl(
                conv,
                "TMS_WRITE_UNCERTAIN",
                actor="system",
                description=f"TMS write uncertain for {pending}; needs verification",
                metadata={"operation_type": pending, "idempotency_key": exc.idempotency_key},
                action_id=act.id,
                operation_id=op_uuid,
            )
            await self._transition(
                conv,
                ConversationState.WRITE_FAILED,
                trigger="tms_write_uncertain",
                detected_intent="confirm",
                note=exc.verification_note or str(exc),
            )
            fail_reply = render_template("write_failed", lang)
            sent = await self._emit_agent_message(
                conv,
                fail_reply,
                fallback_text=fail_reply,
                language=lang,
                intent=pending,
                nlu_source="policy",
                tms_confirmed=False,
            )
            await self._session.commit()
            return [sent]

        except TMSError as exc:
            act = await self._convs.record_action(
                conv.id,
                awb=conv.awb,
                shipment_id=shipment_id,
                action_type=pending,
                status="failed",
                payload=payload,
                error_message=exc.message,
            )
            await self._record_tl(
                conv,
                "TMS_WRITE_FAILED",
                actor="system",
                description=f"TMS write failed for {pending} ({type(exc).__name__})",
                metadata={"operation_type": pending, "error_type": type(exc).__name__},
                action_id=act.id,
            )
            await self._transition(
                conv,
                ConversationState.WRITE_FAILED,
                trigger="tms_write_failed",
                detected_intent="confirm",
                note=exc.message,
            )
            fail_reply = render_template("write_failed", lang)
            sent = await self._emit_agent_message(
                conv,
                fail_reply,
                fallback_text=fail_reply,
                language=lang,
                intent=pending,
                nlu_source="policy",
                tms_confirmed=False,
            )
            await self._session.commit()
            return [sent]

        # TMS CONFIRMED! Record success, update shipment, scrub transient address PII.
        op_uuid = uuid.UUID(res.operation_id) if res.operation_id else None
        payment_link_issued = bool(res.response_data.get("payment_link")) if pending == "prepaid" else False
        act = await self._convs.record_action(
            conv.id,
            awb=conv.awb,
            shipment_id=shipment_id,
            action_type=pending,
            status="succeeded",
            idempotency_key=res.idempotency_key,
            payload=payload,
            result_summary={
                "http_status": res.http_status,
                "deduplicated": res.deduplicated,
                "verified_via_get": res.verified_via_get,
                "payment_link_issued": payment_link_issued if pending == "prepaid" else None,
            },
            completed=True,
        )
        if shipment is not None:
            shipment.status = new_shipment_status
            if pending == "address_update" and data.get("pincode"):
                shipment.pincode = str(data["pincode"])
            if pending == "prepaid":
                shipment.payment_mode = "PREPAID_PENDING"
            await self._record_tl(
                conv,
                "TMS_WRITE_COMPLETED",
                actor="system",
                description=f"Confirmed {pending} via TMS",
                metadata={
                    "operation_type": pending,
                    "idempotency_key": res.idempotency_key,
                    "deduplicated": res.deduplicated,
                    "verified_via_get": res.verified_via_get,
                },
                action_id=act.id,
                operation_id=op_uuid,
            )
            if pending == "prepaid":
                await self._record_tl(
                    conv,
                    "PAYMENT_LINK_GENERATED",
                    actor="system",
                    description="Prepaid payment link requested via TMS ([REDACTED_URL])",
                    metadata={
                        "payment_link_issued": payment_link_issued,
                        "idempotency_key": res.idempotency_key,
                    },
                    action_id=act.id,
                    operation_id=op_uuid,
                )
            elif pending == "rto":
                await self._record_tl(
                    conv,
                    "RTO_MARKED",
                    actor="system",
                    description="Shipment marked for RTO after customer confirmation",
                    metadata={"idempotency_key": res.idempotency_key},
                    action_id=act.id,
                    operation_id=op_uuid,
                )

        conv.outcome = pending
        conv.status = ConversationStatus.RESOLVED.value
        conv.closed_at = datetime.now(tz=timezone.utc)
        conv.pending_action = None
        if pending == "address_update":
            self._scrub_transient_address_pii(conv)
        await self._transition(
            conv,
            ConversationState.RESOLVED,
            trigger="tms_write_confirmed",
            detected_intent="confirm",
            note=f"Confirmed {pending} ({res.idempotency_key})",
        )
        sent = await self._emit_agent_message(
            conv,
            reply,
            fallback_text=reply,
            language=lang,
            intent=pending,
            nlu_source="policy",
            tms_confirmed=True,
        )
        await self._session.commit()
        return [sent]
