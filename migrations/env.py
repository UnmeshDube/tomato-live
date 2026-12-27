"""Run migrations once with an explicit connection or the configured migration URL."""

import asyncio
import os

from alembic import context
from dotenv import load_dotenv
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine


def migrate(conn: Connection) -> None:
    context.configure(connection=conn, version_table_schema="public")
    with context.begin_transaction():
        context.run_migrations()


async def online() -> None:
    load_dotenv()
    url = context.config.attributes.get("dsn") or os.environ["DATABASE_URL"]
    db = create_async_engine(
        url.replace("postgresql://", "postgresql+asyncpg://", 1), hide_parameters=True
    )
    try:
        async with db.connect() as conn:
            await conn.exec_driver_sql("SET search_path=public,extensions")
            await conn.commit()
            await conn.run_sync(migrate)
    finally:
        await db.dispose()


asyncio.run(online())
