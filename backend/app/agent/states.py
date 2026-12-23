from __future__ import annotations

from app.db.models.conversation import ConversationState

S = ConversationState

# Explicit deterministic transition table.
# OPTED_OUT, CLOSED_POLITELY, and RESOLVED are terminal states.
ALLOWED_TRANSITIONS: dict[ConversationState, frozenset[ConversationState]] = {
    S.GREETING_SENT: frozenset(
        {
            S.GREETING_SENT,
            S.AWAITING_REMINDER_REPLY,
            S.AWAITING_SLOT,
            S.AWAITING_ADDRESS,
            S.AWAITING_PINCODE,
            S.AWAITING_REFUSAL_CONFIRMATION,
            S.AWAITING_CONFIRMATION,
            S.OPTED_OUT,
            S.CLOSED_POLITELY,
            S.ESCALATED_OPS,
        }
    ),
    S.AWAITING_REMINDER_REPLY: frozenset(
        {
            S.AWAITING_REMINDER_REPLY,
            S.AWAITING_SLOT,
            S.AWAITING_ADDRESS,
            S.AWAITING_PINCODE,
            S.AWAITING_REFUSAL_CONFIRMATION,
            S.AWAITING_CONFIRMATION,
            S.OPTED_OUT,
            S.CLOSED_POLITELY,
            S.ESCALATED_OPS,
        }
    ),
    S.AWAITING_SLOT: frozenset(
        {
            S.AWAITING_SLOT,
            S.AWAITING_ADDRESS,
            S.AWAITING_PINCODE,
            S.AWAITING_REFUSAL_CONFIRMATION,
            S.AWAITING_CONFIRMATION,
            S.OPTED_OUT,
            S.CLOSED_POLITELY,
            S.ESCALATED_OPS,
        }
    ),
    S.AWAITING_ADDRESS: frozenset(
        {
            S.AWAITING_ADDRESS,
            S.AWAITING_PINCODE,
            S.AWAITING_SLOT,
            S.AWAITING_REFUSAL_CONFIRMATION,
            S.AWAITING_CONFIRMATION,
            S.OPTED_OUT,
            S.CLOSED_POLITELY,
            S.ESCALATED_OPS,
        }
    ),
    S.AWAITING_PINCODE: frozenset(
        {
            S.AWAITING_PINCODE,
            S.AWAITING_ADDRESS,
            S.AWAITING_SLOT,
            S.AWAITING_REFUSAL_CONFIRMATION,
            S.AWAITING_CONFIRMATION,
            S.OPTED_OUT,
            S.CLOSED_POLITELY,
            S.ESCALATED_OPS,
        }
    ),
    S.AWAITING_REFUSAL_CONFIRMATION: frozenset(
        {
            S.AWAITING_REFUSAL_CONFIRMATION,
            S.GREETING_SENT,
            S.AWAITING_CONFIRMATION,
            S.AWAITING_SLOT,
            S.AWAITING_ADDRESS,
            S.AWAITING_PINCODE,
            S.RESOLVED,
            S.WRITE_FAILED,
            S.OPTED_OUT,
            S.CLOSED_POLITELY,
            S.ESCALATED_OPS,
        }
    ),
    S.AWAITING_CONFIRMATION: frozenset(
        {
            S.AWAITING_CONFIRMATION,
            S.GREETING_SENT,
            S.AWAITING_SLOT,
            S.AWAITING_ADDRESS,
            S.AWAITING_PINCODE,
            S.AWAITING_REFUSAL_CONFIRMATION,
            S.RESOLVED,
            S.WRITE_FAILED,
            S.OPTED_OUT,
            S.CLOSED_POLITELY,
            S.ESCALATED_OPS,
        }
    ),
    S.WRITE_FAILED: frozenset(
        {
            S.WRITE_FAILED,
            S.AWAITING_CONFIRMATION,
            S.RESOLVED,
            S.OPTED_OUT,
            S.CLOSED_POLITELY,
            S.ESCALATED_OPS,
        }
    ),
    S.ESCALATED_OPS: frozenset({S.ESCALATED_OPS, S.OPTED_OUT}),
    S.RESOLVED: frozenset({S.RESOLVED, S.OPTED_OUT}),
    S.CLOSED_POLITELY: frozenset({S.CLOSED_POLITELY, S.OPTED_OUT}),
    S.OPTED_OUT: frozenset({S.OPTED_OUT}),
}


TERMINAL_STATES = frozenset(
    {S.RESOLVED, S.OPTED_OUT, S.CLOSED_POLITELY, S.ESCALATED_OPS}
)


def validate_transition(
    from_state: ConversationState | str,
    to_state: ConversationState | str,
) -> tuple[ConversationState, ConversationState]:
    """Validate a deterministic state machine transition."""
    src = ConversationState(from_state)
    dst = ConversationState(to_state)
    allowed = ALLOWED_TRANSITIONS[src]
    if dst not in allowed:
        raise ValueError(f"Illegal conversation state transition: {src.value} -> {dst.value}")
    return src, dst
