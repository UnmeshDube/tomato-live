"""PostgreSQL-enforced fixed windows shared by all API replicas."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.http import Problem
from app.infrastructure.db import one


async def enforce(db: AsyncEngine, user: UUID, path: str, limit: int) -> None:
    """Keep independent budgets for periodic rider traffic."""
    scope = "actions"
    if path.endswith("/location"):
        scope, limit = "location", max(limit, 30)
    elif path.endswith("/offers"):
        scope, limit = "offers", max(limit, 90)
    async with db.begin() as c:
        row = await one(
            c,
            """INSERT INTO request_limits AS old(user_id,scope,window_start,hits)
            VALUES($1,$2,date_trunc('minute',statement_timestamp()),1)
            ON CONFLICT(user_id,scope) DO UPDATE SET
            hits=CASE WHEN old.window_start<excluded.window_start THEN 1 ELSE least(old.hits+1,$3::integer+1) END,
            window_start=greatest(old.window_start,excluded.window_start)
            RETURNING hits,greatest(1,ceil(extract(epoch FROM
              window_start+interval '1 minute'-clock_timestamp())))::integer AS retry""",
            user,
            scope,
            limit,
        )
    if row and row["hits"] > limit:
        err = Problem(429, "RATE_LIMITED", "Try again in the next window.")
        err.headers = {"Retry-After": str(row["retry"])}
        raise err
