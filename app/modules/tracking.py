"""Owner-only, recoverable SSE snapshots. No transaction survives a yield."""

import asyncio
import json
import time
from collections.abc import AsyncGenerator
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncEngine
from starlette.types import Message, Send

from app.core.settings import Settings
from app.infrastructure.db import Database, one
from app.infrastructure.signals import Signals, Watch
from app.modules.auth import Actor, Principal
from app.modules.orders import missing, summary

router = APIRouter(prefix="/api/orders", tags=["tracking"])
type Snapshot = dict[str, Any]


class Stream(StreamingResponse):
    async def stream_response(self, send: Send) -> None:
        async def bounded(message: Message) -> None:
            async with asyncio.timeout(10):
                await send(message)

        try:
            await super().stream_response(bounded)
        finally:
            if hasattr(self.body_iterator, "aclose"):
                await self.body_iterator.aclose()


def frame(kind: str, body: Snapshot) -> str:
    return f"event: {kind}\ndata: {json.dumps(body, default=str, separators=(',', ':'))}\n\n"


async def snapshot(db: AsyncEngine, s: Settings, oid: UUID, actor: Actor, watch: Watch) -> Snapshot:
    async with db.connect() as c:
        row = await one(
            c,
            """SELECT o.id,o.status,o.total,o.version,a.id assignment_id,a.rider_id,
            ST_X(l.position::geometry) lng,ST_Y(l.position::geometry) lat,l.received_at,
            l.received_at>clock_timestamp()-make_interval(secs=>$3) fresh
            FROM orders o JOIN users u ON u.id=o.customer_id AND u.enabled AND u.role='customer'
            LEFT JOIN assignments a ON a.order_id=o.id AND a.ended_at IS NULL
            LEFT JOIN rider_locations l ON l.rider_id=a.rider_id
            WHERE o.id=$1 AND o.customer_id=$2""",
            oid,
            actor.id,
            s.location_freshness_seconds,
        )
    if not row:
        raise missing()
    rider = str(row["rider_id"]) if row["rider_id"] else None
    if rider != watch.rider:
        watch.rider = rider
        watch.dirty.set()  # cover a ping between reading the mapping and subscribing
    location = {k: row[k] for k in ("lat", "lng", "received_at")} if row["fresh"] else None
    return {
        "order": summary(row),
        "version": row["version"],
        "assignment_id": row["assignment_id"],
        "location": location,
        "eta_minutes": None,
    }


async def events(
    db: AsyncEngine, s: Settings, hub: Signals, oid: UUID, actor: Actor, heartbeat: float = 15
) -> AsyncGenerator[str]:
    watch = Watch(str(oid))
    hub.subscribers.add(watch)
    previous: Snapshot = {}
    next_beat = time.monotonic() + heartbeat
    try:
        while time.time() < actor.exp:
            if previous:
                timeout = max(0, min(next_beat - time.monotonic(), actor.exp - time.time()))
                try:
                    await asyncio.wait_for(watch.dirty.wait(), timeout)
                except TimeoutError:
                    pass
                if time.time() >= actor.exp:
                    break
            watch.dirty.clear()
            reset = watch.reset
            watch.reset = False
            now = await snapshot(db, s, oid, actor, watch)
            if not previous or reset or now["version"] > previous["version"] + 1:
                yield frame("snapshot", now)
            else:
                if previous["order"] != now["order"]:
                    yield frame("status", now)
                for key, name in [
                    ("assignment_id", "assignment"),
                    ("location", "location"),
                    ("eta_minutes", "eta"),
                ]:
                    if previous[key] != now[key]:
                        yield frame(
                            name, {"order_id": oid, "version": now["version"], key: now[key]}
                        )
            if now["order"]["status"] in ("DELIVERED", "CANCELLED"):
                yield frame("terminal", now)
                return
            if time.monotonic() >= next_beat:
                yield frame("heartbeat", {"version": now["version"]})
                next_beat = time.monotonic() + heartbeat
            previous = now
    finally:
        hub.subscribers.discard(watch)


@router.get("/{id}/track", response_class=StreamingResponse)
async def track(id: UUID, actor: Principal, db: Database, request: Request) -> StreamingResponse:
    actor.require("customer")
    stream = events(db, request.app.state.settings, request.app.state.signals, id, actor)
    # Force authorization and snapshot before sending a successful HTTP status.
    first = await anext(stream)

    async def with_initial() -> AsyncGenerator[str]:
        try:
            yield first
            async for item in stream:
                yield item
        finally:
            await stream.aclose()

    return Stream(
        with_initial(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
