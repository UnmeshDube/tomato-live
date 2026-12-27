"""Latest-only positions using database receipt time."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter
from pydantic import AwareDatetime, Field

from app.core.http import Problem
from app.infrastructure.db import Database, one, run
from app.modules.auth import Actor, Principal
from app.modules.evaluation import Point

router = APIRouter(prefix="/api/riders", tags=["riders"])


class Ping(Point):
    sequence: int | None = Field(None, ge=0, le=2**63 - 1, strict=True)
    observed_at: AwareDatetime | None = None


def self_only(actor: Actor, rider: UUID) -> None:
    actor.require("rider")
    if actor.id != rider:
        raise Problem(404, "RIDER_NOT_FOUND", "Rider not found.")


@router.post("/{id}/location")
async def location(id: UUID, body: Ping, actor: Principal, db: Database) -> dict[str, datetime]:
    self_only(actor, id)
    async with db.begin() as c:
        row = await one(
            c,
            """INSERT INTO rider_locations AS l(rider_id,position,received_at,sequence,observed_at)
            VALUES($1,ST_SetSRID(ST_MakePoint($2,$3),4326),statement_timestamp(),$4,$5)
            ON CONFLICT(rider_id) DO UPDATE SET position=EXCLUDED.position,
            received_at=EXCLUDED.received_at,sequence=COALESCE(EXCLUDED.sequence,l.sequence),
            observed_at=COALESCE(EXCLUDED.observed_at,l.observed_at)
            WHERE EXCLUDED.received_at>l.received_at
            AND (l.sequence IS NULL OR EXCLUDED.sequence IS NULL OR EXCLUDED.sequence>l.sequence)
            AND (l.observed_at IS NULL OR EXCLUDED.observed_at IS NULL OR EXCLUDED.observed_at>l.observed_at)
            RETURNING received_at""",
            id,
            body.lng,
            body.lat,
            body.sequence,
            body.observed_at,
        )
        if not row:
            raise Problem(409, "STALE_LOCATION", "A newer position is already recorded.")
        await run(c, "SELECT pg_notify('tomato_riders',$1)", str(id))
        return {"received_at": row["received_at"]}


# A stable statement timestamp lets every candidate use the same freshness threshold.
CANDIDATES = """SELECT r.id,ST_Distance(l.position,o.pickup) AS metres
FROM orders o JOIN rider_locations l ON ST_DWithin(l.position,o.pickup,$2)
JOIN riders r ON r.id=l.rider_id JOIN users u ON u.id=r.id
WHERE o.id=$1 AND u.enabled AND r.available AND r.active_count<r.capacity
AND l.received_at>statement_timestamp()-make_interval(secs=>$3)
"""
RANK = " ORDER BY metres,r.id"
