"""Hermes as the watch's assistant: its API server speaks Bitty's run
contract (assistant.py) already, so the watch's runs are passed through
unchanged, with Hermes's own key, which the watch never sees.

Runs go in sessions named `bitty-watch-…` (assistant.py checks that, and
who owns which run), events stream as they come (no total timeout;
`Last-Event-ID` forwarded). Read Hermes's
`gateway/platforms/api_server*.py` before changing it.
"""

import json
import logging

import aiohttp
from aiohttp import web

log = logging.getLogger("bitty-server.hermes")


class Hermes:
    name = "hermes"

    def __init__(self, url: str | None, key_file):
        self.url = url.rstrip("/") if url else None
        self.key_file = key_file
        self.http: aiohttp.ClientSession | None = None

    @property
    def set_up(self) -> bool:
        return bool(self.url and self.key_file)

    async def start(self) -> None:
        # no total timeout: a run's events stream for as long as it works;
        # Hermes sends a keepalive every 10 s, so a minute of nothing is a dead line
        self.http = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=None, connect=5, sock_read=60),
            auto_decompress=False,
        )

    async def stop(self) -> None:
        if self.http is not None:
            await self.http.close()

    def _headers(self) -> dict:
        if not self.set_up:
            raise web.HTTPServiceUnavailable(text="Hermes isn't connected to this Bitty")
        return {"Authorization": f"Bearer {self.key_file.read_text().strip()}"}

    async def run(self, session: str, body: bytes) -> tuple[str, web.Response]:
        headers = self._headers() | {
            "X-Hermes-Session-Key": session,
            "Content-Type": "application/json",
        }
        answer = await self._pass("POST", "/v1/runs", headers, body)
        try:
            run = str(json.loads(answer.body)["run_id"])
        except (ValueError, KeyError, TypeError):
            raise web.HTTPBadGateway(text="Hermes didn't say which run it started") from None
        return run, answer

    async def status(self, run: str) -> web.Response:
        return await self._pass("GET", f"/v1/runs/{run}", self._headers(), None)

    async def approval(self, run: str, body: dict) -> web.Response:
        headers = self._headers() | {"Content-Type": "application/json"}
        return await self._pass("POST", f"/v1/runs/{run}/approval", headers, body)

    async def events(self, request: web.Request, run: str) -> web.StreamResponse:
        headers = self._headers() | {"Accept": "text/event-stream"}
        if last := request.headers.get("Last-Event-ID"):
            headers["Last-Event-ID"] = last[:200]
        try:
            upstream = await self.http.get(self.url + f"/v1/runs/{run}/events", headers=headers)
        except (aiohttp.ClientError, TimeoutError) as e:
            log.warning("Hermes can't be reached: %s", type(e).__name__)
            raise web.HTTPServiceUnavailable(text="Hermes doesn't answer") from None
        async with upstream:
            if upstream.status >= 400:
                raise _refusal(upstream.status, (await upstream.text())[:300])
            response = web.StreamResponse(
                headers={
                    "Content-Type": upstream.headers.get("Content-Type", "text/event-stream"),
                    "Cache-Control": "no-cache",
                    # nginx and other proxies: don't hold it back
                    "X-Accel-Buffering": "no",
                }
            )
            await response.prepare(request)
            try:
                async for chunk in upstream.content.iter_any():
                    await response.write(chunk)
            except (aiohttp.ClientError, TimeoutError, ConnectionResetError) as e:
                # Hermes's line dropped, or the watch's (writing to it resets):
                # the watch reconnects with Last-Event-ID
                log.info("a run's events stopped: %s", type(e).__name__)
            return response

    async def _pass(self, method: str, path: str, headers: dict, body) -> web.Response:
        kwargs = {"json": body} if isinstance(body, dict) else {"data": body}
        try:
            async with self.http.request(
                method,
                self.url + path,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=30),
                **kwargs,
            ) as answer:
                text = await answer.read()
                if answer.status >= 400:
                    raise _refusal(answer.status, text[:300].decode(errors="replace"))
                return web.Response(
                    body=text, status=answer.status, content_type=answer.content_type
                )
        except (aiohttp.ClientError, TimeoutError) as e:
            log.warning("Hermes can't be reached: %s", type(e).__name__)
            raise web.HTTPServiceUnavailable(text="Hermes doesn't answer") from None


# Hermes's answers the watch should see as they are: its own request's mistakes
PASSED = {
    400: web.HTTPBadRequest,
    404: web.HTTPNotFound,
    409: web.HTTPConflict,
    410: web.HTTPGone,
    422: web.HTTPUnprocessableEntity,
    429: web.HTTPTooManyRequests,
}


def _refusal(status: int, text: str) -> web.HTTPException:
    """Hermes's refusal as the watch should see it: its own mistakes as they
    are; anything else is between this server and Hermes."""
    if status in PASSED:
        return PASSED[status](text=text)
    log.warning("Hermes answered %d", status)
    if status in (401, 403):
        return web.HTTPBadGateway(text="Hermes refused this server's key")
    return web.HTTPBadGateway(text=f"Hermes answered {status}")
