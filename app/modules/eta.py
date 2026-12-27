"""Distance estimates never disclose route coordinates."""

from math import asin, ceil, cos, radians, sin, sqrt

from sqlalchemy import RowMapping

FIELDS = """ST_X(o.pickup::geometry) px,ST_Y(o.pickup::geometry) py,
ST_X(o.dropoff::geometry) dx,ST_Y(o.dropoff::geometry) dy,
ST_X(l.position::geometry) lng,ST_Y(l.position::geometry) lat,l.received_at,
a.stop_number,ST_X(b.dropoff::geometry) bx,ST_Y(b.dropoff::geometry) by,
r.active_count,l.received_at>clock_timestamp()-make_interval(secs=>$3) fresh"""
JOINS = """LEFT JOIN assignments a ON a.order_id=o.id AND a.ended_at IS NULL
LEFT JOIN assignments other ON other.batch_id=a.batch_id AND other.id<>a.id AND other.ended_at IS NULL
LEFT JOIN orders b ON b.id=other.order_id
LEFT JOIN riders r ON r.id=a.rider_id LEFT JOIN rider_locations l ON l.rider_id=a.rider_id"""


def km(y1: float, x1: float, y2: float, x2: float) -> float:
    """Haversine distance on a sphere with mean radius 6,371 km."""
    a = (
        sin(radians(y2 - y1) / 2) ** 2
        + cos(radians(y1)) * cos(radians(y2)) * sin(radians(x2 - x1) / 2) ** 2
    )
    return 12742 * asin(sqrt(min(1.0, a)))


def minutes(row: RowMapping) -> int | None:
    if not row["fresh"] or (
        row["active_count"] != 1 and not (row["active_count"] == 2 and row["bx"] is not None)
    ):
        return None
    if row["stop_number"] == 2 and row["bx"] is not None:
        remainder = km(row["by"], row["bx"], row["dy"], row["dx"])
        if row["status"] == "PICKED_UP":
            return ceil(3 * (km(row["lat"], row["lng"], row["by"], row["bx"]) + remainder))
        to_restaurant = km(row["lat"], row["lng"], row["py"], row["px"])
        return ceil(
            2 + 3 * (to_restaurant + km(row["py"], row["px"], row["by"], row["bx"]) + remainder)
        )
    if row["status"] == "PICKED_UP":
        return ceil(km(row["lat"], row["lng"], row["dy"], row["dx"]) * 3)
    if row["status"] == "READY":
        legs = km(row["lat"], row["lng"], row["py"], row["px"]) + km(
            row["py"], row["px"], row["dy"], row["dx"]
        )
        return ceil(legs * 3 + 2)
    return None
