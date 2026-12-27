"""Seeded workload over public HTTP. This client never opens a database."""

import argparse
import asyncio
import json
import math
import os
import platform
import random
import time
from collections import Counter
from typing import Any
from urllib.parse import urlsplit

import httpx
from dotenv import load_dotenv

from scripts.sign_payment import signed

type Actor = dict[str, Any]


def auth(actor: Actor) -> dict[str, str]:
    return {"Authorization": "Bearer " + actor["token"]}


def percentile(values: list[float], p: int) -> float | None:
    return round(sorted(values)[math.ceil(len(values) * p / 100) - 1], 3) if values else None


class Simulation:
    def __init__(self, args: argparse.Namespace, client: httpx.AsyncClient, secret: str):
        self.args = args
        self.client = client
        self.secret = secret
        self.near = {"lat": args.latitude, "lng": 74.5815}
        self.errors: Counter[str] = Counter()
        self.events: Counter[str] = Counter()
        self.submitted: dict[str, float] = {}
        self.ready: dict[str, float] = {}
        self.assigned: dict[str, float] = {}
        self.delivered: dict[str, float] = {}
        self.busy: Counter[str] = Counter()
        self.pings: list[float] = []
        self.tasks: list[asyncio.Task[None]] = []
        self.ignored: set[str] = set()
        self.violations = 0
        self.peak = 0
        self.stop = asyncio.Event()
        self.complete = asyncio.Event()

    def now(self) -> float:
        return time.monotonic() - self.start

    async def request(
        self, label: str, url: str, method: str = "POST", **kwargs: Any
    ) -> Actor | None:
        try:
            r = await self.client.request(method, url, **kwargs)
            if not r.is_success:
                self.errors[f"{label}:{r.status_code}"] += 1
                return None
            data: Actor = r.json()
            return data
        except httpx.TimeoutException:
            self.errors["timeout"] += 1
        except (httpx.HTTPError, ValueError):
            self.errors["transport"] += 1
        return None

    async def track(self, oid: str, user: Actor) -> None:
        try:
            async with self.client.stream(
                "GET", f"/api/orders/{oid}/track", headers=auth(user), timeout=25
            ) as stream:
                stream.raise_for_status()
                async for line in stream.aiter_lines():
                    if line.startswith("event: "):
                        self.events[line[7:]] += 1
        except httpx.HTTPError:
            self.errors["sse"] += 1

    async def submit(self, i: int, people: Actor) -> None:
        await asyncio.sleep(i * min(0.08, self.args.duration * 0.6 / self.args.orders))
        if self.now() >= self.args.duration:
            return
        user = people["customers"][i % len(people["customers"])]
        restaurant = people["restaurants"][i % len(people["restaurants"])]
        cart = {
            "restaurant_id": restaurant["id"],
            "items": [{"sku": "TEST-1", "quantity": 1}],
            "delivery_location": self.near,
        }
        order = await self.request(
            "order",
            "/api/orders",
            headers=auth(user) | {"Idempotency-Key": f"sim-{self.args.seed}-{i}"},
            json=cart,
        )
        if not order:
            return
        oid = order["id"]
        self.submitted[oid] = self.now()
        if i < 3:
            self.tasks.append(asyncio.create_task(self.track(oid, user)))
        raw, h = signed(self.secret, oid, order["total"])
        if not await self.request("pay", "/api/payments/webhook", content=raw, headers=h):
            return
        for state in ("ACCEPTED", "READY"):
            if not await self.request(
                state, f"/api/orders/{oid}/status", headers=auth(restaurant), json={"status": state}
            ):
                return
        self.ready[oid] = self.now()

    async def deliver(self, oid: str, rider: Actor) -> None:
        for state, delay in (("PICKED_UP", 2), ("DELIVERED", 6)):
            await asyncio.sleep(delay)
            if not await self.request(
                state, f"/api/orders/{oid}/status", headers=auth(rider), json={"status": state}
            ):
                return
        self.delivered[oid] = self.now()
        if len(self.delivered) == self.args.orders:
            self.complete.set()
        self.busy[rider["id"]] -= 1

    async def move(self, rider: Actor, index: int) -> None:
        rng = random.Random(self.args.seed + index)
        tick = 0
        while not self.stop.is_set():
            await asyncio.sleep(max(0, tick * 5 + index / self.args.riders - self.now()))
            if self.stop.is_set():
                return
            point = {k: v + rng.uniform(-0.003, 0.003) for k, v in self.near.items()}
            if await self.request(
                "ping",
                f"/api/riders/{rider['id']}/location",
                headers=auth(rider),
                json=point | {"sequence": tick},
            ):
                self.pings.append(self.now())
            tick += 1

    async def ride(self, rider: Actor, index: int) -> None:
        rng = random.Random(self.args.seed * 10000 + index)
        rid = rider["id"]
        url = f"/api/riders/{rid}/offers"
        h = auth(rider)
        await asyncio.sleep(index / self.args.riders)
        while not self.stop.is_set():
            data = await self.request("offers", url, "GET", headers=h)
            for offer in (data or {}).get("offers", []):
                # The first acceptance can fill the last slot in this same list.
                if self.busy[rid] >= self.args.capacity:
                    break
                fid, oid = offer["offer_id"], offer["order_id"]
                if fid in self.ignored or oid not in self.submitted:
                    continue
                if rng.random() < self.args.ignore_rate:
                    self.ignored.add(fid)
                    continue
                if not await self.request("accept", f"{url}/{fid}/accept", headers=h):
                    continue
                if oid in self.assigned:
                    self.violations += 1
                    continue
                self.assigned[oid] = self.now()
                self.busy[rid] += 1
                self.peak = max(self.peak, self.busy[rid])
                if self.busy[rid] > self.args.capacity:
                    self.violations += 1
                self.tasks.append(asyncio.create_task(self.deliver(oid, rider)))
            await asyncio.sleep(2)

    async def run(self) -> dict[str, Any]:
        a = self.args
        people = await self.request(
            "actors",
            "/api/eval/actors",
            json={
                "riders": a.riders,
                "customers": min(200, a.orders),
                "restaurants": 10,
                "near": self.near,
                "rider_capacity": a.capacity,
            },
        )
        if people is None:
            raise SystemExit(f"Actor generation failed: {dict(self.errors)}")
        self.start = time.monotonic()
        loops = [
            asyncio.create_task(fn(r, i))
            for i, r in enumerate(people["riders"])
            for fn in (self.move, self.ride)
        ]
        submits = [asyncio.create_task(self.submit(i, people)) for i in range(a.orders)]
        try:
            await asyncio.sleep(a.duration)
            try:
                await asyncio.wait_for(self.complete.wait(), a.drain)
            except TimeoutError:
                pass
        finally:
            self.stop.set()
            for task in loops + submits + self.tasks:
                if not task.done():
                    task.cancel()
            for result in await asyncio.gather(
                *loops, *submits, *self.tasks, return_exceptions=True
            ):
                if isinstance(result, Exception):
                    self.errors[type(result).__name__] += 1
        latency = [max(0, t - self.ready[o]) for o, t in self.assigned.items() if o in self.ready]
        counts = {
            "submitted": self.submitted,
            "ready": self.ready,
            "assigned": self.assigned,
            "delivered": self.delivered,
        }
        return {
            "platform": platform.system(),
            "python": platform.python_version(),
            "seed": a.seed,
            "riders": a.riders,
            "capacity": a.capacity,
            "target": a.orders,
            "window_seconds": a.duration,
            "elapsed": round(self.now(), 2),
            "at_deadline": {k: sum(t <= a.duration for t in v.values()) for k, v in counts.items()},
            "after_drain": {k: len(v) for k, v in counts.items()},
            "unassigned": len(self.ready.keys() - self.assigned.keys()),
            "ignored": len(self.ignored),
            "submitted_per_second": round(
                sum(t <= a.duration for t in self.submitted.values()) / a.duration, 3
            ),
            "assignment_seconds": {f"p{p}": percentile(latency, p) for p in [50, 95, 99]},
            "locations_per_second": round(sum(t <= a.duration for t in self.pings) / a.duration, 3),
            "sse": dict(self.events),
            "errors": dict(self.errors),
            "timeouts": self.errors["timeout"],
            "observed_peak": self.peak,
            "violations": self.violations,
        }


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--approved-remote", action="store_true")
    for name, default in [
        ("riders", 100),
        ("orders", 300),
        ("capacity", 2),
        ("duration", 120),
        ("seed", 42),
        ("drain", 30),
    ]:
        parser.add_argument("--" + name, type=int, default=default)
    parser.add_argument("--latitude", type=float, default=16.8524)
    parser.add_argument("--ignore-rate", type=float, default=0.04)
    args = parser.parse_args()
    target = urlsplit(args.base_url)
    if target.hostname not in ("127.0.0.1", "localhost", "::1") and (
        not args.approved_remote or target.scheme != "https"
    ):
        parser.error("Use loopback or an explicitly approved HTTPS deployment.")
    if (
        min(args.duration, args.orders, args.riders, args.capacity) < 1
        or not 0 <= args.ignore_rate <= 1
    ):
        parser.error("Check counts and ignore rate.")
    load_dotenv()
    async with httpx.AsyncClient(
        base_url=args.base_url, limits=httpx.Limits(max_connections=36), timeout=15, trust_env=False
    ) as http:
        result = await Simulation(args, http, os.environ["PAYMENT_WEBHOOK_SECRET"]).run()
        print(json.dumps(result, indent=2))
        if (
            result["violations"]
            or result["errors"]
            or result["at_deadline"]["submitted"] != args.orders
            or result["after_drain"]["assigned"] != args.orders
        ):
            raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
