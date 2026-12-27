"""Pair already-held slots, never assign orders outside the claim path."""

from uuid import UUID, uuid4

from fastapi import APIRouter
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.core.http import Problem
from app.infrastructure.db import Database, all_rows, one, run
from app.modules.auth import Principal
from app.modules.locations import self_only
from app.modules.orders import event

router = APIRouter(prefix="/api/riders", tags=["routes"])


async def pair(c: AsyncConnection, rider: UUID, ids: list[UUID]) -> bool:
    """Lock all orders in UUID order before the rider. Recheck the entire candidate."""
    if len(set(ids)) != 2:
        return False
    await run(c, "SELECT id FROM orders WHERE id=ANY($1::uuid[]) ORDER BY id FOR UPDATE", ids)
    await run(c, "SELECT id FROM riders WHERE id=$1 FOR UPDATE", rider)
    choice = await one(
        c,
        """WITH active AS (
      SELECT o.id,o.restaurant_id,o.dropoff,ST_Distance(o.pickup,o.dropoff) direct
        FROM orders o JOIN assignments a ON a.order_id=o.id JOIN riders r ON a.rider_id=r.id
        WHERE r.id=$1 AND r.active_count=2 AND a.ended_at IS NULL AND a.batch_id IS NULL
        AND o.id=ANY($2::uuid[]) AND o.status='READY')
      SELECT x.id first_id,y.id second_id FROM active x JOIN active y
        ON x.restaurant_id=y.restaurant_id AND x.id<>y.id
        WHERE x.direct+ST_Distance(x.dropoff,y.dropoff)<=1.20*y.direct
        ORDER BY x.direct,x.id LIMIT 1""",
        rider,
        ids,
    )
    if not choice:
        return False
    batch = uuid4()
    for stop, oid in enumerate([choice["first_id"], choice["second_id"]], 1):
        await run(
            c,
            "UPDATE assignments SET batch_id=$1,stop_number=$2 WHERE order_id=$3 AND ended_at IS NULL",
            batch,
            stop,
            oid,
        )
        await event(c, oid, "route", None)
    return True


async def plan_batches(db: AsyncEngine) -> None:
    async with db.connect() as c:
        groups = await all_rows(
            c,
            """SELECT a.rider_id,array_agg(o.id ORDER BY o.id) ids
           FROM assignments a JOIN orders o ON o.id=a.order_id JOIN riders r ON r.id=a.rider_id
           WHERE a.ended_at IS NULL AND a.batch_id IS NULL AND r.active_count=2 AND o.status='READY'
           GROUP BY a.rider_id,o.restaurant_id HAVING count(*)=2 ORDER BY a.rider_id""",
        )
    for group in groups:
        async with db.begin() as c:
            await pair(c, group["rider_id"], group["ids"])


async def check_stop(c: AsyncConnection, oid: UUID) -> None:
    blocked = await one(
        c,
        """SELECT 1 FROM assignments a JOIN assignments other
        ON other.batch_id=a.batch_id AND other.id<>a.id AND other.ended_at IS NULL
        JOIN orders o ON other.order_id=o.id
        WHERE a.order_id=$1 AND a.ended_at IS NULL AND (other.stop_number<a.stop_number OR o.status='READY')""",
        oid,
    )
    if blocked:
        raise Problem(409, "OUT_OF_ROUTE_ORDER", "Collect both orders and deliver in route order.")


@router.get("/{id}/route")
async def route(id: UUID, actor: Principal, db: Database) -> dict[str, list[str]]:
    self_only(actor, id)
    async with db.connect() as c:
        rows = await all_rows(
            c,
            """SELECT order_id FROM assignments WHERE rider_id=$1
            AND ended_at IS NULL AND batch_id IS NOT NULL ORDER BY batch_id,stop_number""",
            id,
        )
    return {"orders": [str(r["order_id"]) for r in rows]}
