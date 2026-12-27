"""Offer identity and rider capacity checks share a consistent lock order."""

from uuid import UUID

from fastapi import APIRouter, Request
from sqlalchemy import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.http import Problem
from app.core.settings import Settings
from app.infrastructure.db import Database, one, run
from app.modules.auth import Principal
from app.modules.dispatch import lock_rider
from app.modules.locations import self_only
from app.modules.orders import event

router = APIRouter(prefix="/api/riders", tags=["dispatch"])


async def lock_offer(c: AsyncConnection, offer: UUID, rider: UUID) -> RowMapping:
    """Only use immutable identifiers until all competing paths have been serialized."""
    ids = await one(c, "SELECT order_id FROM offers WHERE id=$1 AND rider_id=$2", offer, rider)
    if not ids:
        raise Problem(404, "OFFER_NOT_FOUND", "Offer not found.")
    oid = ids["order_id"]
    await run(c, "SELECT id FROM orders WHERE id=$1 FOR UPDATE", oid)
    await run(c, "SELECT order_id FROM dispatch_state WHERE order_id=$1 FOR UPDATE", oid)
    await lock_rider(c, rider)
    await run(c, "SELECT id FROM offers WHERE id=$1 FOR UPDATE", offer)
    row = await one(
        c,
        """SELECT f.*,o.status,d.phase,r.active_count,r.capacity,r.available,
        a.id assignment_id,clock_timestamp()>=f.deadline AS expired
        FROM offers f JOIN orders o ON o.id=f.order_id JOIN riders r ON r.id=f.rider_id
        JOIN dispatch_state d ON d.order_id=o.id LEFT JOIN assignments a ON a.offer_id=f.id
        WHERE f.id=$1 AND r.id=$2""",
        offer,
        rider,
    )
    if not row:
        raise Problem(404, "OFFER_NOT_FOUND", "Offer not found.")
    return row


def require_pending(row: RowMapping) -> None:
    if row["state"] == "EXPIRED" or (row["state"] == "PENDING" and row["expired"]):
        raise Problem(409, "OFFER_EXPIRED", "The acceptance deadline passed.")
    if row["status"] != "READY" or row["phase"] != "OFFERED" or row["state"] != "PENDING":
        raise Problem(409, "OFFER_UNAVAILABLE", "Offer no longer active.")


async def claim(c: AsyncConnection, s: Settings, row: RowMapping) -> UUID:
    require_pending(row)
    if row["active_count"] >= row["capacity"]:
        raise Problem(409, "RIDER_FULL", "No remaining capacity.")
    # Sample one wall time inside the guarded write, after waiting for every relevant lock.
    result = await one(
        c,
        """WITH t AS MATERIALIZED (SELECT clock_timestamp() AS at),
        checks AS (SELECT f.deadline>t.at AS in_time,
          l.received_at>t.at-make_interval(secs=>$2) AS fresh,
          ST_DWithin(l.position,o.pickup,$3) AS near
          FROM offers f JOIN orders o ON o.id=f.order_id
          LEFT JOIN rider_locations l ON l.rider_id=f.rider_id CROSS JOIN t WHERE f.id=$1),
        claimed AS (UPDATE riders SET active_count=active_count+1,occupancy_version=occupancy_version+1
          FROM checks WHERE id=$4 AND available AND active_count<capacity
          AND in_time AND fresh AND near RETURNING occupancy_version)
        SELECT checks.*,(SELECT occupancy_version FROM claimed) AS version FROM checks""",
        row["id"],
        s.location_freshness_seconds,
        s.radius_meters,
        row["rider_id"],
    )
    assert result
    if not result["in_time"]:
        raise Problem(409, "OFFER_EXPIRED", "The acceptance deadline passed.")
    if not result["fresh"]:
        raise Problem(409, "RIDER_OFFLINE", "Send a fresh position first.")
    if not result["version"]:
        raise Problem(409, "RIDER_INELIGIBLE", "Rider no longer eligible.")
    await run(
        c, "UPDATE offers SET state='ACCEPTED',resolved_at=clock_timestamp() WHERE id=$1", row["id"]
    )
    new = await one(
        c,
        """INSERT INTO assignments(order_id,rider_id,offer_id,start_version)
        VALUES($1,$2,$3,$4) RETURNING id""",
        row["order_id"],
        row["rider_id"],
        row["id"],
        result["version"],
    )
    assert new
    await run(
        c,
        """UPDATE dispatch_state SET phase='ASSIGNED',updated_at=clock_timestamp(),
        next_due_at=NULL WHERE order_id=$1""",
        row["order_id"],
    )
    await event(c, row["order_id"], "assignment", row["rider_id"], assignment_id=new["id"])
    assignment_id: UUID = new["id"]
    return assignment_id


@router.post("/{id}/offers/{offerId}/accept")
async def accept(
    id: UUID, offerId: UUID, actor: Principal, db: Database, request: Request
) -> dict[str, str]:
    self_only(actor, id)
    s: Settings = request.app.state.settings
    if not s.dispatch_enabled:
        raise Problem(503, "DISABLED", "Dispatch disabled.")
    async with db.begin() as c:
        row = await lock_offer(c, offerId, id)
        assignment = row["assignment_id"] or await claim(c, s, row)
        return {
            "assignment_id": str(assignment),
            "order_id": str(row["order_id"]),
            "offer_id": str(offerId),
            "order_status": row["status"],
        }
