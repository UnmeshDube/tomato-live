import asyncio

import asyncpg
import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.workers.dispatch import consume
from tests.helpers import actors, auth, ready, status


@pytest.mark.parametrize("case", ["pending", "cancel", "deliver", "race"])
async def test_release(
    case: str, client: AsyncClient, app: FastAPI, dispatch_db: asyncpg.Connection
) -> None:
    c = dispatch_db
    p = await actors(client, riders=1, capacity=1)
    oid = await ready(client, app, p)
    await consume(app.state.db, app.state.settings)
    rider = p["riders"][0]
    restaurant = p["restaurants"][0]
    offer = await c.fetchval("SELECT id FROM offers")
    url = f"/api/riders/{rider['id']}/offers/{offer}/accept"
    if case == "pending":
        assert (await status(client, oid, restaurant, "CANCELLED")).status_code == 200
        assert (await client.post(url, headers=auth(rider))).status_code == 409
        assert await c.fetchval("SELECT state FROM offers") == "INVALIDATED"
        return
    claimed = await client.post(url, headers=auth(rider))
    assert claimed.status_code == 200
    assert (await client.get("/api/orders/" + oid, headers=auth(rider))).status_code == 200
    assert (await status(client, oid, restaurant, "PICKED_UP")).status_code == 403
    if case == "race":
        results = await asyncio.gather(
            status(client, oid, rider, "PICKED_UP"), status(client, oid, restaurant, "CANCELLED")
        )
        assert sum(r.is_success for r in results) == 1
    elif case == "deliver":
        assert (await status(client, oid, rider, "PICKED_UP")).is_success
    else:
        assert (await status(client, oid, restaurant, "CANCELLED")).is_success
    if await c.fetchval("SELECT status FROM orders") == "PICKED_UP":
        results = await asyncio.gather(
            status(client, oid, rider, "DELIVERED"), status(client, oid, rider, "DELIVERED")
        )
        assert sum(r.is_success for r in results) == 1
    assert await c.fetchval("SELECT active_count FROM riders") == 0
    assert await c.fetchval("SELECT end_version FROM assignments") == 2
    assert await c.fetchval("SELECT count(*) FROM order_events WHERE kind='release'") == 1
    assert (await client.post(url, headers=auth(rider))).json()["assignment_id"] == claimed.json()[
        "assignment_id"
    ]
    assert await c.fetchval("SELECT active_count FROM riders") == 0
