"""Raw signed requests, immutable provider IDs and serialized settlement."""

import hmac
import re
import time
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.http import Body, Problem
from app.infrastructure.db import Database, one, run
from app.modules.orders import event, missing

router = APIRouter(prefix="/api/payments", tags=["mock payments"])


class PaymentData(Body):
    order_id: UUID
    amount: int = Field(gt=0, le=2**63 - 1, strict=True)


class PaymentEvent(Body):
    id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$")
    type: Literal["payment.succeeded", "payment.failed"]
    data: PaymentData


def verify(secret: str, headers: list[str], body: bytes) -> PaymentEvent:
    """Authenticate the transmitted bytes before JSON decoding."""
    if not headers:
        raise Problem(401, "INVALID_SIGNATURE", "Missing signature.")
    match = re.fullmatch(r"t=([0-9]{1,16}),v1=([0-9a-fA-F]{64})", headers[0])
    if len(headers) != 1 or not match:
        raise Problem(400, "MALFORMED_SIGNATURE", "Check signature format.")
    stamp, provided = match.groups()
    digest = hmac.digest(secret.encode(), stamp.encode("ascii") + b"." + body, "sha256")
    if not hmac.compare_digest(digest, bytes.fromhex(provided)):
        raise Problem(401, "INVALID_SIGNATURE", "Invalid signature.")
    if abs(int(time.time()) - int(stamp)) > 300:
        raise Problem(401, "SIGNATURE_EXPIRED", "Timestamp outside tolerance.")
    try:
        return PaymentEvent.model_validate_json(body)
    except ValidationError as exc:
        raise Problem(422, "INVALID_PAYMENT_EVENT", "Invalid event.") from exc


async def refund(c: AsyncConnection, oid: UUID) -> None:
    await run(
        c,
        """INSERT INTO refund_actions(order_id,amount)
        SELECT order_id,amount FROM payments WHERE order_id=$1 AND state='SUCCEEDED'
        ON CONFLICT DO NOTHING""",
        oid,
    )


async def settle(c: AsyncConnection, p: PaymentEvent) -> str:
    oid = p.data.order_id
    order = await one(c, "SELECT status,total FROM orders WHERE id=$1 FOR UPDATE", oid)
    pay = await one(c, "SELECT state FROM payments WHERE order_id=$1 FOR UPDATE", oid)
    if not order or not pay:
        raise missing()
    if p.data.amount != order["total"]:
        raise Problem(409, "AMOUNT_MISMATCH", "Amount differs from order total.")
    new = "SUCCEEDED" if p.type == "payment.succeeded" else "FAILED"
    apply = pay["state"] not in ("SUCCEEDED", new)
    outcome = "applied" if apply else "ignored"
    unique = await one(
        c,
        """INSERT INTO payment_events(id,order_id,type,amount,outcome)
        VALUES($1,$2,$3,$4,$5) ON CONFLICT(id) DO NOTHING RETURNING id""",
        p.id,
        oid,
        p.type,
        p.data.amount,
        outcome,
    )
    if not unique:
        raise Problem(409, "EVENT_REPLAYED", "Event already processed.")
    if apply:
        await run(
            c,
            """UPDATE payments SET state=$2,settled_at=CASE WHEN $2='SUCCEEDED'
            THEN clock_timestamp() END WHERE order_id=$1""",
            oid,
            new,
        )
        if order["status"] == "CANCELLED":
            await refund(c, oid)
        await event(c, oid, "payment", None, state=new)
    return outcome


def webhook_schema() -> dict[str, object]:
    """Describe the signed payload without triggering JSON parsing before verification."""
    schema = PaymentEvent.model_json_schema()
    schema["properties"]["data"] = schema.pop("$defs")["PaymentData"]
    return {
        "parameters": [
            {
                "name": "X-Signature",
                "in": "header",
                "required": True,
                "schema": {"type": "string"},
                "description": "t=<unix seconds>,v1=<hex digest> over timestamp, dot and exact body bytes",
            }
        ],
        "requestBody": {"required": True, "content": {"application/json": {"schema": schema}}},
    }


@router.post("/webhook", openapi_extra=webhook_schema())
async def webhook(request: Request, db: Database) -> dict[str, str]:
    secret = request.app.state.settings.payment_webhook_secret.get_secret_value()
    if not secret:
        raise Problem(503, "WEBHOOK_DISABLED", "Payments are not configured.")
    p = verify(secret, request.headers.getlist("x-signature"), await request.body())
    async with db.begin() as c:
        return {"id": p.id, "outcome": await settle(c, p)}
