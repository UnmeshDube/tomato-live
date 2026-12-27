from typing import Any

from fastapi import FastAPI
from httpx import AsyncClient, Response

from scripts.sign_payment import signed

type Actors = dict[str, list[dict[str, Any]]]
NEAR = {"lat": 16.8524, "lng": 74.5815}


async def actors(
    client: AsyncClient,
    riders: int = 2,
    restaurants: int = 1,
    customers: int = 2,
    capacity: int = 2,
) -> Actors:
    res = await client.post(
        "/api/eval/actors",
        json={
            "near": NEAR,
            "riders": riders,
            "customers": customers,
            "restaurants": restaurants,
            "rider_capacity": capacity,
        },
    )
    assert res.status_code == 200, res.text
    result: Actors = res.json()
    return result


def auth(user: dict[str, Any]) -> dict[str, str]:
    return {"Authorization": "Bearer " + user["token"]}


def cart(people: Actors) -> dict[str, Any]:
    return {
        "restaurant_id": people["restaurants"][0]["id"],
        "delivery_location": NEAR,
        "items": [{"sku": "TEST-1", "quantity": 1}],
    }


async def create_order(client: AsyncClient, people: Actors, key: str = "first") -> str:
    res = await client.post(
        "/api/orders",
        headers=auth(people["customers"][0]) | {"Idempotency-Key": key},
        json=cart(people),
    )
    assert res.status_code == 201, res.text
    assert res.json()["status"] == "PLACED" and res.json()["total"] == 499
    return str(res.json()["id"])


async def pay(
    client: AsyncClient,
    app: FastAPI,
    oid: str,
    amount: int = 499,
    event_id: str | None = None,
    kind: str = "payment.succeeded",
) -> Response:
    raw, h = signed(
        app.state.settings.payment_webhook_secret.get_secret_value(), oid, amount, event_id, kind
    )
    return await client.post("/api/payments/webhook", content=raw, headers=h)


async def status(client: AsyncClient, oid: str, actor: dict[str, Any], target: str) -> Response:
    return await client.post(
        f"/api/orders/{oid}/status", headers=auth(actor), json={"status": target}
    )


async def ready(client: AsyncClient, app: FastAPI, people: Actors, key: str = "first") -> str:
    oid = await create_order(client, people, key)
    assert (await pay(client, app, oid)).status_code == 200
    for target in ["ACCEPTED", "READY"]:
        assert (await status(client, oid, people["restaurants"][0], target)).status_code == 200
    return oid
