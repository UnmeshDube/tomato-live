"""Groq chooses an allow-listed read. Python renders verified facts."""

import asyncio
import json
from dataclasses import asdict
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request
from groq import AsyncGroq, GroqError
from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.http import Body, Problem
from app.core.settings import Settings
from app.infrastructure.db import Database, run
from app.modules.auth import Actor, Principal
from app.modules.evidence import Facts, classify, get_order_summary
from app.modules.orders import owned

router = APIRouter(prefix="/api/support", tags=["support"])


class Ask(Body):
    order_id: UUID
    question: str = Field(min_length=1, max_length=500)


REASONS = {
    "PAYMENT_PENDING": "Payment is still pending.",
    "RESTAURANT_DELAY": "The restaurant stage has exceeded its expected time.",
    "NO_AVAILABLE_RIDER": "The latest search found no eligible rider nearby.",
    "RIDER_ACCEPTANCE_DELAY": "Earlier delivery offers expired or were declined.",
    "PICKUP_DELAY": "The rider has not picked up the order within the expected time.",
    "DELIVERY_DELAY": "Delivery has exceeded the estimate recorded at pickup.",
    "RIDER_OFFLINE": "The rider has stopped sending fresh location updates.",
    "UNKNOWN": "There is not enough evidence to confirm a reason for delay.",
}


async def select_tool(s: Settings, intent: str) -> tuple[str, str]:
    """Only canonical, non-identifying text leaves the process. Disable SDK retries."""
    expected = "get_dispatch_history" if intent == "delay" else "get_order_summary"
    if s.groq_api_key.get_secret_value():
        try:
            async with (
                asyncio.timeout(4),
                AsyncGroq(api_key=s.groq_api_key.get_secret_value(), max_retries=0) as api,
            ):
                result = await api.chat.completions.create(
                    model=s.groq_model,
                    messages=[
                        {
                            "role": "user",
                            "content": "Why is my order late?"
                            if intent == "delay"
                            else "Where is my order?",
                        }
                    ],
                    tools=[
                        {
                            "type": "function",
                            "function": {
                                "name": name,
                                "description": description,
                                "parameters": {
                                    "type": "object",
                                    "properties": {},
                                    "additionalProperties": False,
                                },
                            },
                        }
                        for name, description in (
                            ("get_order_summary", "Read status and ETA"),
                            ("get_dispatch_history", "Explain delay evidence"),
                        )
                    ],
                    tool_choice="required",
                )
                calls = result.choices[0].message.tool_calls
                if (
                    calls
                    and len(calls) == 1
                    and calls[0].function.name == expected
                    and json.loads(calls[0].function.arguments) == {}
                ):
                    return expected, "groq"
        except (
            GroqError,
            TimeoutError,
            ValueError,
            TypeError,
            IndexError,
            AttributeError,
            OSError,
        ):
            pass
    return expected, "fallback"


async def get_dispatch_history(db: AsyncEngine, actor: Actor, oid: UUID, freshness: int) -> Facts:
    """Use the same ownership-bound query for current dispatch evidence."""
    return await get_order_summary(db, actor, oid, freshness)


def render(f: Facts, reason: str, delay: bool) -> str:
    status = {
        "PLACED": "Your order has been placed.",
        "ACCEPTED": "The restaurant is preparing your order.",
        "READY": "Your order is ready. "
        + (
            "A rider is assigned."
            if f.assigned_seconds is not None
            else "A rider has yet to accept."
        ),
        "PICKED_UP": "The rider has picked up your order.",
        "DELIVERED": "Your order was delivered.",
        "CANCELLED": "Your order was cancelled.",
    }[f.status]
    if f.status in {"CANCELLED", "DELIVERED"}:
        return status
    if f.payment == "FAILED":
        return status + " Payment failed."
    if delay:
        status += " " + REASONS[reason]
    return status + (
        " Arrival time is unknown." if f.eta is None else f" Estimated arrival in {f.eta} minutes."
    )


@router.post("/ask")
async def ask(body: Ask, actor: Principal, db: Database, request: Request) -> dict[str, Any]:
    actor.require("customer")
    async with db.connect() as c:
        await owned(c, body.order_id, actor)
    question = body.question.lower()
    if "late" in question or "delay" in question:
        intent = "delay"
    elif any(word in question for word in ("where", "eta", "when", "track", "status")):
        intent = "status"
    else:
        raise Problem(422, "UNSUPPORTED_QUESTION", "Ask about delivery status or delay.")
    s: Settings = request.app.state.settings
    name, mode = await select_tool(s, intent)
    tool = {"get_order_summary": get_order_summary, "get_dispatch_history": get_dispatch_history}[
        name
    ]
    facts = await tool(db, actor, body.order_id, s.location_freshness_seconds)
    reason = classify(facts)
    async with db.begin() as c:
        await run(
            c,
            """INSERT INTO delay_assessments(order_id,version,reason,evidence)
            VALUES($1,$2,$3,$4::jsonb)""",
            body.order_id,
            facts.version,
            reason,
            json.dumps(asdict(facts)),
        )
    return {
        "order_id": body.order_id,
        "answer": render(facts, reason, intent == "delay"),
        "reason": reason,
        "eta_minutes": facts.eta,
        "mode": mode,
    }


@router.get("/assessments/{id}")
async def assessments(id: UUID, actor: Principal, db: Database) -> list[dict[str, Any]]:
    actor.require("admin")
    async with db.connect() as c:
        rows = await c.exec_driver_sql(
            """SELECT reason,evidence,assessed_at,version FROM delay_assessments
            WHERE order_id=$1 ORDER BY assessed_at DESC LIMIT 50""",
            (id,),
        )
        return [dict(r) for r in rows.mappings()]
