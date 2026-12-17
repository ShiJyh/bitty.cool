"""The watch's conversations with the assistant, Hermes or OpenClaw, through
this server: the watch's key here, the assistant's own credential on from
here, which the watch never sees, and nothing of the assistant reachable but
these routes.

- `POST /v1/runs`: a run, in a session whose key starts `bitty-watch-` (the
  watch's conversations, never another channel's).
- `GET /v1/runs/{id}`: how it stands, and its output once done.
- `GET /v1/runs/{id}/events`: its events (server-sent), with
  `Last-Event-ID` so a dropped stream picks up where it was.
- `POST /v1/runs/{id}/approval`: the watch's answer to an approval; never
  `always`, which only the user at the assistant's own side may give.

What the watch reads of them is Bitty's run contract (the server's README):
Hermes's own API speaks it, so `hermes.py` passes it through; `openclaw.py`
makes it from OpenClaw's gateway.

A run is the watch's that started it: to any other, it isn't there, whatever
run id it knows. Which watch started which run is kept in memory (the latest
MAX_RUNS); after a restart, a run from before is no one's.
"""

import re
from collections import OrderedDict
from typing import Protocol

from aiohttp import web

RUN_ID = re.compile(r"[A-Za-z0-9_.:-]{1,100}")
SESSION_KEY = re.compile(r"bitty-watch-[A-Za-z0-9_.:-]{1,100}")
# the watch's answers to an approval: never "always"
CHOICES = {"once", "session", "deny"}
MAX_RUN_BYTES = 64 * 1024
MAX_RUNS = 1000


class Assistant(Protocol):
    """What the routes need of an assistant."""

    # "hermes" or "openclaw", as /v1/hello names it
    name: str | None

    @property
    def set_up(self) -> bool: ...

    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    async def run(self, session: str, body: bytes) -> tuple[str, web.Response]:
        """Starts a run in the watch's `session`: its id, and the answer to
        give the watch."""

    async def status(self, run: str) -> web.Response: ...

    async def events(self, request: web.Request, run: str) -> web.StreamResponse: ...

    async def approval(self, run: str, body: dict) -> web.Response: ...


class Runs:
    """The watch's routes to the assistant, and which watch owns which run."""

    def __init__(self, assistant: Assistant):
        self.assistant = assistant
        # run id -> the watch that started it
        self.owners: OrderedDict[str, str] = OrderedDict()

    def _own(self, request: web.Request, watch: str) -> str:
        run = request.match_info["run"]
        if not RUN_ID.fullmatch(run) or self.owners.get(run) != watch:
            raise web.HTTPNotFound(text="no such run")
        return run

    def _ready(self) -> Assistant:
        if not self.assistant.set_up:
            raise web.HTTPServiceUnavailable(text="no assistant is connected to this Bitty")
        return self.assistant

    async def run(self, request: web.Request, watch: str) -> web.Response:
        session = request.headers.get("X-Hermes-Session-Key", "")
        if not SESSION_KEY.fullmatch(session):
            raise web.HTTPBadRequest(text="expected X-Hermes-Session-Key: bitty-watch-…")
        body = await request.read()
        if len(body) > MAX_RUN_BYTES:
            raise web.HTTPRequestEntityTooLarge(max_size=MAX_RUN_BYTES, actual_size=len(body))
        run, answer = await self._ready().run(session, body)
        self.owners[run] = watch
        while len(self.owners) > MAX_RUNS:
            self.owners.popitem(last=False)
        return answer

    async def status(self, request: web.Request, watch: str) -> web.Response:
        run = self._own(request, watch)
        return await self._ready().status(run)

    async def events(self, request: web.Request, watch: str) -> web.StreamResponse:
        run = self._own(request, watch)
        return await self._ready().events(request, run)

    async def approval(self, request: web.Request, watch: str) -> web.Response:
        run = self._own(request, watch)
        try:
            body = await request.json()
        except ValueError:
            raise web.HTTPBadRequest(text="expected JSON") from None
        if not isinstance(body, dict) or body.get("choice") not in CHOICES:
            raise web.HTTPBadRequest(text=f"choice is one of {', '.join(sorted(CHOICES))}")
        return await self._ready().approval(run, body)


class Nobody:
    """No assistant set up: the watch's runs are refused with 503."""

    name = None
    set_up = False

    async def start(self) -> None:
        pass

    async def stop(self) -> None:
        pass
