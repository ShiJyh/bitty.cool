"""Direct, authenticated SSE delivery for watches without Google Web Push.

Bounded in-memory replay; no durable notification or approval queue. The
existing agent board remains the source of truth. One stream per connection,
no per-watch polling or background microphone. Watch revocation is checked
on reconnect, before delivery and at each heartbeat.
"""

import asyncio
import json
import secrets
import time
from pathlib import Path
from collections import OrderedDict, deque
from contextlib import asynccontextmanager
from collections.abc import Callable

from aiohttp import web


class LiveFeed:
    def __init__(self, replay: int = 128, heartbeat: float = 50.0, poll_seconds: int = 120, poll_seconds_file: Path | None = None):
        self.epoch = secrets.token_hex(8)
        self.sequence = 0
        self.events: deque[tuple[int, bytes]] = deque(maxlen=replay)
        self.changed = asyncio.Condition()
        self.connections: dict[str, int] = {}
        self.floors: OrderedDict[str, int] = OrderedDict()
        self.heartbeat = heartbeat
        self.poll_seconds = min(3600, max(60, poll_seconds))
        self.poll_seconds_file = poll_seconds_file
        self.pollers: OrderedDict[str, float] = OrderedDict()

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
            fresh_for = max(360, 3 * self.interval_seconds())
            return self.connected > 0 or any(time.monotonic() - last <= fresh_for for last in self.pollers.values())

    def interval_seconds(self) -> int:
        """Server operator may update a private interval file without restart."""
        if self.poll_seconds_file is not None:
            try:
                return min(3600, max(60, int(self.poll_seconds_file.read_text().strip())))
            except (OSError, ValueError):
                pass
        return self.poll_seconds

    def poll(self, watch: str, last_id: str | None) -> dict:
        """Short, authenticated request; no long-running waiter or connection.

        A cursor belongs to this watch's connection history. First poll/new
        server epoch asks the agent board to resync, not pre-pair history.
        """
        interval = self.interval_seconds()
        self.pollers[watch] = time.monotonic()
        self.pollers.move_to_end(watch)
        if len(self.pollers) > 256:
            self.pollers.popitem(last=False)
        cursor, sync = self.start_at(last_id)
        floor = self.floors.setdefault(watch, self.sequence)
        self.floors.move_to_end(watch)
        if len(self.floors) > 256:
            self.floors.popitem(last=False)
        if cursor < floor:
            cursor, sync = self.sequence, True
        events = [json.loads(data) for seq, data in self.events if seq > cursor]
        return {"cursor": self.cursor(self.sequence), "sync": sync, "events": events, "interval_seconds": interval}

    def forget(self, watch: str) -> None:
        self.pollers.pop(watch, None)
        self.floors.pop(watch, None)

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
