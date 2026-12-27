"""Sign a synthetic event locally. Never print the configured secret."""

import argparse
import hmac
import json
import time
from uuid import uuid4

from app.core.settings import Settings


def signed(
    secret: str,
    order_id: str,
    amount: int,
    event_id: str | None = None,
    kind: str = "payment.succeeded",
    stamp: str | None = None,
) -> tuple[bytes, dict[str, str]]:
    stamp = stamp or str(int(time.time()))
    raw = json.dumps(
        {
            "id": event_id or "evt_" + uuid4().hex,
            "type": kind,
            "data": {"order_id": order_id, "amount": amount},
        },
        separators=(",", ":"),
    ).encode()
    signature = hmac.new(secret.encode(), stamp.encode() + b"." + raw, "sha256").hexdigest()
    return raw, {"Content-Type": "application/json", "X-Signature": f"t={stamp},v1={signature}"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("order_id")
    parser.add_argument("amount", type=int)
    args = parser.parse_args()
    key = Settings().payment_webhook_secret.get_secret_value()
    if not key:
        parser.error("Configure PAYMENT_WEBHOOK_SECRET")
    body, headers = signed(key, args.order_id, args.amount)
    print("X-Signature:", headers["X-Signature"])
    print(body.decode())
