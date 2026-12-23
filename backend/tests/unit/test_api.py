from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx

from app.db.database import get_db_session
from app.main import create_app


def _make_fake_shipment(awb: str = "DLV100") -> SimpleNamespace:
    now = datetime.now(tz=timezone.utc)
    return SimpleNamespace(
        awb=awb,
        brand="Wakefit",
        status="NDR",
        payment_mode="COD",
        cod_amount=Decimal("499.00"),
        city="Mumbai",
        pincode="400013",
        preferred_language="hi",
        customer_phone_masked="********21",
        opted_out=False,
        latest_attempt_no=1,
        items_summary=[{"sku": "SKU1", "name": "Kurta", "qty": 1}],
        last_synced_at=now,
        created_at=now,
        updated_at=now,
    )


# 13. Health endpoint
async def test_health_endpoint_ok() -> None:
    app = create_app()
    fake_session = AsyncMock()
    fake_session.execute = AsyncMock(return_value=1)

    async def override_session():
        yield fake_session

    app.dependency_overrides[get_db_session] = override_session
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/health")

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert "tms_api_key" not in body  # Never expose secrets


async def test_health_endpoint_degraded_when_db_down() -> None:
    app = create_app()
    fake_session = AsyncMock()
    fake_session.execute = AsyncMock(side_effect=RuntimeError("db down"))

    async def override_session():
        yield fake_session

    app.dependency_overrides[get_db_session] = override_session
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/health")

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["database"] == "unavailable"


# 14. Shipment retrieval endpoints
async def test_shipments_list_detail_and_timeline(monkeypatch) -> None:
    app = create_app()
    fake_session = AsyncMock()
    now = datetime.now(tz=timezone.utc)
    shipment = _make_fake_shipment("DLV100")
    ndr = SimpleNamespace(
        ndr_id="NDR100",
        reason_code="CUSTOMER_NOT_REACHABLE",
        courier_remark="Switched off",
        attempt_no=1,
        attempted_at=now,
        status="open",
    )
    event = SimpleNamespace(
        event_type="DELIVERY_FAILED",
        source="tms",
        occurred_at=now,
        description="CUSTOMER_NOT_REACHABLE",
        metadata_sanitized={"attempt_no": 1},
        created_at=now,
    )

    from app.api import shipments as shipments_api

    async def fake_list(self, *, status=None, brand=None, limit=50, offset=0):
        return [shipment], 1

    async def fake_get_by_awb(self, awb: str):
        return shipment if awb == "DLV100" else None

    async def fake_list_ndr(self, awb: str):
        return [ndr] if awb == "DLV100" else []

    async def fake_list_tl(self, awb: str):
        return [event] if awb == "DLV100" else []

    monkeypatch.setattr(shipments_api.ShipmentRepository, "list_shipments", fake_list)
    monkeypatch.setattr(shipments_api.ShipmentRepository, "get_by_awb", fake_get_by_awb)
    monkeypatch.setattr(shipments_api.NDRRecordRepository, "list_by_awb", fake_list_ndr)
    monkeypatch.setattr(shipments_api.TimelineRepository, "list_by_awb", fake_list_tl)

    async def override_session():
        yield fake_session

    app.dependency_overrides[get_db_session] = override_session
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        list_resp = await client.get("/api/shipments")
        detail_resp = await client.get("/api/shipments/DLV100")
        missing_resp = await client.get("/api/shipments/MISSING")
        tl_resp = await client.get("/api/shipments/DLV100/timeline")

    assert list_resp.status_code == 200
    assert list_resp.json()["total"] == 1
    assert list_resp.json()["items"][0]["awb"] == "DLV100"

    assert detail_resp.status_code == 200
    assert detail_resp.json()["ndr_records"][0]["ndr_id"] == "NDR100"

    assert missing_resp.status_code == 404

    assert tl_resp.status_code == 200
    assert tl_resp.json()["events"][0]["event_type"] == "DELIVERY_FAILED"


async def test_eval_endpoints_validate_contract_and_404_missing_conv() -> None:
    app = create_app()
    fake_session = AsyncMock()
    from app.api import eval as eval_api

    async def fake_get_by_id(self, conv_id):
        return None

    from unittest.mock import patch

    async def override_session():
        yield fake_session

    app.dependency_overrides[get_db_session] = override_session
    transport = httpx.ASGITransport(app=app)
    with patch.object(eval_api.ConversationRepository, "get_by_id", fake_get_by_id):
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r_bad = await client.post("/api/eval/conversations", json={"awb": "DLV100"})
            r_missing_id = await client.post(
                "/api/eval/conversations/not-a-uuid/messages",
                json={"text": "Deliver tomorrow morning"},
            )
            r_not_found = await client.post(
                "/api/eval/conversations/00000000-0000-0000-0000-000000000001/messages",
                json={"text": "Deliver tomorrow morning"},
            )

    assert r_bad.status_code == 422  # Exact request contract validated
    assert r_missing_id.status_code == 404
    assert r_not_found.status_code == 404
