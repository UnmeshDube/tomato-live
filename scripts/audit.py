"""Reconstruct capacity from durable versioned history on a controlled database."""

import asyncio
import json

from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.settings import Settings
from app.infrastructure.db import engine, one


async def audit(db: AsyncEngine) -> dict[str, int]:
    async with db.connect() as c:
        row = await one(
            c,
            """WITH changes AS (
          SELECT rider_id,start_version v,1 delta FROM assignments
          UNION ALL SELECT rider_id,end_version,-1 FROM assignments WHERE ended_at IS NOT NULL
        ), trace AS (
          SELECT rider_id,v,row_number() over w AS expected,sum(delta) over w AS carried
          FROM changes WINDOW w AS (PARTITION BY rider_id ORDER BY v ROWS UNBOUNDED PRECEDING)
        ), intervals_checked AS (
          SELECT started_at,lag(ended_at,1,'-infinity') OVER (PARTITION BY order_id ORDER BY started_at,id) prior
          FROM assignments
        )
        SELECT (SELECT count(*) FROM trace JOIN riders ON id=rider_id
                  WHERE carried<0 OR carried>capacity OR v<>expected) AS capacity_violations,
               (SELECT count(*) FROM intervals_checked WHERE prior IS NULL OR prior>started_at) AS duplicate_assignments,
               (SELECT count(*) FROM riders r WHERE r.active_count<>(SELECT count(*) FROM assignments a
                   WHERE a.rider_id=r.id AND ended_at IS NULL) OR r.occupancy_version<>
                   (SELECT count(*) FROM changes WHERE rider_id=r.id)) AS counter_mismatches,
               (SELECT coalesce(max(carried),0) FROM trace) AS peak_per_rider,
               (SELECT count(*) FROM assignments) AS assignments""",
        )
    assert row
    return {key: int(value) for key, value in row.items()}


async def main() -> None:
    db = engine(Settings().database_url.get_secret_value(), 1)
    try:
        result = await audit(db)
        print(json.dumps(result))
        if any(
            result[k]
            for k in ("capacity_violations", "duplicate_assignments", "counter_mismatches")
        ):
            raise SystemExit(1)
    finally:
        await db.dispose()


if __name__ == "__main__":
    asyncio.run(main())
