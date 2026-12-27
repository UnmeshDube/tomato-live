import asyncio

import asyncpg
from fastapi import FastAPI
from httpx import AsyncClient

from app.workers.dispatch import consume
from tests.helpers import actors, auth, ready


async def test_matching(client: AsyncClient, app: FastAPI, dispatch_db: asyncpg.Connection) -> None:
    p = await actors(client)
    rid = p["riders"][0]["id"]
    await dispatch_db.execute("UPDATE riders SET available=false WHERE id<>$1", rid)
    for n in range(3):
        await ready(client, app, p, str(n))
    db, s = app.state.db, app.state.settings
    await asyncio.gather(consume(db, s), consume(db, s))
    await consume(db, s)
    url = f"/api/riders/{rid}/offers"
    res = await client.get(url, headers=auth(p["riders"][0]))
    assert len(res.json()["offers"]) == 2
    assert (await client.get(url, headers=auth(p["riders"][1]))).status_code == 404
    assert await dispatch_db.fetchval(
        "SELECT bool_and(deadline-created_at=interval '30 seconds') FROM offers"
    )
    assert (
        await dispatch_db.fetchval("SELECT count(*) FROM dispatch_state WHERE phase='QUEUED'") == 1
    )
    assert await dispatch_db.fetchval("SELECT sum(active_count) FROM riders") == 0
