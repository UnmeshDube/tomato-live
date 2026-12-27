"""Optional pressure-based ranking without changing eligibility or payment."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.settings import Settings
from app.infrastructure.db import one
from app.modules.locations import RANK


async def ranking(c: AsyncConnection, s: Settings, oid: UUID) -> tuple[str, list[float]]:
    if not s.enable_surge:
        return RANK, []
    counts = await one(
        c,
        """SELECT
       (SELECT count(*) FROM orders other JOIN dispatch_state d ON d.order_id=other.id
         WHERE d.phase IN ('QUEUED','OFFERED') AND other.status='READY'
         AND ST_DWithin(other.pickup,o.pickup,$2)) AS demand,
       (SELECT coalesce(sum(r.capacity-r.active_count),0) FROM riders r
         JOIN users u ON u.id=r.id JOIN rider_locations l ON l.rider_id=r.id
         WHERE u.enabled AND r.available AND ST_DWithin(l.position,o.pickup,$2)
         AND l.received_at>statement_timestamp()-make_interval(secs=>$3)) AS supply
       FROM orders o WHERE o.id=$1""",
        oid,
        s.radius_meters,
        s.location_freshness_seconds,
    )
    if not counts or counts["supply"] >= counts["demand"]:
        return RANK, []
    penalty = s.radius_meters * 0.5 * (1 - counts["supply"] / counts["demand"])
    return (
        """ ORDER BY ST_Distance(l.position,o.pickup)+$6::float8*
        (r.active_count+(SELECT count(*) FROM offers f WHERE f.rider_id=r.id
        AND f.state='PENDING'))/r.capacity, metres,r.id""",
        [penalty],
    )
