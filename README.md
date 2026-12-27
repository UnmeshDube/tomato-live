# Tomato Live

A food delivery assessment API with PostgreSQL-backed dispatch. See the [architecture](ARCHITECTURE.md), [contract](docs/API.md) and [feature checklist](docs/IMPLEMENTATION_PLAN.md).

## Local development

Use Python 3.12–3.14, uv and Docker Compose with BuildKit. Copy `.env.example` to `.env` and set a random URL-safe POSTGRES_PASSWORD, JWT_SECRET_KEY and a separate local PAYMENT_WEBHOOK_SECRET. Use only synthetic data. Never commit these values.

```sh
uv sync --locked
docker compose up -d --build --wait db
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy tests
```

The local database exposes port 55432 on loopback. Initialization creates tomato and tomato_test with PostGIS and pgmq. Existing volumes skip initialization. See [database setup](docs/DATABASE.md). No live URL or availability guarantee yet.

## Engineering record

Codex drafted the design and implemented the local database setup and integration proof with owner direction. Each feature commit records tests and significant decisions. See the [implementation record](docs/IMPLEMENTATION_PLAN.md) for review status and limitations.

## API

Run `uv run alembic upgrade head`, then `uv run uvicorn app.main:create_app --factory --no-access-log`. Open [local Swagger UI](http://127.0.0.1:8000/docs). Check `/health` and `/ready` separately. Password accounts use `POST /api/auth/login`, then `GET /api/auth/me` with the bearer token. See [security](docs/SECURITY.md).
