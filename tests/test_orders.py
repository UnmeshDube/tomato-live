import asyncio

from httpx import AsyncClient

from tests.helpers import actors, auth, cart, create_order


async def test_concurrent_create_and_ownership(client: AsyncClient) -> None:
    people = await actors(client)
    data = cart(people)
    headers = auth(people["customers"][0])
    url = "/api/orders"
    assert (await client.post(url, json=data, headers=headers)).status_code == 400
    gate = asyncio.Barrier(8)

    async def retry() -> str:
        await gate.wait()
        return await create_order(client, people)

    ids = await asyncio.gather(*[retry() for _ in range(8)])
    assert len(set(ids)) == 1
    url += f"/{ids[0]}"
    assert (await client.get(url, headers=auth(people["customers"][1]))).status_code == 404
    assert (await client.get(url, headers=auth(people["restaurants"][0]))).json()["total"] == 499
    assert (await client.get(url, headers=auth(people["riders"][0]))).status_code == 404
    data["items"][0]["quantity"] = 2
    assert (
        await client.post("/api/orders", json=data, headers=headers | {"Idempotency-Key": "first"})
    ).status_code == 409
    other = await client.post(
        "/api/orders",
        json=data,
        headers=auth(people["customers"][1]) | {"Idempotency-Key": "first"},
    )
    assert other.status_code == 201 and other.json()["total"] == 998


async def test_rollback_and_conflicting_carts(client: AsyncClient) -> None:
    people = await actors(client)
    headers = auth(people["customers"][0]) | {"Idempotency-Key": "first"}
    data = cart(people)
    invalid: list[dict[str, object]] = [{"total": 1}, {"items": [{"sku": "fake", "quantity": 1}]}]
    for bad in invalid:
        assert (
            await client.post("/api/orders", headers=headers, json=data | bad)
        ).status_code == 422
    results = await asyncio.gather(
        *(
            client.post(
                "/api/orders",
                headers=headers,
                json=data | {"items": [{"sku": "TEST-1", "quantity": n}]},
            )
            for n in [1, 2]
        )
    )
    assert sorted(r.status_code for r in results) == [201, 409]
