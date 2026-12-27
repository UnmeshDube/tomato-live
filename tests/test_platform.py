import asyncio
from uuid import uuid4

import asyncpg
import pytest


async def test_extensions_transaction_and_redelivery(dsn: str) -> None:
    writer = await asyncpg.connect(dsn)
    observer = await asyncpg.connect(dsn)
    name = "probe_" + uuid4().hex
    signals: asyncio.Queue[str] = asyncio.Queue()

    def receive(conn: object, pid: int, channel: str, payload: object) -> None:
        signals.put_nowait(str(payload))

    try:
        distance = await writer.fetchval(
            "SELECT ST_Distance(ST_MakePoint(0,0)::geography,ST_MakePoint(1,0)::geography)"
        )
        assert distance == pytest.approx(111319.49, abs=1)
        await observer.add_listener(name, receive)
        await writer.execute("SELECT pgmq.create($1)", name)
        await writer.execute(f"CREATE TABLE {name} (state text)")
        read = "SELECT * FROM pgmq.read($1,1,1)"
        for commit in [False, True]:
            tx = writer.transaction()
            await tx.start()
            await writer.execute(f"INSERT INTO {name} VALUES ('READY')")
            msg_id = await writer.fetchval("SELECT pgmq.send($1,'{}'::jsonb)", name)
            await writer.execute("SELECT pg_notify($1,'ready')", name)
            assert await observer.fetchrow(read, name) is None
            if not commit:
                await tx.rollback()
                assert not await observer.fetch(f"SELECT * FROM {name}")
                assert await observer.fetchrow(read, name) is None
                assert signals.empty()
                continue
            await tx.commit()
            assert await asyncio.wait_for(signals.get(), 2) == "ready"
            assert await observer.fetchval(f"SELECT * FROM {name}") == "READY"
            row = await observer.fetchrow(read, name)
            assert row and row["msg_id"] == msg_id
            assert await writer.fetchrow(read, name) is None
            await asyncio.sleep(1.1)
            retry = await writer.fetchrow(read, name)
            assert retry and retry["msg_id"] == msg_id and retry["read_ct"] == 2
            assert await writer.fetchval("SELECT pgmq.delete($1,$2::bigint)", name, msg_id)
            assert await observer.fetchrow(read, name) is None
    finally:
        await writer.close()
        try:
            await observer.execute(f"DROP TABLE IF EXISTS {name}")
            await observer.execute("SELECT pgmq.drop_queue($1)", name)
        finally:
            await observer.close()
