from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.core.http import Problem, install_errors
from app.core.settings import Settings
from app.infrastructure.db import engine, one
from app.infrastructure.signals import Signals
from app.modules import (
    auth,
    batches,
    claims,
    dispatch,
    evaluation,
    lifecycle,
    locations,
    orders,
    payments,
    recovery,
    support,
    tracking,
)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Construct a service with an independent connection pool."""
    s = settings or Settings()
    db = engine(s.database_url.get_secret_value())

    signals = Signals((s.listener_database_url or s.database_url).get_secret_value())

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        try:
            await signals.start()
            yield
        finally:
            await signals.stop()
            await db.dispose()

    app = FastAPI(title="Tomato Live", lifespan=lifespan)
    app.state.settings = s
    app.state.signals = signals
    app.include_router(tracking.router)
    app.state.db = db
    install_errors(app)
    app.include_router(auth.router)
    app.include_router(support.router)
    app.include_router(recovery.router)
    app.include_router(claims.router)
    app.include_router(dispatch.router)
    app.include_router(locations.router)
    app.include_router(lifecycle.router)
    app.include_router(payments.router)
    app.include_router(orders.router)
    app.include_router(evaluation.router)
    if s.enable_batching:
        app.include_router(batches.router)
    if s.enable_eval_endpoints:
        app.include_router(evaluation.evaluation)

    @app.get("/health")
    async def health() -> dict[str, bool]:
        return {"alive": True}

    @app.get("/ready")
    async def ready() -> dict[str, bool]:
        async with db.connect() as c:
            result = await one(
                c,
                """SELECT to_regclass('pgmq.q_tomato_dispatch') IS NOT NULL AND to_regclass('tomato.dispatch_state') IS NOT NULL AND
            count(*)=2 AS ok FROM pg_extension WHERE extname IN ('postgis','pgmq')""",
            )
        if not result or not result["ok"]:
            raise Problem(503, "NOT_READY", "Service is starting.")
        return {"ready": True}

    return app
