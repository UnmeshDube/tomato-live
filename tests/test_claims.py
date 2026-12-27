import asyncio

import asyncpg
from fastapi import FastAPI
from httpx import AsyncClient

from app.workers.dispatch import consume
from tests.helpers import actors, auth, ready


async def test_final_slot_and_replay(
    client: AsyncClient, app: FastAPI, dispatch_db: asyncpg.Connection
) -> None:
    p = await actors(client, riders=1, capacity=1)
    rider = p["riders"][0]
    for key in ("1", "2"):
        await ready(client, app, p, key)
        await consume(app.state.db, app.state.settings)
    base = f"/api/riders/{rider['id']}/offers"
    h = auth(rider)
    offers = (await client.get(base, headers=h)).json()["offers"]
    urls = [base + "/" + f["offer_id"] + "/accept" for f in offers]
    assert len(urls) == 2
    first, second = await asyncio.gather(*(client.post(url, headers=h) for url in urls))
    assert {first.status_code, second.status_code} == {200, 409}
    winner = first if first.status_code == 200 else second
    assert winner.json()["order_status"] == "READY"
    assert (await client.post(winner.request.url, headers=h)).json() == winner.json()
    assert await dispatch_db.fetchval("SELECT count(*) FROM assignments") == 1
    assert await dispatch_db.fetchval("SELECT active_count FROM riders") == 1


async def test_double_accept(
    client: AsyncClient, app: FastAPI, dispatch_db: asyncpg.Connection
) -> None:
    p = await actors(client, riders=1)
    rider = p["riders"][0]
    await ready(client, app, p)
    await consume(app.state.db, app.state.settings)
    offer = await dispatch_db.fetchval("SELECT id FROM offers")
    url = f"/api/riders/{rider['id']}/offers/{offer}/accept"
    pair = await asyncio.gather(*(client.post(url, headers=auth(rider)) for _ in range(2)))
    assert pair[0].status_code == 200 and pair[0].json() == pair[1].json()
    assert await dispatch_db.fetchval("SELECT active_count FROM riders") == 1


async def test_lock_crosses_deadline(
    client: AsyncClient, app: FastAPI, dispatch_db: asyncpg.Connection
) -> None:
    p = await actors(client, riders=1)
    rider = p["riders"][0]
    await ready(client, app, p)
    await consume(app.state.db, app.state.settings)
    c = dispatch_db
    offer = await c.fetchval("SELECT id FROM offers")
    url = f"/api/riders/{rider['id']}/offers/{offer}/accept"
    await c.execute(
        "UPDATE rider_locations SET received_at=clock_timestamp()-interval '60 seconds'"
    )
    assert (await client.post(url, headers=auth(rider))).json()["error"]["code"] == "RIDER_OFFLINE"
    await c.execute("UPDATE rider_locations SET received_at=clock_timestamp()")
    async with c.transaction():
        await c.execute("SELECT id FROM riders FOR UPDATE")
        await c.execute("UPDATE offers SET deadline=clock_timestamp()+interval '500 milliseconds'")
        pending = asyncio.create_task(client.post(url, headers=auth(rider)))
        for _ in range(80):
            if await c.fetchval(
                "SELECT EXISTS(SELECT FROM pg_stat_activity WHERE pg_backend_pid()=ANY(pg_blocking_pids(pid)))"
            ):
                break
            await asyncio.sleep(0.01)
        else:
            raise AssertionError("Acceptance never waited for the rider lock")
        await c.execute("SELECT pg_sleep(0.55)")
    assert (await pending).json()["error"]["code"] == "OFFER_EXPIRED"
    assert await c.fetchval("SELECT count(*) FROM assignments") == 0
