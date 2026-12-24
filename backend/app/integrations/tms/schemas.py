from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class TMSCustomer(BaseModel):
    model_config = ConfigDict(extra="allow")

    name: str | None = None
    phone: str | None = None
    preferred_language: str | None = None


class TMSAddress(BaseModel):
    model_config = ConfigDict(extra="allow")

    line1: str | None = None
    landmark: str | None = None
    city: str | None = None
    pincode: str | None = None


class TMSItem(BaseModel):
    model_config = ConfigDict(extra="allow")

    sku: str | None = None
    name: str | None = None
    qty: int = 1


class TMSNDREvent(BaseModel):
    """Exact schema returned in `GET /v1/ndr` `data[]` items."""

    model_config = ConfigDict(extra="allow")

    ndr_id: str
    awb: str
    brand: str
    reason_code: str
    courier_remark: str | None = None
    attempt_no: int
    attempted_at: datetime
    payment_mode: str = "COD"
    payment_link: str | None = None
    cod_amount: float | int | None = None
    customer: TMSCustomer | None = None
    address: TMSAddress | None = None
    items: list[TMSItem] = Field(default_factory=list)


class TMSNDRPage(BaseModel):
    """Exact paginated envelope returned by `GET /v1/ndr`."""

    model_config = ConfigDict(extra="allow")

    data: list[TMSNDREvent] = Field(default_factory=list)
    page: int = 1
    per_page: int = 50
    total: int = 0
    next_page: int | None = None


class TMSTimelineEntry(BaseModel):
    """Exact schema returned inside `GET /v1/shipments/{awb}` `timeline[]`."""

    model_config = ConfigDict(extra="allow")

    at: datetime | None = None
    event: str
    detail: str | None = None


class TMSShipmentDetail(BaseModel):
    """Exact schema returned by `GET /v1/shipments/{awb}`."""

    model_config = ConfigDict(extra="allow")

    awb: str
    brand: str
    status: str
    payment_mode: str = "COD"
    payment_link: str | None = None
    cod_amount: float | int | None = None
    address: TMSAddress | None = None
    next_attempt: dict[str, Any] | str | None = None
    opted_out: bool = False
    timeline: list[TMSTimelineEntry] = Field(default_factory=list)


class TMSPincodeServiceability(BaseModel):
    """Exact schema returned by `GET /v1/pincodes/{pincode}`."""

    model_config = ConfigDict(extra="allow")

    pincode: str
    valid: bool
    serviceable: bool


class TMSReattemptRequest(BaseModel):
    date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    slot: Literal["morning", "afternoon", "evening"]
    note: str = ""


class TMSAddressUpdateRequest(BaseModel):
    line1: str = Field(..., min_length=1)
    landmark: str = ""
    city: str = Field(..., min_length=1)
    pincode: str = Field(..., min_length=5, max_length=10)


class TMSPaymentModeRequest(BaseModel):
    mode: Literal["prepaid"] = "prepaid"


class TMSRTORequest(BaseModel):
    reason: str = Field(..., min_length=1)


class TMSWriteResult(BaseModel):
    """Outcome wrapper for idempotent TMS write operations."""

    idempotency_key: str
    operation_id: str | None = None
    operation_type: str
    awb: str
    http_status: int | None = None
    response_data: dict[str, Any] = Field(default_factory=dict)
    deduplicated: bool = False
    verified_via_get: bool = False
    verification_note: str | None = None
