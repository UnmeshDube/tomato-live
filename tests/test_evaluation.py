from fastapi import FastAPI
from httpx import AsyncClient

from app.main import create_app
from tests.helpers import actors, auth


async def test_actors_and_catalog(app: FastAPI, client: AsyncClient) -> None:
    off = create_app(app.state.settings.model_copy(update={"enable_eval_endpoints": False}))
    assert "/api/eval/actors" not in off.openapi()["paths"]
    people = await actors(client, 100, 10, 200)
    assert {k: len(v) for k, v in people.items()} == {
        "riders": 100,
        "restaurants": 10,
        "customers": 200,
    }
    assert all(p["capacity"] == 2 for p in people["riders"])
    for kind, users in people.items():
        who = await client.get("/api/auth/me", headers=auth(users[0]))
        assert who.json() == {"role": kind[:-1], "id": users[0]["id"]}
    url = f"/api/restaurants/{people['restaurants'][0]['id']}/menu"
    assert (await client.get(url, headers=auth(people["customers"][0]))).json() == {
        "items": [{"sku": "TEST-1", "unit_price": 499}]
    }
    assert (await client.get(url, headers=auth(people["riders"][0]))).status_code == 403
