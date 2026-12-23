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
