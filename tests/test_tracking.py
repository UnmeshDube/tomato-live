import asyncio
import time
from collections.abc import AsyncIterator
from uuid import UUID

from fastapi import FastAPI
from httpx import AsyncClient

from app.modules.auth import Actor
from app.modules.tracking import events
from tests.helpers import actors, auth, create_order, status


async def test_stream(client: AsyncClient, app: FastAPI) -> None:
    p = await actors(client)
    owner, other = p["customers"]
    oid = await create_order(client, p)
    url = "/api/orders/" + oid + "/track"
    assert (await client.get(url, headers=auth(other))).status_code == 404
    actor = Actor(UUID(owner["id"]), "customer", int(time.time()) + 10)
    hub = app.state.signals
    stream = events(app.state.db, app.state.settings, hub, UUID(oid), actor, heartbeat=0.25)
    assert "event: snapshot" in await anext(stream)
    assert "event: heartbeat" in await anext(stream)
    hub.connection.terminate()
    assert "event: snapshot" in await asyncio.wait_for(next_kind(stream, "snapshot"), 3)
    await status(client, oid, owner, "CANCELLED")
    assert "CANCELLED" in await next_kind(stream, "status")
    assert "event: terminal" in await anext(stream)
    await stream.aclose()
    assert not hub.subscribers
    response = await client.get(url, headers=auth(owner))
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "event: terminal" in response.text
    assert not hub.subscribers


async def next_kind(stream: AsyncIterator[str], name: str) -> str:
    async for item in stream:
        if item.startswith("event: " + name):
            return item
    raise AssertionError("Unexpected stream closure")
