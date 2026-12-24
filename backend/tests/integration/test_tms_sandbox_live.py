from __future__ import annotations

import os

import pytest

from app.core.config import get_settings
from app.integrations.tms.client import TMSClient
from app.integrations.tms.exceptions import TMSAuthenticationError

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.getenv("RUN_TMS_INTEGRATION_TESTS", "").lower() != "true",
        reason="Set RUN_TMS_INTEGRATION_TESTS=true to call the live TMS sandbox.",
    ),
]


async def test_live_sandbox_auth_pagination_shipment_and_pincode() -> None:
    settings = get_settings()
    async with TMSClient(
        base_url=settings.tms_base_url,
        api_key=settings.tms_api_key.get_secret_value(),
        timeout_seconds=settings.tms_timeout_seconds,
    ) as client:
        page1 = await client.list_ndr_page(status="open", page=1, per_page=5)
        assert len(page1.data) == 5
        assert page1.next_page == 2

        page2 = await client.list_ndr_page(status="open", page=2, per_page=5)
        assert len(page2.data) == 5
        ids1 = {e.ndr_id for e in page1.data}
        ids2 = {e.ndr_id for e in page2.data}
        assert ids1.isdisjoint(ids2)

        sample = page1.data[0]
        detail = await client.get_shipment(sample.awb)
        assert detail.awb == sample.awb
        assert isinstance(detail.timeline, list)

        if sample.address and sample.address.pincode:
            pin = await client.check_pincode(sample.address.pincode)
            assert pin.pincode == sample.address.pincode

        empty_page = await client.list_ndr_page(status="open", page=9999, per_page=50)
        assert empty_page.data == []
        assert empty_page.next_page is None


async def test_live_sandbox_rejects_invalid_key() -> None:
    settings = get_settings()
    async with TMSClient(
        base_url=settings.tms_base_url,
        api_key="invalid-key-should-fail",
        timeout_seconds=settings.tms_timeout_seconds,
    ) as client:
        with pytest.raises(TMSAuthenticationError):
            await client.list_ndr_page(status="open", page=1, per_page=1)


async def test_live_sandbox_m4_writes_idempotency_and_timeline() -> None:
    """Create fresh synthetic sandbox NDRs and verify all 5 live TMS write endpoints."""
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    import httpx

    from app.integrations.tms.schemas import (
        TMSAddressUpdateRequest,
        TMSReattemptRequest,
        TMSRTORequest,
    )

    settings = get_settings()
    api_key = settings.tms_api_key.get_secret_value()
    ist = ZoneInfo("Asia/Kolkata")
    d = datetime.now(tz=ist).date() + timedelta(days=1)
    if d.weekday() == 6:
        d += timedelta(days=1)
    reattempt_date = d.isoformat()

    async with httpx.AsyncClient(
        base_url=settings.tms_base_url,
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=20.0,
    ) as raw:
        r1 = await raw.post(
            "/v1/sandbox/ndr",
            json={"reason_code": "CUSTOMER_NOT_REACHABLE", "language": "en", "customer_name": "Live M4 One"},
        )
        assert r1.status_code == 201
        awb1 = r1.json()["awb"]

        r2 = await raw.post(
            "/v1/sandbox/ndr",
            json={"reason_code": "CUSTOMER_REFUSED", "language": "en", "customer_name": "Live M4 Two"},
        )
        assert r2.status_code == 201
        awb2 = r2.json()["awb"]

    async with TMSClient(
        base_url=settings.tms_base_url,
        api_key=api_key,
        timeout_seconds=settings.tms_timeout_seconds,
    ) as client:
        # 1. Reattempt + exact idempotent replay
        re_req = TMSReattemptRequest(date=reattempt_date, slot="morning", note="Live M4 test")
        re1 = await client.schedule_reattempt(awb1, re_req)
        re2 = await client.schedule_reattempt(awb1, re_req, idempotency_key=re1.idempotency_key)
        assert re1.http_status == 200
        assert re2.http_status == 200
        assert re1.idempotency_key == re2.idempotency_key

        # 2. Address update
        addr_res = await client.update_address(
            awb1,
            TMSAddressUpdateRequest(
                line1="Flat 101 Live Test", landmark="Test Park", city="Mumbai", pincode="400013"
            ),
        )
        assert addr_res.http_status == 200

        # 3. COD -> prepaid (payment_mode="PREPAID_PENDING")
        pre_res = await client.switch_to_prepaid(awb1)
        assert pre_res.http_status == 200
        assert "prepaid" in str(pre_res.response_data.get("payment_mode", "")).lower()

        detail1 = await client.get_shipment(awb1)
        assert detail1.status == "REATTEMPT_SCHEDULED"
        assert "PREPAID" in detail1.payment_mode.upper()
        events1 = [e.event for e in detail1.timeline]
        assert "REATTEMPT_SCHEDULED" in events1
        assert "ADDRESS_UPDATED" in events1
        assert "PAYMENT_LINK_SENT" in events1
        # Confirm idempotent replay did NOT create duplicate REATTEMPT_SCHEDULED entries
        assert events1.count("REATTEMPT_SCHEDULED") == 1

        # 4. RTO + 5. Opt-out on fresh NDR #2
        rto_res = await client.request_rto(awb2, TMSRTORequest(reason="Live M4 refused"))
        assert rto_res.http_status == 200
        opt_res = await client.opt_out(awb2)
        assert opt_res.http_status == 200

        detail2 = await client.get_shipment(awb2)
        assert detail2.status == "RTO_CONFIRMED"
        assert detail2.opted_out is True
        events2 = [e.event for e in detail2.timeline]
        assert "RTO_CONFIRMED" in events2
        assert "CUSTOMER_OPTED_OUT" in events2
