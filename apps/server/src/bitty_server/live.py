"""Direct, authenticated SSE delivery for watches without Google Web Push.

Bounded in-memory replay; no durable notification or approval queue. The
existing agent board remains the source of truth. One stream per connection,
no per-watch polling or background microphone. Watch revocation is checked
on reconnect, before delivery and at each heartbeat.
"""

import asyncio
import secrets
from collections import OrderedDict, deque
from contextlib import asynccontextmanager
from collections.abc import Callable

from aiohttp import web


class LiveFeed:
    def __init__(self, replay: int = 128, heartbeat: float = 50.0):
        self.epoch = secrets.token_hex(8)
        self.sequence = 0
        self.events: deque[tuple[int, bytes]] = deque(maxlen=replay)
        self.changed = asyncio.Condition()
        self.connections: dict[str, int] = {}
        self.floors: OrderedDict[str, int] = OrderedDict()
        self.heartbeat = heartbeat

    @property
    def connected(self) -> int:
        return sum(self.connections.values())

    def cursor(self, value: int) -> str:
        return f"{self.epoch}:{value}"

    def start_at(self, last_id: str | None) -> tuple[int, bool]:
        # Fresh/revoked pairing or server restart: request a board resync, not
        # historical data from before that watch was connected.
        if last_id and last_id.startswith(self.epoch + ":"):
            try:
                last = int(last_id.split(":", 1)[1])
            except ValueError:
                last = -1
            oldest = self.events[0][0] if self.events else self.sequence + 1
            if oldest - 1 <= last <= self.sequence:
                return last, False
        return self.sequence, True

    async def publish(self, plain: bytes) -> bool:
        async with self.changed:
            self.sequence += 1
            self.events.append((self.sequence, plain))
            self.changed.notify_all()
            return self.connected > 0

    @asynccontextmanager
    async def attach(self, watch: str):
        # A network transition may briefly leave an older TCP stream open.
        if self.connected >= 32 or self.connections.get(watch, 0) >= 2:
            raise web.HTTPServiceUnavailable(text="too many live connections")
        self.connections[watch] = self.connections.get(watch, 0) + 1
        try:
            yield
        finally:
            count = self.connections.get(watch, 1) - 1
            if count <= 0:
                self.connections.pop(watch, None)
            else:
                self.connections[watch] = count

    async def after(self, cursor: int) -> tuple[list[tuple[int, bytes]], bool]:
        async with self.changed:
            try:
                await asyncio.wait_for(self.changed.wait_for(lambda: self.sequence > cursor), self.heartbeat)
            except TimeoutError:
                return [], False
            if self.events and cursor < self.events[0][0] - 1:
                return [], True
            return [item for item in self.events if item[0] > cursor], False

    async def serve(self, request: web.Request, watch: str, authorized: Callable[[], bool]) -> web.StreamResponse:
        async with self.attach(watch):
            response = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-store", "X-Accel-Buffering": "no"})
            await response.prepare(request)
            cursor, _ = self.start_at(request.headers.get("Last-Event-ID"))
            floor = self.floors.setdefault(watch, self.sequence)
            self.floors.move_to_end(watch)
            if len(self.floors) > 256:
                self.floors.popitem(last=False)
            if cursor < floor:
                cursor = self.sequence
            try:
                # Always sync the board after reconnect, including when replay
                # is available (the previous server-side item may have expired).
                # A reconnect with replay must not advance its cursor past replay.
                await response.write(f"id: {self.cursor(cursor)}\nevent: sync\ndata: {{}}\n\n".encode())
                while authorized():
                    events, lost = await self.after(cursor)
                    if not authorized():
                        break
                    if lost:
                        cursor = self.sequence
                        await response.write(f"id: {self.cursor(cursor)}\nevent: sync\ndata: {{}}\n\n".encode())
                    elif not events:
                        await response.write(b": heartbeat\n\n")
                    else:
                        for cursor, data in events:
                            if not authorized():
                                return response
                            # `push.said()` emits single-line JSON (embedded newlines escaped).
                            await response.write(f"id: {self.cursor(cursor)}\nevent: push\ndata: ".encode() + data + b"\n\n")
            except (ConnectionResetError, BrokenPipeError):
                pass
            return response
