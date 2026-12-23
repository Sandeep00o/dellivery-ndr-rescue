"""Initial schema for shipments, NDR records, TMS operations, and timeline events.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-23
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "shipments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("awb", sa.String(length=64), nullable=False),
        sa.Column("brand", sa.String(length=120), nullable=False),
        sa.Column("status", sa.String(length=64), nullable=False, server_default="open"),
        sa.Column("payment_mode", sa.String(length=32), nullable=False, server_default="COD"),
        sa.Column("cod_amount", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("city", sa.String(length=120), nullable=True),
        sa.Column("pincode", sa.String(length=12), nullable=True),
        sa.Column("preferred_language", sa.String(length=16), nullable=True),
        sa.Column("customer_phone_hash", sa.String(length=64), nullable=True),
        sa.Column("customer_phone_masked", sa.String(length=24), nullable=True),
        sa.Column("opted_out", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("latest_attempt_no", sa.Integer(), nullable=True),
        sa.Column("items_summary", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.UniqueConstraint("awb", name="uq_shipments_awb"),
    )
    op.create_index("ix_shipments_awb", "shipments", ["awb"])
    op.create_index("ix_shipments_brand", "shipments", ["brand"])
    op.create_index("ix_shipments_status", "shipments", ["status"])
    op.create_index("ix_shipments_city", "shipments", ["city"])
    op.create_index("ix_shipments_pincode", "shipments", ["pincode"])
    op.create_index("ix_shipments_customer_phone_hash", "shipments", ["customer_phone_hash"])
    op.create_index("ix_shipments_status_updated", "shipments", ["status", "updated_at"])
    op.create_index("ix_shipments_brand_status", "shipments", ["brand", "status"])

    op.create_table(
        "ndr_records",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("ndr_id", sa.String(length=64), nullable=False),
        sa.Column(
            "shipment_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("shipments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("awb", sa.String(length=64), nullable=False),
        sa.Column("reason_code", sa.String(length=64), nullable=False),
        sa.Column("courier_remark", sa.Text(), nullable=True),
        sa.Column("attempt_no", sa.Integer(), nullable=False),
        sa.Column("attempted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="open"),
        sa.Column("raw_metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.UniqueConstraint("ndr_id", name="uq_ndr_records_ndr_id"),
    )
    op.create_index("ix_ndr_records_ndr_id", "ndr_records", ["ndr_id"])
    op.create_index("ix_ndr_records_shipment_id", "ndr_records", ["shipment_id"])
    op.create_index("ix_ndr_records_awb", "ndr_records", ["awb"])
    op.create_index("ix_ndr_records_reason_code", "ndr_records", ["reason_code"])
    op.create_index("ix_ndr_records_attempted_at", "ndr_records", ["attempted_at"])
    op.create_index("ix_ndr_records_status", "ndr_records", ["status"])
    op.create_index("ix_ndr_records_awb_attempt", "ndr_records", ["awb", "attempt_no"])
    op.create_index(
        "ix_ndr_records_status_attempted_at",
        "ndr_records",
        ["status", "attempted_at"],
    )

    op.create_table(
        "tms_operations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("operation_type", sa.String(length=64), nullable=False),
        sa.Column(
            "shipment_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("shipments.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("awb", sa.String(length=64), nullable=False),
        sa.Column("http_method", sa.String(length=10), nullable=False),
        sa.Column("endpoint_path", sa.String(length=255), nullable=False),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=False),
        sa.Column(
            "payload_sanitized",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_http_status", sa.Integer(), nullable=True),
        sa.Column("last_error_type", sa.String(length=120), nullable=True),
        sa.Column("last_error_message", sa.Text(), nullable=True),
        sa.Column("response_summary", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("verification_note", sa.Text(), nullable=True),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.UniqueConstraint("idempotency_key", name="uq_tms_operations_idempotency_key"),
    )
    op.create_index("ix_tms_operations_idempotency_key", "tms_operations", ["idempotency_key"])
    op.create_index("ix_tms_operations_operation_type", "tms_operations", ["operation_type"])
    op.create_index("ix_tms_operations_shipment_id", "tms_operations", ["shipment_id"])
    op.create_index("ix_tms_operations_awb", "tms_operations", ["awb"])
    op.create_index("ix_tms_operations_status", "tms_operations", ["status"])
    op.create_index("ix_tms_operations_awb_type", "tms_operations", ["awb", "operation_type"])
    op.create_index(
        "ix_tms_operations_status_next_retry",
        "tms_operations",
        ["status", "next_retry_at"],
    )

    op.create_table(
        "shipment_timeline_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "shipment_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("shipments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("awb", sa.String(length=64), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False, server_default="tms"),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("event_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("metadata_sanitized", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "shipment_id",
            "event_fingerprint",
            name="uq_timeline_shipment_event_fp",
        ),
    )
    op.create_index("ix_shipment_timeline_events_shipment_id", "shipment_timeline_events", ["shipment_id"])
    op.create_index("ix_shipment_timeline_events_awb", "shipment_timeline_events", ["awb"])
    op.create_index("ix_shipment_timeline_events_event_type", "shipment_timeline_events", ["event_type"])
    op.create_index("ix_shipment_timeline_events_occurred_at", "shipment_timeline_events", ["occurred_at"])
    op.create_index("ix_timeline_awb_occurred", "shipment_timeline_events", ["awb", "occurred_at"])


def downgrade() -> None:
    op.drop_table("shipment_timeline_events")
    op.drop_table("tms_operations")
    op.drop_table("ndr_records")
    op.drop_table("shipments")
