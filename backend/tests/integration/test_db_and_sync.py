from __future__ import annotations

import uuid

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.db.models import NDRRecord, Shipment, ShipmentTimelineEvent, TMSOperation
from app.db.models.tms_operation import TMSOperationStatus
from app.integrations.tms.client import TMSClient
from app.integrations.tms.exceptions import (
    TMSIdempotencyConflictError,
    TMSWriteUncertainError,
)
from app.integrations.tms.retry import RetryPolicy
from app.integrations.tms.schemas import TMSReattemptRequest
from app.services.idempotency import IdempotencyService
from app.services.shipment_sync import ShipmentSyncService

pytestmark = pytest.mark.integration


async def _make_session_factory():
    settings = get_settings()
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    return engine, factory


# 10 & 11. Duplicate operation prevention + lost response persistence in PostgreSQL
async def test_postgres_duplicate_operation_prevention_and_conflict() -> None:
    engine, factory = await _make_session_factory()
    awb = f"TESTAWB{uuid.uuid4().hex[:8].upper()}"
    post_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal post_calls
        if request.method == "POST":
            post_calls += 1
            return httpx.Response(200, json={"ok": True, "awb": awb})
        raise AssertionError(f"Unexpected {request.method}")

    try:
        async with factory() as session:
            idem = IdempotencyService(session)
            async with TMSClient(
                base_url="https://tms.example",
                api_key="test-key",
                transport=httpx.MockTransport(handler),
                idempotency_service=idem,
            ) as client:
                req = TMSReattemptRequest(date="2026-12-24", slot="morning", note="first")
                first = await client.schedule_reattempt(awb, req)
                await session.commit()

                # Second identical call must be deduplicated without hitting TMS again!
                second = await client.schedule_reattempt(awb, req)
                await session.commit()

                assert post_calls == 1
                assert first.deduplicated is False
                assert second.deduplicated is True
                assert first.idempotency_key == second.idempotency_key

                # Reusing the same idempotency key with a different payload must raise conflict.
                with pytest.raises(TMSIdempotencyConflictError):
                    await client.schedule_reattempt(
                        awb,
                        TMSReattemptRequest(date="2026-12-24", slot="evening", note="mutated"),
                        idempotency_key=first.idempotency_key,
                    )

                row = (
                    await session.execute(
                        select(TMSOperation).where(
                            TMSOperation.idempotency_key == first.idempotency_key
                        )
                    )
                ).scalar_one()
                assert row.status == TMSOperationStatus.SUCCEEDED.value
                assert row.attempt_count == 1
    finally:
        async with factory() as cleanup:
            ops = (
                await cleanup.execute(select(TMSOperation).where(TMSOperation.awb == awb))
            ).scalars().all()
            for o in ops:
                await cleanup.delete(o)
            await cleanup.commit()
        await engine.dispose()


async def test_postgres_lost_response_persists_uncertain_then_recovers_same_key() -> None:
    engine, factory = await _make_session_factory()
    awb = f"TESTUNC{uuid.uuid4().hex[:8].upper()}"
    sent_keys: list[str | None] = []
    phase = {"step": 1}

    async def fake_sleep(d: float) -> None:
        return None

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            sent_keys.append(request.headers.get("Idempotency-Key"))
            if phase["step"] == 1:
                raise httpx.ReadTimeout("lost response", request=request)
            return httpx.Response(200, json={"ok": True, "awb": awb, "replayed": True})
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "awb": awb,
                    "brand": "Wakefit",
                    "status": "NDR",
                    "payment_mode": "COD",
                    "cod_amount": 399,
                    "address": {"line1": "123 St", "city": "Mumbai", "pincode": "400013"},
                    "next_attempt": None,
                    "opted_out": False,
                    "timeline": [],
                },
            )
        raise AssertionError("Unexpected")

    try:
        async with factory() as session:
            idem = IdempotencyService(session)
            req = TMSReattemptRequest(date="2026-12-24", slot="afternoon", note="retry me")
            async with TMSClient(
                base_url="https://tms.example",
                api_key="test-key",
                transport=httpx.MockTransport(handler),
                sleep_fn=fake_sleep,
                retry_policy=RetryPolicy(max_retries=0),
                idempotency_service=idem,
            ) as client:
                with pytest.raises(TMSWriteUncertainError) as exc_info:
                    await client.schedule_reattempt(awb, req)
                await session.commit()

                op_key = exc_info.value.idempotency_key
                row = (
                    await session.execute(
                        select(TMSOperation).where(TMSOperation.idempotency_key == op_key)
                    )
                ).scalar_one()
                assert row.status == TMSOperationStatus.UNCERTAIN.value

                # Retry with same logical operation -> MUST reuse exact same key!
                phase["step"] = 2
                res = await client.schedule_reattempt(awb, req)
                await session.commit()

                assert res.idempotency_key == op_key
                assert sent_keys == [op_key, op_key]
                await session.refresh(row)
                assert row.status == TMSOperationStatus.SUCCEEDED.value
                assert row.attempt_count == 2
    finally:
        async with factory() as cleanup:
            ops = (
                await cleanup.execute(select(TMSOperation).where(TMSOperation.awb == awb))
            ).scalars().all()
            for o in ops:
                await cleanup.delete(o)
            await cleanup.commit()
        await engine.dispose()


# 12. Database transaction rollback & idempotent NDR sync without raw PII
async def test_postgres_transaction_rollback_and_pii_free_sync() -> None:
    engine, factory = await _make_session_factory()
    awb = f"TESTSYN{uuid.uuid4().hex[:8].upper()}"
    ndr_id = f"TESTNDR{uuid.uuid4().hex[:8].upper()}"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "ndr_id": ndr_id,
                        "awb": awb,
                        "brand": "boAt",
                        "reason_code": "ADDRESS_ISSUE",
                        "courier_remark": "Landmark needed",
                        "attempt_no": 1,
                        "attempted_at": "2026-12-20T06:20:56.998Z",
                        "payment_mode": "COD",
                        "cod_amount": 999,
                        "customer": {"name": "Secret Name", "phone": "9988776655", "preferred_language": "hi"},
                        "address": {"line1": "99 Secret Street", "city": "Delhi", "pincode": "110033"},
                        "items": [{"sku": "SKU9", "name": "Earbuds", "qty": 1}],
                    }
                ],
                "page": 1,
                "per_page": 50,
                "total": 1,
                "next_page": None,
            },
        )

    try:
        # First verify explicit rollback leaves no shipment row behind.
        async with factory() as tx:
            tx.add(Shipment(awb=f"{awb}_RB", brand="boAt", status="NDR", payment_mode="COD"))
            await tx.flush()
            await tx.rollback()

        async with factory() as check:
            rb = (
                await check.execute(select(Shipment).where(Shipment.awb == f"{awb}_RB"))
            ).scalar_one_or_none()
            assert rb is None

        # Now run sync twice and verify deduplication + no raw PII persisted.
        async with factory() as session:
            async with TMSClient(
                base_url="https://tms.example",
                api_key="test-key",
                transport=httpx.MockTransport(handler),
            ) as client:
                sync = ShipmentSyncService(session, client)
                s1 = await sync.sync_ndr_feed(status="open", per_page=50)
                s2 = await sync.sync_ndr_feed(status="open", per_page=50)

            assert s1.ndr_created == 1
            assert s2.ndr_created == 0
            assert s2.ndr_updated == 1

            sh = (await session.execute(select(Shipment).where(Shipment.awb == awb))).scalar_one()
            assert sh.customer_phone_masked == "********55"
            assert sh.customer_phone_hash is not None
            assert "9988776655" not in sh.customer_phone_hash

            ndr = (await session.execute(select(NDRRecord).where(NDRRecord.ndr_id == ndr_id))).scalar_one()
            assert "99 Secret Street" not in str(ndr.raw_metadata)

            tl = (
                await session.execute(
                    select(ShipmentTimelineEvent).where(ShipmentTimelineEvent.awb == awb)
                )
            ).scalars().all()
            assert len(tl) == 1  # Deduplicated across both sync runs!
    finally:
        async with factory() as cleanup:
            sh = (await cleanup.execute(select(Shipment).where(Shipment.awb == awb))).scalar_one_or_none()
            if sh is not None:
                await cleanup.delete(sh)
            await cleanup.commit()
        await engine.dispose()


async def test_postgres_concurrent_in_flight_blocks_duplicate_dispatch() -> None:
    import asyncio
    from app.integrations.tms.exceptions import TMSOperationInFlightError

    engine, factory = await _make_session_factory()
    awb = f"TESTCON{uuid.uuid4().hex[:8].upper()}"
    entered = asyncio.Event()
    release = asyncio.Event()
    post_count = 0

    class SlowTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            nonlocal post_count
            post_count += 1
            entered.set()
            await release.wait()
            return httpx.Response(200, json={"ok": True})

    req = TMSReattemptRequest(date="2026-12-24", slot="morning", note="concurrent")

    async def worker1():
        async with factory() as s1:
            async with TMSClient(
                base_url="https://tms.example",
                api_key="test-key",
                transport=SlowTransport(),
                idempotency_service=IdempotencyService(s1),
            ) as c1:
                res = await c1.schedule_reattempt(awb, req)
                await s1.commit()
                return res

    async def worker2():
        await entered.wait()
        async with factory() as s2:
            async with TMSClient(
                base_url="https://tms.example",
                api_key="test-key",
                transport=SlowTransport(),
                idempotency_service=IdempotencyService(s2),
            ) as c2:
                with pytest.raises(TMSOperationInFlightError):
                    await c2.schedule_reattempt(awb, req)

    try:
        t1 = asyncio.create_task(worker1())
        await worker2()
        release.set()
        res1 = await t1
        assert res1.http_status == 200
        assert post_count == 1
    finally:
        async with factory() as cleanup:
            ops = (
                await cleanup.execute(select(TMSOperation).where(TMSOperation.awb == awb))
            ).scalars().all()
            for o in ops:
                await cleanup.delete(o)
            await cleanup.commit()
        await engine.dispose()


async def test_postgres_opted_out_latch_and_remark_pii_redaction_and_409_uncertain() -> None:
    from app.integrations.tms.exceptions import TMSValidationError

    engine, factory = await _make_session_factory()
    awb = f"TESTOPT{uuid.uuid4().hex[:8].upper()}"
    ndr_id = f"TESTOPTNDR{uuid.uuid4().hex[:8].upper()}"

    def feed_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/ndr":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "ndr_id": ndr_id,
                            "awb": awb,
                            "brand": "Wakefit",
                            "reason_code": "CUSTOMER_NOT_REACHABLE",
                            "courier_remark": "Called 9876543210, no reply",
                            "attempt_no": 1,
                            "attempted_at": "2026-12-20T06:20:56.998Z",
                            "payment_mode": "COD",
                            "cod_amount": 399,
                            "customer": {"name": "A", "phone": "9876543210", "preferred_language": "en"},
                            "address": {"line1": "123 St", "city": "Mumbai", "pincode": "400013"},
                            "items": [],
                        }
                    ],
                    "page": 1,
                    "per_page": 50,
                    "total": 1,
                    "next_page": None,
                },
            )
        if request.url.path == f"/v1/shipments/{awb}":
            return httpx.Response(
                200,
                json={
                    "awb": awb,
                    "brand": "Wakefit",
                    "status": "NDR",
                    "payment_mode": "COD",
                    "cod_amount": 399,
                    "address": {"line1": "123 St", "city": "Mumbai", "pincode": "400013"},
                    "next_attempt": None,
                    "opted_out": False,
                    "timeline": [
                        {
                            "at": "2026-12-20T06:25:00.000Z",
                            "event": "NOTE",
                            "detail": "Customer alt phone 9123456789",
                        }
                    ],
                },
            )
        if request.method == "POST":
            return httpx.Response(409, json={"error": {"code": "IN_PROGRESS", "message": "duplicate pending"}})
        raise AssertionError("Unexpected")

    try:
        async with factory() as session:
            async with TMSClient(
                base_url="https://tms.example",
                api_key="test-key",
                transport=httpx.MockTransport(feed_handler),
                idempotency_service=IdempotencyService(session),
            ) as client:
                sync = ShipmentSyncService(session, client)
                await sync.sync_ndr_feed(status="open", per_page=50)

                # Mark opted out locally, then re-poll open NDR & stale shipment detail.
                sh = (await session.execute(select(Shipment).where(Shipment.awb == awb))).scalar_one()
                sh.opted_out = True
                sh.status = "opted_out"
                await session.commit()

                await sync.sync_ndr_feed(status="open", per_page=50)
                await sync.sync_shipment_detail(awb)

                await session.refresh(sh)
                assert sh.opted_out is True
                assert sh.status == "opted_out"

                ndr = (await session.execute(select(NDRRecord).where(NDRRecord.ndr_id == ndr_id))).scalar_one()
                assert "9876543210" not in (ndr.courier_remark or "")

                tl = (
                    await session.execute(
                        select(ShipmentTimelineEvent).where(ShipmentTimelineEvent.awb == awb)
                    )
                ).scalars().all()
                assert all("9876543210" not in str(e.metadata_sanitized) for e in tl)
                assert all("9123456789" not in (e.description or "") for e in tl)

                # HTTP 409 on idempotent POST must record uncertain (not failed_permanent).
                with pytest.raises(TMSValidationError) as exc_info:
                    await client.opt_out(awb)
                await session.commit()
                assert exc_info.value.status_code == 409

                op = (await session.execute(select(TMSOperation).where(TMSOperation.awb == awb))).scalar_one()
                assert op.status == TMSOperationStatus.UNCERTAIN.value
    finally:
        async with factory() as cleanup:
            ops = (
                await cleanup.execute(select(TMSOperation).where(TMSOperation.awb == awb))
            ).scalars().all()
            for o in ops:
                await cleanup.delete(o)
            sh = (await cleanup.execute(select(Shipment).where(Shipment.awb == awb))).scalar_one_or_none()
            if sh is not None:
                await cleanup.delete(sh)
            await cleanup.commit()
        await engine.dispose()
