from uuid import UUID

import asyncpg
from fastapi import FastAPI
from httpx import AsyncClient

from app.modules.auth import Actor
from app.modules.lifecycle import change
from tests.helpers import actors, create_order, pay, status


async def test_ready_is_atomic(client: AsyncClient, app: FastAPI, migrated: str) -> None:
    p = await actors(client)
    restaurant = p["restaurants"][0]
    oid = await create_order(client, p)
    await pay(client, app, oid)
    assert (await status(client, oid, restaurant, "ACCEPTED")).status_code == 200
    external = await asyncpg.connect(migrated)
    pending = "SELECT count(*) FROM pgmq.q_tomato_dispatch WHERE message->>'order_id'=$1"
    try:
        async with app.state.db.connect() as conn:
            tx = await conn.begin()
            await change(conn, UUID(oid), Actor(UUID(restaurant["id"]), "restaurant", 0), "READY")
            assert await external.fetchval(pending, oid) == 0
            await tx.rollback()
        assert await external.fetchval(pending, oid) == 0
        assert (
            await external.fetchval("SELECT status FROM tomato.orders WHERE id=$1", oid)
            == "ACCEPTED"
        )
        assert (await status(client, oid, restaurant, "READY")).status_code == 200
        assert (await status(client, oid, restaurant, "READY")).status_code == 409
        assert await external.fetchval(pending, oid) == 1
        await status(client, oid, restaurant, "CANCELLED")
        assert (
            await external.fetchval(
                "SELECT phase FROM tomato.dispatch_state WHERE order_id=$1", oid
            )
            == "CLOSED"
        )
    finally:
        await external.close()
