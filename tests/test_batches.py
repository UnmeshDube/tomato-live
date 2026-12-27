import asyncpg
import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.modules.batches import plan_batches
from app.workers.dispatch import consume
from tests.helpers import actors, auth, ready, status


@pytest.mark.parametrize("compatible", [True, False])
async def test_detour(
    client: AsyncClient, app: FastAPI, dispatch_db: asyncpg.Connection, compatible: bool
) -> None:
    db, s = app.state.db, app.state.settings
    p = await actors(client, riders=1)
    r = p["riders"][0]
    ids = []
    for n in (1, 2):
        p["customers"].reverse()
        oid = await ready(client, app, p, str(n))
        ids.append(oid)
        await dispatch_db.execute(
            """UPDATE orders SET dropoff=ST_Project(pickup,$1::float8,$2::float8) WHERE id=$3""",
            1000 * n,
            0 if n == 1 or compatible else 3.14159,
            oid,
        )
        await consume(db, s)
        offer = await dispatch_db.fetchval("SELECT id FROM offers WHERE order_id=$1", oid)
        assert (
            await client.post(f"/api/riders/{r['id']}/offers/{offer}/accept", headers=auth(r))
        ).is_success
    await plan_batches(db)
    assert await dispatch_db.fetchval("SELECT active_count FROM riders") == 2
    route = await client.get(f"/api/riders/{r['id']}/route", headers=auth(r))
    if not compatible:
        assert route.json() == {"orders": []}
        return
    assert route.json()["orders"] == ids
    customer = auth(p["customers"][0])
    assert (await client.get("/api/orders/" + ids[0], headers=customer)).status_code == 404
    assert (await client.get(f"/api/riders/{r['id']}/route", headers=customer)).status_code == 403
    summary = await client.post(
        "/api/support/ask",
        headers=customer,
        json={"order_id": ids[1], "question": "Where is my order?"},
    )
    assert summary.json()["eta_minutes"] is not None and ids[0] not in summary.text
    for oid in ids:
        assert (await status(client, oid, r, "PICKED_UP")).is_success
    assert (await status(client, ids[1], r, "DELIVERED")).status_code == 409
    for oid in ids:
        assert (await status(client, oid, r, "DELIVERED")).is_success
    assert await dispatch_db.fetchval("SELECT active_count FROM riders") == 0
