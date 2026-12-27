from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine


def engine(url: str, size: int = 4) -> AsyncEngine:
    """Keep a bounded pool per process and prefer private application tables."""
    return create_async_engine(
        url.replace("postgresql://", "postgresql+asyncpg://", 1),
        pool_size=size,
        max_overflow=0,
        pool_pre_ping=True,
        hide_parameters=True,
        connect_args={
            "server_settings": {
                "search_path": "tomato,public,extensions",
                "timezone": "UTC",
                "lock_timeout": "4s",
            }
        },
    )


def get_engine(request: Request) -> AsyncEngine:
    db: AsyncEngine = request.app.state.db
    return db


Database = Annotated[AsyncEngine, Depends(get_engine)]


async def one(c: AsyncConnection, sql: str, *args: object) -> RowMapping | None:
    """Fetch at most one record with positional driver parameters."""
    return (await c.exec_driver_sql(sql, args)).mappings().one_or_none()


async def all_rows(c: AsyncConnection, sql: str, *args: object) -> list[RowMapping]:
    return list((await c.exec_driver_sql(sql, args)).mappings())


async def run(c: AsyncConnection, sql: str, *args: object) -> None:
    await c.exec_driver_sql(sql, args)
