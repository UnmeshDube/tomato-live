import asyncio

import asyncpg
import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from tests.helpers import actors, create_order, pay, status


async def test_payment_gate_and_replay(client: AsyncClient, app: FastAPI) -> None:
    people = await actors(client, restaurants=2)
    oid = await create_order(client, people)
    own, other = people["restaurants"]
    customer = people["customers"][0]
    assert (await status(client, oid, own, "ACCEPTED")).json()["error"][
        "code"
    ] == "PAYMENT_REQUIRED"
    assert (await status(client, oid, own, "READY")).status_code == 409
    assert (await status(client, oid, other, "ACCEPTED")).status_code == 404
    assert (await status(client, oid, customer, "ACCEPTED")).status_code == 403
    await pay(client, app, oid)
    assert (await status(client, oid, own, "ACCEPTED")).status_code == 200
    assert await create_order(client, people) == oid
    assert (await status(client, oid, customer, "CANCELLED")).status_code == 409
    assert (await status(client, oid, own, "CANCELLED")).status_code == 200
    assert (await status(client, oid, own, "ACCEPTED")).status_code == 409


@pytest.mark.parametrize("order", ["payment", "cancel", "race"])
async def test_cancel_vs_pay(order: str, client: AsyncClient, app: FastAPI, migrated: str) -> None:
    people = await actors(client)
    oid = await create_order(client, people)
    payment = pay(client, app, oid)
    cancel = status(client, oid, people["customers"][0], "CANCELLED")
    if order == "race":
        results = await asyncio.gather(payment, cancel)
    elif order == "cancel":
        results = (await cancel, await payment)
    else:
        results = (await payment, await cancel)
    assert all(r.status_code == 200 for r in results)
    c = await asyncpg.connect(migrated)
    try:
        assert await c.fetchval("SELECT status FROM tomato.orders WHERE id=$1", oid) == "CANCELLED"
        assert (
            await c.fetchval("SELECT sum(amount) FROM tomato.refund_actions WHERE order_id=$1", oid)
            == 499
        )
        with pytest.raises(asyncpg.RaiseError):
            await c.execute("DELETE FROM tomato.order_events WHERE order_id=$1", oid)
    finally:
        await c.close()
