import asyncio
import time

from fastapi import FastAPI
from httpx import AsyncClient

from scripts.sign_payment import signed
from tests.helpers import actors, create_order, pay


async def test_signature(client: AsyncClient, app: FastAPI) -> None:
    oid = await create_order(client, await actors(client))
    key = app.state.settings.payment_webhook_secret.get_secret_value()
    url = "/api/payments/webhook"
    for offset in (-310, 310):
        body, headers = signed(key, oid, 499, stamp=str(int(time.time()) + offset))
        assert (await client.post(url, content=body, headers=headers)).status_code == 401
    raw, h = signed(key, oid, 499, stamp="0" + str(int(time.time())))
    assert (await client.post(url, content=raw + b" ", headers=h)).status_code == 401
    assert (
        await client.post(url, content=raw, headers={"X-Signature": "invalid"})
    ).status_code == 400
    assert (await pay(client, app, oid, amount=500)).status_code == 409
    assert (await pay(client, app, oid, kind="fake")).status_code == 422
    assert (await client.post(url, content=raw, headers=h)).status_code == 200


async def test_payment_race(client: AsyncClient, app: FastAPI) -> None:
    oid = await create_order(client, await actors(client))
    results = await asyncio.gather(
        *(pay(client, app, oid, event_id=key) for key in ["evt1", "evt1", "evt2"])
    )
    assert sorted(r.status_code for r in results) == [200, 200, 409]
    assert sorted(r.json()["outcome"] for r in results if r.is_success) == ["applied", "ignored"]
    failure = await pay(client, app, oid, kind="payment.failed")
    assert failure.json()["outcome"] == "ignored"
