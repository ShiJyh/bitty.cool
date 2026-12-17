"""What waits on the user, from every source, numbered in one pool.

Two sources feed it: OpenChamber (chamber.py), read every few seconds, and
the computers' hooks for Claude Code and Codex (agents.py), which post what
they wait for. Each keeps its own items; the board numbers them all from
1 to 99, so the number the user sees and says is unique whichever source an
item is from, lists them for the watch (`/v1/chamber`), takes the answer to
the source that holds the item, and tells the watch of each new item and of
items that went."""

import logging
from collections.abc import Awaitable, Callable
from typing import Protocol

log = logging.getLogger("bitty-server.board")


class Gone(Exception):
    """The item isn't waiting any more (answered elsewhere, or expired)."""


class Refused(Exception):
    """The answer doesn't fit the item."""


class Source(Protocol):
    """What the board needs of a source: its items, keyed by its own keys,
    each with the board's `id` and `ref`, and a way to answer one."""

    items: dict[str, dict]
    board: "Board"

    async def answer(self, http, number: int, ref: str, action: str, values: dict) -> str: ...


class Board:
    """`on_change(item_or_None)` is called with each new item (to tell the
    watch) and with None when items went away (to clear what it shows)."""

    def __init__(self, on_change: Callable[[dict | None], Awaitable[None]] | None = None):
        self.on_change = on_change
        self.sources: list[Source] = []
        self._next = 1

    def join(self, source: Source) -> None:
        """Numbers `source`'s items in this board's pool from now on."""
        if source in self.sources:
            return
        old = getattr(source, "board", None)
        if old is not None and old is not self and source in old.sources:
            old.sources.remove(source)
        source.board = self
        self.sources.append(source)

    def number(self) -> int | None:
        """The next free number, 1-99; None when all are taken."""
        used = {i["id"] for source in self.sources for i in source.items.values()}
        for _ in range(99):
            number = self._next
            self._next = self._next % 99 + 1
            if number not in used:
                return number
        return None

    def listed(self) -> list[dict]:
        return sorted(
            (public(i) for source in self.sources for i in source.items.values()),
            key=lambda i: i["id"],
        )

    async def answer(
        self, http, number: int, ref: str, action: str, values: dict | None = None
    ) -> str:
        """The user's answer to item `number`, taken to the source holding it."""
        for source in self.sources:
            if any(i["id"] == number for i in source.items.values()):
                return await source.answer(http, number, ref, action, values or {})
        raise Gone("that isn't waiting any more")

    async def tell(self, item: dict | None) -> None:
        if self.on_change is None:
            return
        try:
            await self.on_change(None if item is None else public(item))
        except Exception as e:  # noqa: BLE001 (the watch not hearing of it is all that failed)
            log.warning("couldn't tell the watch what waits: %s", e)


def public(item: dict) -> dict:
    """An item as the watch sees it: without the source's own keys (`_…`)."""
    return {k: v for k, v in item.items() if not k.startswith("_")}
