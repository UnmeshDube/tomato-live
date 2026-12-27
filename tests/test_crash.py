import asyncio
from uuid import UUID

import asyncpg
import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.infrastructure.db import engine
from app.modules.dispatch import match_order
from app.workers.dispatch import consume, lease
from scripts.audit import audit
from tests.helpers import actors, auth, ready, status


@pytest.mark.parametrize("committed", [False, True])
async def test_lease_crash(
    committed: bool,
    client: AsyncClient,
    app: FastAPI,
    dispatch_db: asyncpg.Connection,
    migrated: str,
) -> None:
    p = await actors(client, riders=1)
    oid = await ready(client, app, p)
    s = app.state.settings
    first = engine(migrated, 1)
    job = await lease(first, 1)
    assert job
    async with first.connect() as c:
        tx = await c.begin()
        await match_order(c, s, UUID(oid), 1)
        if committed:
            await tx.commit()
        # Closing an open transaction simulates loss of work before commit.
        # Neither branch acknowledges the message.
    await first.dispose()
    assert await dispatch_db.fetchval("SELECT count(*) FROM offers") == int(committed)
    await asyncio.sleep(1.1)
    assert await consume(app.state.db, s)
    assert await dispatch_db.fetchval("SELECT count(*) FROM offers") == 1
    assert await dispatch_db.fetchval("SELECT count(*) FROM pgmq.q_tomato_dispatch") == 0


async def test_duplicate_jobs_and_slot_reuse(
    client: AsyncClient, app: FastAPI, dispatch_db: asyncpg.Connection, migrated: str
) -> None:
    first, second = engine(migrated, 1), engine(migrated, 1)
    p = await actors(client, riders=1, capacity=1)
    rider = p["riders"][0]
    try:
        for iteration in range(2):
            oid = await ready(client, app, p, str(iteration))
            await dispatch_db.execute(
                "SELECT pgmq.send('tomato_dispatch',message) FROM pgmq.q_tomato_dispatch"
            )
            gate = asyncio.Barrier(2)

            async def worker(index: int, gate: asyncio.Barrier = gate) -> None:
                await gate.wait()
                assert await consume([first, second][index], app.state.settings)

            await asyncio.gather(worker(0), worker(1))
            offer = await dispatch_db.fetchval("SELECT id FROM offers WHERE order_id=$1", oid)
            assert offer
            res = await client.post(
                f"/api/riders/{rider['id']}/offers/{offer}/accept", headers=auth(rider)
            )
            assert res.is_success
            for target in ("PICKED_UP", "DELIVERED"):
                assert (await status(client, oid, rider, target)).is_success
        assert await audit(first) == {
            "capacity_violations": 0,
            "counter_mismatches": 0,
            "duplicate_assignments": 0,
            "peak_per_rider": 1,
            "assignments": 2,
        }
    finally:
        await first.dispose()
        await second.dispose()
