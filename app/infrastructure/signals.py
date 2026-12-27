"""One dedicated PostgreSQL session per API process. Signals carry IDs only."""

import asyncio
from contextlib import suppress
from dataclasses import dataclass, field

import asyncpg


@dataclass(eq=False)
class Watch:
    order: str
    rider: str | None = None
    dirty: asyncio.Event = field(default_factory=asyncio.Event)
    reset: bool = False


class Signals:
    def __init__(self, url: str) -> None:
        self.url = url
        self.subscribers: set[Watch] = set()
        self.connected = asyncio.Event()
        self.connection: asyncpg.Connection | None = None

    def wake(self, conn: object, pid: int, channel: str, payload: object) -> None:
        for watch in self.subscribers:
            key = watch.order if channel == "tomato_orders" else watch.rider
            if key == payload:
                watch.dirty.set()

    async def listen(self) -> None:
        wait = 0.25
        while True:
            lost = asyncio.Event()
            try:
                c = await asyncpg.connect(self.url, timeout=5)
                self.connection = c
                c.add_termination_listener(lambda _conn, signal=lost: signal.set())
                for channel in ("tomato_orders", "tomato_riders"):
                    await c.add_listener(channel, self.wake)
                self.connected.set()
                wait = 0.25
                for watch in self.subscribers:
                    watch.reset = True
                    watch.dirty.set()
                await lost.wait()
            except (OSError, asyncpg.PostgresError, asyncpg.InterfaceError):
                pass
            finally:
                self.connected.clear()
                if self.connection:
                    self.connection.terminate()
                    self.connection = None
            await asyncio.sleep(wait)
            wait = min(wait * 2, 10)

    async def start(self) -> None:
        self.task = asyncio.create_task(self.listen())
        with suppress(TimeoutError):
            await asyncio.wait_for(self.connected.wait(), 2)

    async def stop(self) -> None:
        self.task.cancel()
        with suppress(asyncio.CancelledError):
            await self.task
        self.subscribers.clear()
