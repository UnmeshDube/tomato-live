"""Disposable synthetic actors and a minimal trusted catalog."""

from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Request
from pydantic import Field

from app.core.http import Body, Problem
from app.infrastructure.db import Database, all_rows, run
from app.modules.auth import Principal, issue

router = APIRouter(prefix="/api")
evaluation = APIRouter(prefix="/api/eval")


class Point(Body):
    lat: float = Field(ge=-90, le=90, strict=True)
    lng: float = Field(ge=-180, le=180, strict=True)


class Generate(Body):
    riders: int = Field(ge=0, le=1000, strict=True)
    customers: int = Field(ge=0, le=2000, strict=True)
    restaurants: int = Field(ge=0, le=500, strict=True)
    near: Point
    rider_capacity: int = Field(ge=1, le=100, strict=True)


@evaluation.post("/actors")
async def generate(
    body: Generate, request: Request, db: Database
) -> dict[str, list[dict[str, Any]]]:
    """Insert actors in sets, then return only the evaluator's fields."""
    groups = {"rider": body.riders, "restaurant": body.restaurants, "customer": body.customers}
    ids = {role: [uuid4() for _ in range(n)] for role, n in groups.items()}
    async with db.begin() as c:
        for role, users in ids.items():
            await run(c, "INSERT INTO users(id,role) SELECT unnest($1::uuid[]),$2", users, role)
        await run(
            c,
            "INSERT INTO riders(id,capacity) SELECT unnest($1::uuid[]),$2",
            ids["rider"],
            body.rider_capacity,
        )
        # Place actors in a small disk around the supplied point, including near the poles.
        points = """SELECT actor,ST_Project(ST_SetSRID(ST_MakePoint($2,$3),4326)::geography,
                  450*sqrt(random()),2*pi()*random()) FROM unnest($1::uuid[]) actor"""
        await run(
            c,
            "INSERT INTO rider_locations(rider_id,position) " + points,
            ids["rider"],
            body.near.lng,
            body.near.lat,
        )
        await run(
            c,
            "INSERT INTO restaurants(id,pickup) " + points,
            ids["restaurant"],
            body.near.lng,
            body.near.lat,
        )
        await run(
            c,
            "INSERT INTO menu_items(restaurant_id,sku,unit_price) SELECT unnest($1::uuid[]),'TEST-1',499",
            ids["restaurant"],
        )
    return {
        role + "s": [
            {
                "id": str(uid),
                "token": issue(request.app.state.settings, uid, role),
                **({"capacity": body.rider_capacity} if role == "rider" else {}),
            }
            for uid in users
        ]
        for role, users in ids.items()
    }


@router.get("/restaurants/{id}/menu")
async def menu(id: UUID, actor: Principal, db: Database) -> dict[str, list[dict[str, Any]]]:
    actor.require("customer")
    async with db.connect() as c:
        rows = await all_rows(
            c,
            "SELECT sku,unit_price FROM menu_items WHERE restaurant_id=$1 AND active ORDER BY sku",
            id,
        )
    if not rows:
        raise Problem(404, "MENU_NOT_FOUND", "No active menu found.")
    return {"items": [dict(row) for row in rows]}
