"""Order creation, versioned events and authorized reads."""

import hashlib
import json
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Header
from pydantic import Field
from sqlalchemy import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.http import Body, Problem
from app.infrastructure.db import Database, all_rows, one, run
from app.modules.auth import Actor, Principal
from app.modules.evaluation import Point

router = APIRouter(prefix="/api/orders", tags=["orders"])
type Order = dict[str, Any]


class OrderResponse(Body):
    id: UUID
    status: str
    total: int


class Item(Body):
    sku: str = Field(min_length=1, max_length=64)
    quantity: int = Field(gt=0, le=1000, strict=True)


class Cart(Body):
    restaurant_id: UUID
    items: list[Item] = Field(min_length=1, max_length=100)
    delivery_location: Point


async def event(
    c: AsyncConnection, order: UUID, kind: str, actor: UUID | None, **facts: object
) -> None:
    """Increment under the order lock and notify only at commit."""
    await run(
        c,
        """WITH updated AS (UPDATE orders SET version=version+1 WHERE id=$1 RETURNING version)
        INSERT INTO order_events(order_id,version,kind,actor_id,facts)
        SELECT $1,version,$2,$3,$4::jsonb FROM updated""",
        order,
        kind,
        actor,
        json.dumps(facts, default=str),
    )
    await run(c, "SELECT pg_notify('tomato_orders',$1)", str(order))


def summary(row: RowMapping) -> Order:
    return {"id": str(row["id"]), "status": row["status"], "total": row["total"]}


def missing() -> Problem:
    return Problem(404, "ORDER_NOT_FOUND", "Order not found.")


async def owned(c: AsyncConnection, oid: UUID, actor: Actor) -> RowMapping:
    row = await one(c, "SELECT * FROM orders WHERE id=$1", oid)
    if row and (actor.role == "admin" or actor.id in (row["customer_id"], row["restaurant_id"])):
        return row
    if (
        row
        and actor.role == "rider"
        and await one(
            c,
            "SELECT 1 FROM assignments WHERE order_id=$1 AND rider_id=$2 AND ended_at IS NULL",
            oid,
            actor.id,
        )
    ):
        return row
    raise missing()


async def reserve(c: AsyncConnection, user: UUID, key: str, digest: str, oid: UUID) -> Order | None:
    """The unique insert waits for an overlapping request. A new statement sees its commit."""
    inserted = await one(
        c,
        """INSERT INTO idempotency_keys(customer_id,operation,key,digest,order_id)
        VALUES($1,'create',$2,$3,$4) ON CONFLICT(customer_id,operation,key) DO NOTHING RETURNING order_id""",
        user,
        key,
        digest,
        oid,
    )
    if inserted:
        return None
    prior = await one(
        c,
        "SELECT digest,response FROM idempotency_keys WHERE customer_id=$1 AND operation='create' AND key=$2",
        user,
        key,
    )
    if not prior or prior["digest"] != digest:
        raise Problem(409, "IDEMPOTENCY_CONFLICT", "Key already used with a different cart.")
    response: Order = prior["response"]
    return response


async def place(c: AsyncConnection, user: UUID, key: str, cart: Cart) -> Order:
    cart.items.sort(key=lambda item: item.sku)
    items = {i.sku: i.quantity for i in cart.items}
    if len(items) != len(cart.items):
        raise Problem(422, "DUPLICATE_SKU", "Combine identical items.")
    digest = hashlib.sha256(cart.model_dump_json().encode()).hexdigest()
    oid = uuid4()
    replay = await reserve(c, user, key, digest, oid)
    if replay is not None:
        return replay
    menu = await all_rows(
        c,
        """SELECT sku,unit_price FROM menu_items WHERE restaurant_id=$1 AND active
                         AND sku=ANY($2::text[])""",
        cart.restaurant_id,
        list(items),
    )
    total = sum(row["unit_price"] * items[row["sku"]] for row in menu)
    if len(menu) != len(items) or total > 2**63 - 1:
        raise Problem(422, "INVALID_CART", "Check item availability and quantities.")
    point = cart.delivery_location
    await run(
        c,
        """INSERT INTO orders(id,customer_id,restaurant_id,pickup,dropoff,total)
      SELECT $1,$2,id,pickup,ST_SetSRID(ST_MakePoint($4,$5),4326),$6 FROM restaurants WHERE id=$3""",
        oid,
        user,
        cart.restaurant_id,
        point.lng,
        point.lat,
        total,
    )
    await c.exec_driver_sql(
        "INSERT INTO order_items VALUES($1,$2,$3,$4)",
        [(oid, r["sku"], items[r["sku"]], r["unit_price"]) for r in menu],
    )
    await run(c, "INSERT INTO payments(order_id,amount) VALUES($1,$2)", oid, total)
    await event(c, oid, "status", user, status="PLACED")
    result = {"id": str(oid), "status": "PLACED", "total": total}
    await run(
        c,
        "UPDATE idempotency_keys SET response=$2::jsonb,http_status=201 WHERE order_id=$1",
        oid,
        json.dumps(result),
    )
    return result


@router.post("", status_code=201, response_model=OrderResponse)
async def create(
    cart: Cart,
    actor: Principal,
    db: Database,
    key: Annotated[str, Header(alias="Idempotency-Key")],
) -> Order:
    actor.require("customer")
    if not key or not key.strip() or len(key) > 128:
        raise Problem(
            400, "IDEMPOTENCY_KEY_REQUIRED", "Supply a nonblank key of up to 128 characters."
        )
    async with db.begin() as c:
        return await place(c, actor.id, key.strip(), cart)


@router.get("/{id}", response_model=OrderResponse)
async def get_order(id: UUID, actor: Principal, db: Database) -> Order:
    async with db.connect() as c:
        return summary(await owned(c, id, actor))
