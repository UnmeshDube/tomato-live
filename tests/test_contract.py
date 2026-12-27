"""Verify external names without deriving expectations from handler implementations."""

import tomllib
from pathlib import Path

from fastapi import FastAPI


def test_evaluator_paths(app: FastAPI) -> None:
    paths = app.openapi()["paths"]
    expected = {
        "/api/orders": "post",
        "/api/orders/{id}/status": "post",
        "/api/orders/{id}": "get",
        "/api/riders/{id}/location": "post",
        "/api/riders/{id}/offers": "get",
        "/api/riders/{id}/offers/{offerId}/accept": "post",
        "/api/orders/{id}/track": "get",
        "/api/payments/webhook": "post",
        "/api/support/ask": "post",
        "/api/eval/actors": "post",
    }
    for path, method in expected.items():
        assert method in paths[path]
    assert any(
        header["name"] == "Idempotency-Key" and header["required"]
        for header in paths["/api/orders"]["post"]["parameters"]
    )


def test_signature_and_event_stream_contract(app: FastAPI) -> None:
    paths = app.openapi()["paths"]
    hook = paths["/api/payments/webhook"]["post"]
    assert hook["parameters"][0]["name"] == "X-Signature" and hook["parameters"][0]["required"]
    data = hook["requestBody"]["content"]["application/json"]["schema"]["properties"]["data"]
    assert set(data["required"]) == {"order_id", "amount"}
    assert (
        "text/event-stream" in paths["/api/orders/{id}/track"]["get"]["responses"]["200"]["content"]
    )


def test_one_image_and_one_migration_owner() -> None:
    api, worker = [
        tomllib.loads(Path("deploy", f"{name}.toml").read_text()) for name in ("api", "worker")
    ]
    assert api["build"] == worker["build"]
    assert api["deploy"]["preDeployCommand"] == ["alembic upgrade head"]
    assert "preDeployCommand" not in worker["deploy"]
    assert worker["deploy"]["startCommand"] == "python -m app.workers.dispatch"
