"""One read-only, owner-scoped summary for customer support."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine

from app.infrastructure.db import one, run
from app.modules.auth import Actor
from app.modules.eta import FIELDS, JOINS, minutes
from app.modules.orders import missing


@dataclass(frozen=True)
class Facts:
    status: str
    payment: str
    phase_seconds: float
    paid_seconds: float | None = None
    assigned_seconds: float | None = None
    offline: bool = False
    empty_search_seconds: float | None = None
    unsuccessful: bool = False
    pickup_eta: int | None = None
    eta: int | None = None
    version: int = 0


def classify(f: Facts) -> str:
    """Use phase-specific thresholds. No recorded evidence means no causal claim."""
    if f.status in {"CANCELLED", "DELIVERED"}:
        return "UNKNOWN"
    if f.offline:
        return "RIDER_OFFLINE"
    if f.status == "PLACED":
        if f.payment == "PENDING" and f.phase_seconds >= 120:
            return "PAYMENT_PENDING"
        if f.paid_seconds is not None and f.paid_seconds >= 300:
            return "RESTAURANT_DELAY"
    if f.status == "ACCEPTED" and f.phase_seconds >= 1200:
        return "RESTAURANT_DELAY"
    if f.status == "READY":
        if f.assigned_seconds is not None:
            return "PICKUP_DELAY" if f.assigned_seconds >= 600 else "UNKNOWN"
        if f.phase_seconds >= 60:
            if f.empty_search_seconds is not None and f.empty_search_seconds <= 60:
                return "NO_AVAILABLE_RIDER"
            if f.unsuccessful:
                return "RIDER_ACCEPTANCE_DELAY"
    if (
        f.status == "PICKED_UP"
        and f.pickup_eta is not None
        and f.phase_seconds > 60 * (f.pickup_eta + 5)
    ):
        return "DELIVERY_DELAY"
    return "UNKNOWN"


async def get_order_summary(db: AsyncEngine, actor: Actor, oid: UUID, freshness: int) -> Facts:
    """Bind both authenticated principal and order on every tool call."""
    actor.require("customer")
    async with db.begin() as c:
        await run(c, "SET TRANSACTION READ ONLY")
        row = await one(
            c,
            f"""SELECT o.status,o.version,p.state,
          extract(epoch FROM clock_timestamp()-e.occurred_at)::float AS elapsed,
          extract(epoch FROM clock_timestamp()-p.settled_at)::float AS paid,
          extract(epoch FROM clock_timestamp()-a.started_at)::float AS assigned,
          CASE WHEN d.reason='NO_AVAILABLE_RIDER' AND d.phase IN ('QUEUED','PARKED') THEN
           extract(epoch FROM clock_timestamp()-d.updated_at)::float END AS empty_age,
          d.phase IN ('OFFERED','QUEUED') AND EXISTS(SELECT 1 FROM offers f
              WHERE f.order_id=o.id AND f.round=d.round AND f.state IN ('EXPIRED','REJECTED')) AS unsuccessful,
          (e.facts->>'pickup_eta')::integer AS pickup_eta,{FIELDS}
          FROM orders o JOIN users u ON u.id=o.customer_id AND u.enabled AND u.role='customer'
          JOIN payments p ON p.order_id=o.id
          JOIN LATERAL (SELECT occurred_at,facts FROM order_events WHERE order_id=o.id
            AND kind='status' ORDER BY version DESC LIMIT 1) e ON true
          LEFT JOIN dispatch_state d ON d.order_id=o.id {JOINS}
          WHERE o.id=$1 AND o.customer_id=$2""",
            oid,
            actor.id,
            freshness,
        )
    if not row:
        raise missing()
    return Facts(
        status=row["status"],
        payment=row["state"],
        phase_seconds=row["elapsed"],
        paid_seconds=row["paid"],
        assigned_seconds=row["assigned"],
        offline=row["received_at"] is not None and not row["fresh"],
        empty_search_seconds=row["empty_age"],
        unsuccessful=bool(row["unsuccessful"]),
        pickup_eta=row["pickup_eta"],
        eta=minutes(row),
        version=row["version"],
    )
