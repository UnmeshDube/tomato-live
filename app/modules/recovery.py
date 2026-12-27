"""Offer expiry and redelivery without holding locks across orders."""

from uuid import UUID

from fastapi import APIRouter, Response
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.core.settings import Settings
from app.infrastructure.db import Database, all_rows, one, run
from app.modules.auth import Principal
from app.modules.claims import lock_offer, require_pending
from app.modules.dispatch import lock_order
from app.modules.locations import self_only
from app.modules.orders import event
from app.modules.queue import schedule

router = APIRouter(prefix="/api/riders", tags=["dispatch"])


async def resolve(
    c: AsyncConnection, oid: UUID, offer: UUID, reason: str, rider: UUID | None = None
) -> None:
    row = await one(
        c,
        """UPDATE offers SET state=$2,reason=$2,resolved_at=clock_timestamp()
        WHERE id=$1 AND order_id=$3 AND state='PENDING' RETURNING round""",
        offer,
        reason,
        oid,
    )
    if row:
        await event(c, oid, "offer_closed", rider, reason=reason, round=row["round"])
        await schedule(c, oid, reason=reason)


@router.post("/{id}/offers/{offerId}/reject", status_code=204)
async def reject(id: UUID, offerId: UUID, actor: Principal, db: Database) -> Response:
    self_only(actor, id)
    async with db.begin() as c:
        row = await lock_offer(c, offerId, id)
        require_pending(row)
        await resolve(c, row["order_id"], offerId, "REJECTED", id)
    return Response(status_code=204)


DUE = """SELECT f.id,f.rider_id,f.deadline<=clock_timestamp() AS expired FROM offers f
    JOIN riders r ON r.id=f.rider_id JOIN orders o ON o.id=f.order_id
    LEFT JOIN rider_locations l ON l.rider_id=r.id
    WHERE f.state='PENDING' AND (f.deadline<=clock_timestamp() OR r.active_count>=r.capacity
    OR NOT r.available OR l.received_at IS NULL
    OR l.received_at<=clock_timestamp()-make_interval(secs=>$1)
    OR NOT ST_DWithin(l.position,o.pickup,$2))"""


async def sweep(db: AsyncEngine, s: Settings) -> None:
    """Identify candidates without locking, then recheck the exact offer after locks."""
    args = (s.location_freshness_seconds, s.radius_meters)
    async with db.connect() as c:
        rows = await all_rows(c, DUE + " ORDER BY f.deadline LIMIT 64", *args)
    for item in rows:
        async with db.begin() as c:
            row = await lock_offer(c, item["id"], item["rider_id"])
            if row["status"] != "READY" or row["phase"] != "OFFERED":
                continue
            due = await one(c, DUE + " AND f.id=$3", *args, item["id"])
            if due:
                await resolve(
                    c, row["order_id"], item["id"], "EXPIRED" if due["expired"] else "INVALIDATED"
                )


async def failure(c: AsyncConnection, oid: UUID, generation: int, reads: int) -> None:
    state = await lock_order(c, oid)
    if not state or state["phase"] != "QUEUED" or state["generation"] != generation:
        return
    attempts = max(state["failures"] + 1, reads)
    await run(c, "UPDATE dispatch_state SET failures=$2 WHERE order_id=$1", oid, attempts)
    if attempts >= 5:
        await run(
            c,
            """UPDATE dispatch_state SET phase='PARKED',reason='WORKER_ERROR',
            updated_at=clock_timestamp(),next_due_at=NULL WHERE order_id=$1""",
            oid,
        )
        await event(c, oid, "dispatch", None, reason="WORKER_ERROR")
    else:
        await schedule(c, oid, 2**attempts, "WORKER_ERROR")


async def redrive(c: AsyncConnection, oid: UUID) -> bool:
    state = await lock_order(c, oid)
    if not state or state["phase"] != "PARKED":
        return False
    await run(
        c,
        "UPDATE dispatch_state SET failures=0,empty_rounds=0,round=round+1 WHERE order_id=$1",
        oid,
    )
    await schedule(c, oid, reason="OPERATOR_RETRY")
    await event(c, oid, "dispatch", None, reason="OPERATOR_RETRY")
    return True
