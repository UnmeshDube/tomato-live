"""Nearest-first matching. All mutations lock order before rider."""

import random
from uuid import UUID

from fastapi import APIRouter, Request
from sqlalchemy import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.settings import Settings
from app.infrastructure.db import Database, all_rows, one, run
from app.modules.auth import Principal
from app.modules.locations import CANDIDATES, self_only
from app.modules.orders import event
from app.modules.queue import schedule
from app.modules.surge import ranking

router = APIRouter(prefix="/api/riders", tags=["dispatch"])
PENDING_LIMIT = 2


async def lock_order(c: AsyncConnection, oid: UUID) -> RowMapping | None:
    row = await one(c, "SELECT * FROM orders WHERE id=$1 FOR UPDATE", oid)
    if not row or row["status"] != "READY":
        return None
    return await one(c, "SELECT * FROM dispatch_state WHERE order_id=$1 FOR UPDATE", oid)


async def lock_rider(c: AsyncConnection, rider: UUID) -> None:
    await run(c, "SELECT id FROM riders WHERE id=$1 FOR UPDATE", rider)
    await run(c, "SELECT rider_id FROM rider_locations WHERE rider_id=$1 FOR SHARE", rider)


async def match_order(c: AsyncConnection, s: Settings, oid: UUID, generation: int) -> None:
    """Ignore superseded jobs and serialize the pending-offer limit on the rider."""
    state = await lock_order(c, oid)
    if not state or state["phase"] != "QUEUED" or state["generation"] != generation:
        return
    args = (oid, s.radius_meters, s.location_freshness_seconds)
    pool = (
        CANDIDATES
        + """ AND (SELECT count(*) FROM offers f WHERE f.rider_id=r.id AND f.state='PENDING')<$4"""
    )
    rank, weights = await ranking(c, s, oid)
    candidate = await one(
        c,
        pool
        + """ AND NOT EXISTS
       (SELECT FROM offers f WHERE f.order_id=o.id AND f.round=$5 AND f.rider_id=r.id)"""
        + rank
        + " LIMIT 1",
        *args,
        PENDING_LIMIT,
        state["round"],
        *weights,
    )
    if not candidate:
        any_rider = await one(c, pool + " LIMIT 1", *args, PENDING_LIMIT)
        reason = "ROUND_EXHAUSTED" if any_rider else "NO_AVAILABLE_RIDER"
        count = state["empty_rounds"] + 1
        await run(
            c,
            "UPDATE dispatch_state SET round=round+1,empty_rounds=$2,failures=0 WHERE order_id=$1",
            oid,
            count,
        )
        await event(c, oid, "dispatch", None, reason=reason)
        if count >= 10:
            await run(
                c,
                """UPDATE dispatch_state SET phase='PARKED',reason=$2,updated_at=clock_timestamp(),
                next_due_at=NULL WHERE order_id=$1""",
                oid,
                reason,
            )
        else:
            await schedule(c, oid, min(60, 2**count + random.randint(0, 1)), reason)
        return
    rid = candidate["id"]
    await lock_rider(c, rid)
    if not await one(c, pool + " AND r.id=$5", *args, PENDING_LIMIT, rid):
        await schedule(c, oid, 1, "CONTENTION")
        return
    offer = await one(
        c,
        """WITH t AS (SELECT clock_timestamp() AS at)
        INSERT INTO offers(order_id,rider_id,round,created_at,deadline)
        SELECT $1,$2,$3,at,at+make_interval(secs=>$4) FROM t RETURNING id,deadline""",
        oid,
        rid,
        state["round"],
        s.offer_timeout_seconds,
    )
    assert offer
    await run(
        c,
        """UPDATE dispatch_state SET phase='OFFERED',empty_rounds=0,failures=0,
        next_due_at=$2,reason=NULL,updated_at=clock_timestamp() WHERE order_id=$1""",
        oid,
        offer["deadline"],
    )
    await event(c, oid, "offer", None, offer_id=offer["id"], round=state["round"])


@router.get("/{id}/offers")
async def offers(
    id: UUID, actor: Principal, db: Database, request: Request
) -> dict[str, list[dict[str, str]]]:
    self_only(actor, id)
    s: Settings = request.app.state.settings
    async with db.connect() as c:
        rows = await all_rows(
            c,
            """SELECT f.id AS offer_id,f.order_id FROM offers f
          JOIN orders o ON o.id=f.order_id JOIN riders r ON r.id=f.rider_id
          JOIN dispatch_state d ON d.order_id=o.id JOIN rider_locations l ON l.rider_id=r.id
          WHERE f.rider_id=$1 AND f.state='PENDING' AND f.deadline>clock_timestamp()
          AND o.status='READY' AND d.phase='OFFERED' AND r.available AND r.active_count<r.capacity
          AND l.received_at>clock_timestamp()-make_interval(secs=>$2)
          AND ST_DWithin(l.position,o.pickup,$3) ORDER BY f.deadline,f.id""",
            id,
            s.location_freshness_seconds,
            s.radius_meters,
        )
        return {"offers": [{key: str(value) for key, value in row.items()} for row in rows]}
