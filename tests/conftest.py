import asyncio
import os
from collections.abc import AsyncIterator, Iterator
from urllib.parse import urlsplit
from uuid import uuid4

import asyncpg
import pytest
from alembic import command
from alembic.config import Config
from dotenv import load_dotenv
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.core.settings import Settings
from app.main import create_app


@pytest.fixture(scope="session")
def dsn() -> str:
    """Prevent accidental tests against a non-test database."""
    load_dotenv()
    url = os.environ["TEST_DATABASE_URL"]
    target = urlsplit(url)
    if target.path != "/tomato_test" or target.hostname not in {"localhost", "127.0.0.1"}:
        pytest.fail("Tests require a disposable local tomato_test database")
    return url


async def temporary_database(dsn: str, name: str, create: bool) -> None:
    c = await asyncpg.connect(dsn)
    try:
        if create:
            await c.execute(f"CREATE DATABASE {name}")
            target = await asyncpg.connect(dsn.rsplit("/", 1)[0] + "/" + name)
            try:
                await target.execute("CREATE EXTENSION postgis; CREATE EXTENSION pgmq")
            finally:
                await target.close()
        else:
            await c.execute(f"DROP DATABASE {name}")
    finally:
        await c.close()


@pytest.fixture(scope="session")
def migrated(dsn: str) -> Iterator[str]:
    """Exercise the full migration chain only in a fresh throwaway sibling database."""
    name = "tomato_check_" + uuid4().hex
    url = dsn.rsplit("/", 1)[0] + "/" + name
    cfg = Config("alembic.ini")
    cfg.attributes["dsn"] = url
    asyncio.run(temporary_database(dsn, name, True))
    try:
        command.upgrade(cfg, "head")
        command.downgrade(cfg, "base")
        command.upgrade(cfg, "head")
        yield url
    finally:
        asyncio.run(temporary_database(dsn, name, False))


@pytest.fixture
async def app(migrated: str) -> AsyncIterator[FastAPI]:
    settings = Settings.model_validate(
        {
            "database_url": migrated,
            "listener_database_url": migrated,
            "jwt_secret_key": uuid4().hex,
            "payment_webhook_secret": uuid4().hex,
            "enable_eval_endpoints": True,
            "dispatch_enabled": True,
            "enable_batching": True,
            "groq_api_key": "",
        }
    )
    api = create_app(settings)
    async with api.router.lifespan_context(api):
        yield api


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield http


@pytest.fixture
async def dispatch_db(migrated: str) -> AsyncIterator[asyncpg.Connection]:
    """Only reset synthetic actors in the randomly named, session-local test database."""
    conn = await asyncpg.connect(migrated, server_settings={"search_path": "tomato,public"})
    try:
        await conn.execute(
            "TRUNCATE tomato.users CASCADE; SELECT pgmq.purge_queue('tomato_dispatch')"
        )
        yield conn
    finally:
        await conn.close()
