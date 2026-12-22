"""Private, durable notifications over short watch polls (and legacy SSE).

Only the authenticated watch's cursor acknowledges receipt. Replays are
at-least-once within TTL/cap; the watch deduplicates the existing message IDs.
The agent board remains the authority for still-pending approvals: persisted
chamber events are refresh nudges only, never executable/stale approval text.
"""

import asyncio
import json
import os
import re
import secrets
import sqlite3
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from contextlib import asynccontextmanager
from pathlib import Path

from aiohttp import web

# The watch parser accepts at most 128 events in one response.
BATCH = 128
RETENTION = 24 * 60 * 60
METRICS_RETENTION = 7 * 24 * 60 * 60
METRICS_INTERVAL = 300
METRICS_CAP = 2048
METRICS_WINDOW = 48 * 60 * 60
METRIC_LIMITS = {
    "battery_pct": 100,
    "charging": 1,
    "poll_ok": 2**31 - 1,
    "poll_fail": 2**31 - 1,
    "last_latency_ms": 120_000,
}


def watch_metrics(query: Mapping[str, str]) -> dict[str, int | None]:
    """Only bounded integers; absent/invalid fields never break notification delivery."""
    metrics = {}
    for key, cap in METRIC_LIMITS.items():
        value = query.get(key)
        if value is not None and re.fullmatch(r"[0-9]{1,10}", value):
            number = int(value)
            metrics[key] = number if number <= cap else None
        else:
            metrics[key] = None
    return metrics


class NotificationStore:
    """SQLite in Bitty's private mounted state; independent of optional Postgres.

    Each write transaction is bounded. One server process owns this queue,
    with a lock for the worker threads which keep filesystem I/O off asyncio.
    """

    def __init__(self, path: Path | None, replay: int, clock: Callable[[], float]):
        self.clock, self.replay = clock, max(1, replay)
        self.lock = threading.RLock()
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            # SQLite creates sidecar journals with the DB's mode. The private
            # file is made 0600 before any application data is written.
            fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
            try:
                os.fchmod(fd, 0o600)
            finally:
                os.close(fd)
        self.db = sqlite3.connect(
            str(path) if path is not None else ":memory:", check_same_thread=False
        )
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=DELETE")
        self.db.execute("PRAGMA secure_delete=ON")
        with self.db:
            self.db.executescript("""
                CREATE TABLE IF NOT EXISTS feed_meta (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    epoch TEXT NOT NULL, sequence INTEGER NOT NULL,
                    pruned_through INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS feed_events (
                    seq INTEGER PRIMARY KEY, msg TEXT NOT NULL UNIQUE,
                    expires INTEGER NOT NULL, body BLOB NOT NULL
                );
                CREATE INDEX IF NOT EXISTS feed_expiry ON feed_events(expires);
                CREATE TABLE IF NOT EXISTS feed_watch (
                    watch TEXT PRIMARY KEY, floor INTEGER NOT NULL,
                    ack INTEGER NOT NULL, issued INTEGER NOT NULL,
                    last_poll REAL, metrics_at REAL,
                    battery_pct INTEGER, charging INTEGER,
                    poll_ok INTEGER, poll_fail INTEGER, last_latency_ms INTEGER
                );
                CREATE TABLE IF NOT EXISTS feed_metrics (
                    watch TEXT NOT NULL, at REAL NOT NULL,
                    battery_pct INTEGER, charging INTEGER,
                    poll_ok INTEGER, poll_fail INTEGER, last_latency_ms INTEGER,
                    PRIMARY KEY(watch, at)
                );
            """)
            self.db.execute(
                "INSERT OR IGNORE INTO feed_meta(id, epoch, sequence) VALUES(1, ?, 0)",
                (secrets.token_hex(8),),
            )
            self._prune()
        self.epoch = self._meta()["epoch"]

    def close(self):
        with self.lock:
            self.db.close()

    def _meta(self):
        return self.db.execute("SELECT * FROM feed_meta WHERE id=1").fetchone()

    def sequence(self) -> int:
        with self.lock:
            return self._meta()["sequence"]

    def _enroll(self, watch: str, floor: int):
        self.db.execute(
            "INSERT OR IGNORE INTO feed_watch(watch, floor, ack, issued) VALUES(?, ?, ?, ?)",
            (watch, floor, floor, floor),
        )

    def _prune(self):
        now = self.clock()
        sequence = self._meta()["sequence"]
        args = (now, sequence - self.replay)
        removed = self.db.execute(
            "SELECT MAX(seq) FROM feed_events WHERE expires <= ? OR seq <= ?",
            args,
        ).fetchone()[0]
        if removed is not None:
            self.db.execute(
                "UPDATE feed_meta SET pruned_through=MAX(pruned_through, ?) WHERE id=1",
                (removed,),
            )
            self.db.execute("DELETE FROM feed_events WHERE expires <= ? OR seq <= ?", args)
        self.db.execute("DELETE FROM feed_metrics WHERE at < ?", (now - METRICS_RETENTION,))

    def _forget(self, watch: str):
        self.db.execute("DELETE FROM feed_watch WHERE watch=?", (watch,))
        self.db.execute("DELETE FROM feed_metrics WHERE watch=?", (watch,))

    def forget(self, watch: str):
        with self.lock, self.db:
            self._forget(watch)

    def publish(self, plain: bytes, watches: Iterable[str] | None) -> tuple[int, bool]:
        body = json.loads(plain)
        if not isinstance(body, dict) or not isinstance(body.get("msg"), str):
            raise TypeError("notification requires a message id")
        message_id = body["msg"]
        # Retain only the bounded-lifetime board nudge. Actual approval
        # details live on the board and may expire, be answered or change.
        if body.get("kind") == "chamber":
            body = {"msg": message_id, "kind": "chamber", "cleared": True, "exp": body.get("exp")}
            plain = json.dumps(body, separators=(",", ":")).encode()
        now = self.clock()
        expiry = body.get("exp")
        expires = min(expiry, now + RETENTION) if type(expiry) is int else now + RETENTION
        with self.lock, self.db:
            sequence = self._meta()["sequence"]
            if watches is not None:
                # Only those already paired when these words are published
                # may replay them, even if their first poll is after a reboot.
                audience = set(watches)
                for watch in audience:
                    self._enroll(watch, sequence)
                for row in self.db.execute("SELECT watch FROM feed_watch").fetchall():
                    if row["watch"] not in audience:
                        self._forget(row["watch"])
            self._prune()
            if (
                expires > now
                and self.db.execute(
                    "SELECT 1 FROM feed_events WHERE msg=?",
                    (message_id,),
                ).fetchone()
                is None
            ):
                sequence += 1
                self.db.execute("UPDATE feed_meta SET sequence=? WHERE id=1", (sequence,))
                self.db.execute(
                    "INSERT INTO feed_events(seq,msg,expires,body) VALUES(?,?,?,?)",
                    (sequence, message_id, expires, plain),
                )
                self._prune()
            # Acceptance means queued for a watch that has opted into polling,
            # not that a device has actually received/shown the notification.
            queued = (
                self.db.execute(
                    "SELECT 1 FROM feed_watch WHERE last_poll IS NOT NULL LIMIT 1"
                ).fetchone()
                is not None
            )
            return sequence, queued

    def _watch(self, watch: str):
        return self.db.execute("SELECT * FROM feed_watch WHERE watch=?", (watch,)).fetchone()

    def _ack(self, watch: str, last: int | None) -> tuple[int, bool]:
        meta = self._meta()
        self._enroll(watch, meta["sequence"])
        found = self._watch(watch)
        # Only a cursor actually issued to this watch counts as receipt.
        # Missing, stale, other-epoch or ahead cursors never skip queued data.
        valid = last is not None and found["ack"] <= last <= found["issued"]
        if valid:
            self.db.execute("UPDATE feed_watch SET ack=? WHERE watch=?", (last, watch))
            acknowledged = last
        else:
            acknowledged = found["ack"]
        return acknowledged, not valid or acknowledged < meta["pruned_through"]

    def _issued(self, watch: str, value: int):
        self.db.execute("UPDATE feed_watch SET issued=MAX(issued, ?) WHERE watch=?", (value, watch))

    def _record(self, watch: str, metrics: Mapping[str, int | None] | None):
        now = self.clock()
        self.db.execute("UPDATE feed_watch SET last_poll=? WHERE watch=?", (now, watch))
        if not metrics or not any(value is not None for value in metrics.values()):
            return
        values = tuple(metrics.get(name) for name in METRIC_LIMITS)
        previous = self.db.execute(
            "SELECT MAX(at) FROM feed_metrics WHERE watch=?", (watch,)
        ).fetchone()[0]
        self.db.execute(
            "UPDATE feed_watch SET metrics_at=?, battery_pct=?, charging=?, poll_ok=?, poll_fail=?, "
            "last_latency_ms=? WHERE watch=?",
            (now, *values, watch),
        )
        # At most one sample every five minutes even if somebody polls too
        # frequently. Counters and latest sample above still reflect each poll.
        if previous is None or now - previous >= METRICS_INTERVAL:
            self.db.execute(
                "INSERT INTO feed_metrics(watch,at,battery_pct,charging,poll_ok,poll_fail,last_latency_ms) "
                "VALUES(?,?,?,?,?,?,?)",
                (watch, now, *values),
            )
            self.db.execute(
                "DELETE FROM feed_metrics WHERE watch=? AND at IN "
                "(SELECT at FROM feed_metrics WHERE watch=? ORDER BY at DESC LIMIT -1 OFFSET ?)",
                (watch, watch, METRICS_CAP),
            )

    def _events(self, after: int, limit: int = BATCH) -> list[tuple[int, bytes]]:
        return [
            (row["seq"], row["body"])
            for row in self.db.execute(
                "SELECT seq,body FROM feed_events WHERE seq > ? ORDER BY seq LIMIT ?",
                (after, limit),
            )
        ]

    def _last_for(self, events: list[tuple[int, bytes]]) -> int:
        # If a batch is full there may be more; never acknowledge past data
        # which the watch's 128-item parser has not yet received.
        return events[-1][0] if len(events) == BATCH else self._meta()["sequence"]

    def poll(
        self, watch: str, last: int | None, metrics: Mapping[str, int | None] | None
    ) -> tuple[int, bool, list[dict]]:
        with self.lock, self.db:
            self._prune()
            after, sync = self._ack(watch, last)
            self._record(watch, metrics)
            rows = self._events(after)
            cursor = self._last_for(rows)
            self._issued(watch, cursor)
            events = []
            for _, plain in rows:
                data = json.loads(plain)
                if data.get("kind") == "chamber":
                    sync = True
                else:
                    events.append(data)
            return cursor, sync, events

    def resume(self, watch: str, last: int | None) -> int:
        with self.lock, self.db:
            self._prune()
            after, _ = self._ack(watch, last)
            return after

    def mark_issued(self, watch: str, cursor: int):
        with self.lock, self.db:
            self._issued(watch, cursor)

    def batch(self, after: int) -> tuple[list[tuple[int, bytes]], int, bool]:
        with self.lock, self.db:
            self._prune()
            rows = self._events(after)
            return rows, self._last_for(rows), after < self._meta()["pruned_through"]

    def diagnostics(self, watches: Iterable[str]) -> dict[str, dict]:
        """Authenticated console only, filtered to currently paired watches."""
        result = {}
        with self.lock, self.db:
            self._prune()
            for watch in watches:
                row = self._watch(watch)
                if row is None or row["last_poll"] is None:
                    continue
                history = self.db.execute(
                    "SELECT at,battery_pct,charging,poll_ok,poll_fail,last_latency_ms "
                    "FROM feed_metrics WHERE watch=? AND at>=? ORDER BY at",
                    (watch, self.clock() - METRICS_WINDOW),
                )
                pending = self.db.execute(
                    "SELECT COUNT(*) FROM feed_events WHERE seq > ?",
                    (row["ack"],),
                ).fetchone()[0]
                result[watch] = {
                    "last_poll": row["last_poll"],
                    "metrics_at": row["metrics_at"],
                    "acknowledged": row["ack"],
                    "pending": pending,
                    **{key: row[key] for key in METRIC_LIMITS},
                    "history": [dict(item) for item in history],
                }
        return result


class LiveFeed:
    def __init__(
        self,
        replay: int = 1024,
        heartbeat: float = 50.0,
        poll_seconds: int = 120,
        poll_seconds_file: Path | None = None,
        state_path: Path | None = None,
        clock: Callable[[], float] = time.time,
    ):
        self.store = NotificationStore(state_path, replay, clock)
        self.epoch = self.store.epoch
        self.sequence = self.store.sequence()
        self.changed = asyncio.Condition()
        self.connections: dict[str, int] = {}
        self.heartbeat = heartbeat
        self.poll_seconds = min(3600, max(60, poll_seconds))
        self.poll_seconds_file = poll_seconds_file

    @property
    def connected(self) -> int:
        return sum(self.connections.values())

    def cursor(self, value: int) -> str:
        return f"{self.epoch}:{value}"

    def _parse(self, last_id: str | None) -> int | None:
        if last_id and last_id.startswith(self.epoch + ":"):
            value = last_id.split(":", 1)[1]
            if re.fullmatch(r"[0-9]{1,18}", value):
                return int(value)
        return None

    async def publish(self, plain: bytes, watches: Iterable[str] | None = None) -> bool:
        async with self.changed:
            self.sequence, queued = await asyncio.to_thread(self.store.publish, plain, watches)
            self.changed.notify_all()
            return self.connected > 0 or queued

    def interval_seconds(self) -> int:
        """Server operator may update a private interval file without restart."""
        if self.poll_seconds_file is not None:
            try:
                return min(3600, max(60, int(self.poll_seconds_file.read_text().strip())))
            except (OSError, ValueError):
                pass
        return self.poll_seconds

    def poll(
        self, watch: str, last_id: str | None, metrics: Mapping[str, int | None] | None = None
    ) -> dict:
        cursor, sync, events = self.store.poll(watch, self._parse(last_id), metrics)
        return {
            "cursor": self.cursor(cursor),
            "sync": sync,
            "events": events,
            "interval_seconds": self.interval_seconds(),
        }

    def forget(self, watch: str) -> None:
        self.store.forget(watch)

    def diagnostics(self, watches: Iterable[str]) -> dict:
        return {
            "interval_seconds": self.interval_seconds(),
            "watches": self.store.diagnostics(watches),
        }

    @asynccontextmanager
    async def attach(self, watch: str):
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

    async def after(self, cursor: int) -> tuple[list[tuple[int, bytes]], int, bool]:
        async with self.changed:
            try:
                await asyncio.wait_for(
                    self.changed.wait_for(lambda: self.sequence > cursor), self.heartbeat
                )
            except TimeoutError:
                return [], cursor, False
            return await asyncio.to_thread(self.store.batch, cursor)

    async def serve(
        self, request: web.Request, watch: str, authorized: Callable[[], bool]
    ) -> web.StreamResponse:
        async with self.attach(watch):
            cursor = await asyncio.to_thread(
                self.store.resume, watch, self._parse(request.headers.get("Last-Event-ID"))
            )
            response = web.StreamResponse(
                headers={
                    "Content-Type": "text/event-stream",
                    "Cache-Control": "no-store",
                    "X-Accel-Buffering": "no",
                }
            )
            await response.prepare(request)
            try:
                # A fresh SSE connection always refreshes the board and never
                # advances past retained messages that haven't been replayed.
                await response.write(
                    f"id: {self.cursor(cursor)}\nevent: sync\ndata: {{}}\n\n".encode()
                )
                while authorized():
                    events, through, lost = await self.after(cursor)
                    if not authorized():
                        break
                    if lost:
                        await response.write(
                            f"id: {self.cursor(cursor)}\nevent: sync\ndata: {{}}\n\n".encode()
                        )
                    for cursor, data in events:
                        if not authorized():
                            return response
                        await asyncio.to_thread(self.store.mark_issued, watch, cursor)
                        if json.loads(data).get("kind") == "chamber":
                            await response.write(
                                f"id: {self.cursor(cursor)}\nevent: sync\ndata: {{}}\n\n".encode()
                            )
                        else:
                            await response.write(
                                f"id: {self.cursor(cursor)}\nevent: push\ndata: ".encode()
                                + data
                                + b"\n\n"
                            )
                    if through > cursor:
                        cursor = through
                        await asyncio.to_thread(self.store.mark_issued, watch, cursor)
                        await response.write(
                            f"id: {self.cursor(cursor)}\nevent: sync\ndata: {{}}\n\n".encode()
                        )
                    elif not events:
                        await response.write(b": heartbeat\n\n")
            except (ConnectionResetError, BrokenPipeError):
                pass
            return response
