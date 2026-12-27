"""Single-process asyncio dispatch loop. Scale by starting independent consumers."""

import asyncio
import logging
import time
from uuid import UUID, uuid4

from sqlalchemy import RowMapping
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.settings import Settings
from app.infrastructure.db import engine, one, run
from app.modules.batches import plan_batches
from app.modules.dispatch import match_order
from app.modules.queue import QUEUE
from app.modules.recovery import failure, sweep


async def lease(db: AsyncEngine, visibility: int = 15) -> RowMapping | None:
    async with db.begin() as c:
        return await one(c, "SELECT * FROM pgmq.read($1,$2,1)", QUEUE, visibility)


async def consume(db: AsyncEngine, s: Settings) -> bool:
    job = await lease(db)
    if not job:
        return False
    message = job["message"]
    try:
        oid = UUID(message["order_id"])
        generation = int(message["generation"])
    except (ValueError, KeyError, TypeError, AttributeError):
        async with db.begin() as c:
            await run(c, "SELECT pgmq.archive($1,$2::bigint)", QUEUE, job["msg_id"])
        logging.error("Archived malformed dispatch message %s", job["msg_id"])
        return True
    try:
        async with db.begin() as c:
            if job["read_ct"] > 5:
                await failure(c, oid, generation, job["read_ct"])
            else:
                await match_order(c, s, oid, generation)
    except Exception as exc:
        logging.error("Dispatch job failed: %s", type(exc).__name__)
        async with db.begin() as c:
            await failure(c, oid, generation, job["read_ct"])
    # A crash here leaves a redelivery, fenced by the phase and generation.
    async with db.begin() as c:
        await run(c, "SELECT pgmq.delete($1,$2::bigint)", QUEUE, job["msg_id"])
    return True


async def main() -> None:
    s = Settings()
    if not s.dispatch_enabled:
        raise SystemExit("Dispatch disabled")
    db = engine(s.database_url.get_secret_value(), 2)
    worker = uuid4()
    last = 0.0
    scanned = 0.0
    delay = 0.1
    try:
        while True:
            try:
                if time.monotonic() - last >= 5:
                    async with db.begin() as c:
                        await run(
                            c,
                            """INSERT INTO worker_heartbeats VALUES($1,clock_timestamp())
                            ON CONFLICT(id) DO UPDATE SET last_seen=EXCLUDED.last_seen""",
                            worker,
                        )
                    last = time.monotonic()
                if time.monotonic() - scanned >= 1:
                    await sweep(db, s)
                    if s.enable_batching:
                        await plan_batches(db)
                    scanned = time.monotonic()
                if await consume(db, s):
                    delay = 0.1
                    continue
            except Exception as exc:
                logging.error("Dispatch iteration failed: %s", type(exc).__name__)
            await asyncio.sleep(delay)
            delay = min(5.0, delay * 2)
    finally:
        await db.dispose()


if __name__ == "__main__":
    asyncio.run(main())
