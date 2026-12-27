"""Enqueue only from the transaction changing authoritative order state."""

import json
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection

from app.infrastructure.db import one, run

QUEUE = "tomato_dispatch"


async def schedule(
    c: AsyncConnection, oid: UUID, delay: int = 0, reason: str | None = None
) -> None:
    """A newer generation makes delayed or redelivered older jobs harmless."""
    row = await one(
        c,
        """INSERT INTO dispatch_state(order_id,generation,phase,next_due_at)
        VALUES($1,1,'QUEUED',clock_timestamp())
        ON CONFLICT(order_id) DO UPDATE SET generation=dispatch_state.generation+1,
        phase='QUEUED',updated_at=clock_timestamp(),reason=$3,
        next_due_at=clock_timestamp()+make_interval(secs=>$2) RETURNING generation""",
        oid,
        delay,
        reason,
    )
    assert row
    job = json.dumps({"order_id": str(oid), "generation": row["generation"]})
    await run(c, "SELECT pgmq.send($1,$2::jsonb,$3::integer)", QUEUE, job, delay)


async def close(c: AsyncConnection, oid: UUID) -> None:
    await run(
        c,
        """UPDATE dispatch_state SET phase='CLOSED',generation=generation+1,
        updated_at=clock_timestamp(),next_due_at=NULL WHERE order_id=$1""",
        oid,
    )
