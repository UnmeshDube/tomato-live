import time
from uuid import UUID

import asyncpg
import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.infrastructure.signals import Watch
from app.modules.auth import Actor
from app.modules.eta import km
from app.modules.tracking import snapshot
from app.workers.dispatch import consume
from tests.helpers import NEAR, actors, auth, ready, status


def test_haversine() -> None:
    assert km(0, 179.5, 0, -179.5) == pytest.approx(111.195, abs=0.01)


async def test_route_legs(
    client: AsyncClient, app: FastAPI, dispatch_db: asyncpg.Connection
) -> None:
    p = await actors(client, riders=1)
    rider = p["riders"][0]
    oid = await ready(client, app, p)
    actor = Actor(UUID(p["customers"][0]["id"]), "customer", int(time.time()) + 60)
    watch = Watch(oid)
    db, s = app.state.db, app.state.settings

    async def estimate() -> int | None:
        data = await snapshot(db, s, UUID(oid), actor, watch)
        value: int | None = data["eta_minutes"]
        return value

    assert await estimate() is None
    await consume(db, s)
    offer = await dispatch_db.fetchval("SELECT id FROM offers")
    await client.post(f"/api/riders/{rider['id']}/offers/{offer}/accept", headers=auth(rider))
    await client.post(f"/api/riders/{rider['id']}/location", headers=auth(rider), json=NEAR)
    before = await estimate()
    assert before and before >= 2
    await status(client, oid, rider, "PICKED_UP")
    assert await estimate() == 0
    await dispatch_db.execute(
        "UPDATE rider_locations SET received_at=clock_timestamp()-interval '60 seconds'"
    )
    assert await estimate() is None
