import asyncpg
import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.workers.dispatch import consume
from tests.helpers import actors, ready


@pytest.mark.parametrize(
    ("enabled", "orders", "expect_near"), [(False, 3, True), (True, 2, True), (True, 3, False)]
)
async def test_surge(
    client: AsyncClient,
    app: FastAPI,
    dispatch_db: asyncpg.Connection,
    enabled: bool,
    orders: int,
    expect_near: bool,
) -> None:
    p = await actors(client, riders=2, capacity=1)
    near = p["riders"][0]["id"]
    for i in range(orders):
        await ready(client, app, p, str(i))
    await dispatch_db.execute(
        """UPDATE rider_locations SET position=
        ST_Project((SELECT pickup FROM restaurants),CASE WHEN rider_id=$1 THEN 1.0 ELSE 100.0 END::float8,0::float8)""",
        near,
    )
    s = app.state.settings.model_copy(update={"enable_surge": enabled})
    for _ in range(2):
        assert await consume(app.state.db, s)
    chosen = await dispatch_db.fetch("SELECT rider_id FROM offers ORDER BY created_at")
    assert str(chosen[0]["rider_id"]) == near
    assert (str(chosen[1]["rider_id"]) == near) == expect_near
