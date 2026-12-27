import asyncio

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.main import create_app
from tests.helpers import NEAR, actors, auth


async def test_limits_are_shared(app: FastAPI, client: AsyncClient) -> None:
    s = app.state.settings
    s.enable_rate_limits = True
    s.rate_limit_per_minute = 2
    p = await actors(client)
    second = create_app(s)
    async with (
        second.router.lifespan_context(second),
        AsyncClient(transport=ASGITransport(app=second), base_url="http://other") as replica,
    ):
        r = p["riders"][0]
        h = auth(r)
        calls = await asyncio.gather(
            *(api.get("/api/auth/me", headers=h) for api in [client, replica, client, replica])
        )
        assert sorted(x.status_code for x in calls) == [200, 200, 429, 429]
        for x in calls:
            if x.status_code == 429:
                assert (
                    1 <= int(x.headers["Retry-After"]) <= 60
                    and x.json()["error"]["code"] == "RATE_LIMITED"
                )
        assert (await replica.get("/api/auth/me", headers=auth(p["riders"][1]))).is_success
        url = f"/api/riders/{r['id']}"
        assert (await client.post(url + "/location", headers=h, json=NEAR)).is_success
        assert (await replica.get(url + "/offers", headers=h)).is_success
