"""Order transitions serialize on the order before touching dependent resources."""

from uuid import UUID

from fastapi import APIRouter, Request
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.http import Body, Problem
from app.infrastructure.db import Database, one, run
from app.modules.auth import Actor, Principal
from app.modules.batches import check_stop
from app.modules.eta import FIELDS, JOINS, minutes
from app.modules.orders import Order, OrderResponse, event, missing, summary
from app.modules.payments import refund
from app.modules.queue import close, schedule

router = APIRouter(prefix="/api/orders", tags=["orders"])


class Change(Body):
    status: str


def denied() -> Problem:
    return Problem(409, "INVALID_ORDER_TRANSITION", "Transition denied.")


async def release(c: AsyncConnection, oid: UUID, target: str, actor: UUID) -> None:
    """Caller holds order lock. Close at most one assignment and release exactly one slot."""
    await close(c, oid)
    linked = await one(
        c,
        """SELECT rider_id FROM assignments WHERE order_id=$1 AND ended_at IS NULL
      UNION SELECT rider_id FROM offers WHERE order_id=$1 AND state='PENDING'""",
        oid,
    )
    if not linked:
        return
    rid = linked["rider_id"]
    await run(c, "SELECT id FROM riders WHERE id=$1 FOR UPDATE", rid)
    await run(
        c,
        """UPDATE offers SET state='INVALIDATED',reason=$2,resolved_at=clock_timestamp()
            WHERE order_id=$1 AND state='PENDING'""",
        oid,
        target,
    )
    ended = await one(
        c,
        """UPDATE assignments SET ended_at=clock_timestamp(),end_reason=$2,
       end_version=(SELECT occupancy_version+1 FROM riders WHERE id=$3)
       WHERE order_id=$1 AND ended_at IS NULL RETURNING id""",
        oid,
        target,
        rid,
    )
    if ended:
        counter = await one(
            c,
            """UPDATE riders SET active_count=active_count-1,occupancy_version=occupancy_version+1
            WHERE id=$1 AND active_count>0 RETURNING id""",
            rid,
        )
        if not counter:
            raise Problem(409, "CAPACITY_MISMATCH", "Inconsistent delivery state.")
        await event(c, oid, "release", actor, assignment_id=ended["id"], reason=target)


async def change(
    c: AsyncConnection, oid: UUID, actor: Actor, target: str, freshness: int = 60
) -> Order:
    order = await one(c, "SELECT * FROM orders WHERE id=$1 FOR UPDATE", oid)
    if not order:
        raise missing()
    current = order["status"]
    if actor.role == "rider":
        if not await one(
            c,
            "SELECT id FROM assignments WHERE order_id=$1 AND rider_id=$2 AND ended_at IS NULL",
            oid,
            actor.id,
        ):
            raise missing()
    elif actor.role != "admin" and actor.id not in (order["customer_id"], order["restaurant_id"]):
        raise missing()
    if current in {"DELIVERED", "CANCELLED"}:
        raise denied()
    if target == "CANCELLED":
        actor.require("customer", "restaurant", "admin")
        if current not in {"PLACED", "ACCEPTED", "READY"} or (
            actor.role == "customer" and current != "PLACED"
        ):
            raise denied()
        await refund(c, oid)
        await release(c, oid, target, actor.id)
    elif (current, target) in {("READY", "PICKED_UP"), ("PICKED_UP", "DELIVERED")}:
        actor.require("rider")
        if target == "DELIVERED":
            await check_stop(c, oid)
            await release(c, oid, target, actor.id)
    elif target == "READY" and current == "ACCEPTED":
        actor.require("restaurant")
        await schedule(c, oid)
    elif target == "ACCEPTED" and current == "PLACED":
        actor.require("restaurant")
        paid = await one(c, "SELECT 1 FROM payments WHERE order_id=$1 AND state='SUCCEEDED'", oid)
        if not paid:
            raise Problem(409, "PAYMENT_REQUIRED", "Payment must succeed first.")
    else:
        raise denied()
    updated = await one(c, "UPDATE orders SET status=$2 WHERE id=$1 RETURNING *", oid, target)
    assert updated
    facts: dict[str, object] = {}
    if target == "PICKED_UP":
        route = await one(
            c,
            f"SELECT o.status,{FIELDS} FROM orders o {JOINS} WHERE o.id=$1 AND a.rider_id=$2",
            oid,
            actor.id,
            freshness,
        )
        if route:
            facts["pickup_eta"] = minutes(route)
    await event(c, oid, "status", actor.id, previous=current, status=target, **facts)
    return summary(updated)


@router.post("/{id}/status", response_model=OrderResponse)
async def update_status(
    id: UUID, body: Change, actor: Principal, db: Database, request: Request
) -> Order:
    if body.status == "READY" and not request.app.state.settings.dispatch_enabled:
        raise denied()
    async with db.begin() as c:
        return await change(
            c, id, actor, body.status, request.app.state.settings.location_freshness_seconds
        )
