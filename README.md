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

## Generate a test identity

Only in an isolated synthetic environment, set ENABLE_EVAL_ENDPOINTS=true and restart the API. Use the [first-order example](docs/API.md#first-order-with-generated-actors) to generate accounts, then use the customer token to fetch the restaurant menu. Evaluation identities have no password. Stop exposing the generator outside assessment runs. Revision 002 adds the profile, catalog and latest-location tables. Its downgrade discards those records.

## Delivery journey

Start `uv run python -m app.workers.dispatch` separately from the API. Follow [the request examples](docs/API.md) in order. Generate actors, create an order, send the signed payment, have the restaurant post ACCEPTED then READY, keep the rider location fresh, list offers, accept and post PICKED_UP then DELIVERED. Run `uv run python -m scripts.dispatch_ops` to inspect worker health and backlog. [Dispatch recovery](docs/DISPATCH.md) explains retry behavior.

## Simulator

Run `uv run python -m scripts.simulator --riders 100 --orders 300 --duration 120 --capacity 2` against a local isolated instance. See [verification and workload settings](docs/TESTING.md) for both runs, and use `uv run python -m scripts.audit` to check the full assignment history beyond API observations.

## Hosting

The [deployment guide](docs/DEPLOYMENT.md) covers two Railway service configurations sharing a Dockerfile, a single migration owner and Supabase setup. Use synthetic data only. No public service URL has been verified.
