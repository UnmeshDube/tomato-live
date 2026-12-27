"""Restricted database operator console for queue health and parked work."""

import argparse
import asyncio
from uuid import UUID

from app.core.settings import Settings
from app.infrastructure.db import all_rows, engine, one
from app.modules.recovery import redrive


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--redrive", type=UUID)
    args = parser.parse_args()
    db = engine(Settings().database_url.get_secret_value(), 1)
    try:
        async with db.begin() as c:
            if args.redrive:
                print("queued" if await redrive(c, args.redrive) else "ineligible")
            print(
                await one(
                    c,
                    """SELECT count(*) backlog,min(enqueued_at) oldest,
                (SELECT max(last_seen) FROM worker_heartbeats) heartbeat FROM pgmq.q_tomato_dispatch""",
                )
            )
            for row in await all_rows(
                c, "SELECT order_id,reason FROM dispatch_state WHERE phase='PARKED'"
            ):
                print(row)
    finally:
        await db.dispose()


if __name__ == "__main__":
    asyncio.run(main())
