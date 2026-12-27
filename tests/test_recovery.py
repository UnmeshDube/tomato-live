import asyncpg
import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.modules.recovery import failure, redrive, sweep
from app.workers.dispatch import consume
from tests.helpers import actors, auth, ready


@pytest.mark.parametrize("expired", [False, True])
async def test_next_candidate(
    client: AsyncClient, app: FastAPI, dispatch_db: asyncpg.Connection, expired: bool
) -> None:
    p = await actors(client, riders=2)
    await ready(client, app, p)
    db, s = app.state.db, app.state.settings
    c = dispatch_db
    await consume(db, s)
    row = await c.fetchrow("SELECT * FROM offers")
    assert row
    rid = str(row["rider_id"])
    if expired:
        await c.execute(
            "UPDATE offers SET created_at=clock_timestamp()-interval '31 seconds', deadline=clock_timestamp()"
        )
        await sweep(db, s)
    else:
        rider = next(r for r in p["riders"] if r["id"] == rid)
        assert (
            await client.post(f"/api/riders/{rid}/offers/{row['id']}/reject", headers=auth(rider))
        ).status_code == 204
    assert await consume(db, s)
    await sweep(db, s)
    next_id = await c.fetchval("SELECT rider_id FROM offers WHERE state='PENDING'")
    assert next_id and str(next_id) != rid
    assert await c.fetchval("SELECT count(*) FROM offers") == 2


async def test_recovery(client: AsyncClient, app: FastAPI, dispatch_db: asyncpg.Connection) -> None:
    await ready(client, app, await actors(client))
    oid = await dispatch_db.fetchval("SELECT id FROM orders")
    async with app.state.db.begin() as c:
        await failure(c, oid, 1, 5)
        assert await redrive(c, oid)
        assert not await redrive(c, oid)
    assert await dispatch_db.fetchval("SELECT generation FROM dispatch_state") == 2
