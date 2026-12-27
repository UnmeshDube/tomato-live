"""Order transitions serialize on the order before touching dependent resources."""

from uuid import UUID

from fastapi import APIRouter, Request
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.http import Body, Problem
from app.infrastructure.db import Database, one
from app.modules.auth import Actor, Principal
from app.modules.orders import Order, event, missing, summary
from app.modules.payments import refund
from app.modules.queue import close, schedule

router = APIRouter(prefix="/api/orders", tags=["orders"])


class Change(Body):
    status: str


def denied() -> Problem:
    return Problem(409, "INVALID_ORDER_TRANSITION", "Transition denied.")


async def change(c: AsyncConnection, oid: UUID, actor: Actor, target: str) -> Order:
    order = await one(c, "SELECT * FROM orders WHERE id=$1 FOR UPDATE", oid)
    if not order:
        raise missing()
    current = order["status"]
    if actor.role != "admin" and actor.id not in (order["customer_id"], order["restaurant_id"]):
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
        await close(c, oid)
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
    await event(c, oid, "status", actor.id, previous=current, status=target)
    return summary(updated)


@router.post("/{id}/status")
async def update_status(
    id: UUID, body: Change, actor: Principal, db: Database, request: Request
) -> Order:
    if body.status == "READY" and not request.app.state.settings.dispatch_enabled:
        raise denied()
    async with db.begin() as c:
        return await change(c, id, actor, body.status)
