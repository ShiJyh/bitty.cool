"""Bitty's worker (apps/worker), a GPU host: the watch's ears and voice through
this server (the watch's routes, with the watch's key, passed on with the
worker's own token). When it isn't set up or doesn't answer, they say 503, and
the watch hears and speaks on its own for that exchange."""

import contextlib
import json
import logging
from pathlib import Path
from urllib.parse import urlencode

import aiohttp
from aiohttp import web

log = logging.getLogger("bitty-server.worker")

MAX_HEAR_BYTES = 16_000 * 2 * 35  # 35 s of 16 kHz 16-bit PCM, as the worker takes


class Worker:
    def __init__(self, url: str | None, token_file: Path | None):
        self.url = url.rstrip("/") if url else None
        self.token_file = token_file
        # one for the server's life (start/stop), so each word heard or said
        # reuses a connection rather than making one first
        self.http: aiohttp.ClientSession | None = None

    @property
    def set_up(self) -> bool:
        return bool(self.url and self.token_file)

    async def start(self) -> None:
        self.http = aiohttp.ClientSession()

    async def stop(self) -> None:
        if self.http is not None:
            await self.http.close()
            self.http = None

    def _client(self):
        """The server's session; a session of its own when not started (a
        night run from a test or a command)."""
        return contextlib.nullcontext(self.http) if self.http else aiohttp.ClientSession()

    def _headers(self) -> dict:
        if not self.url or self.token_file is None:
            raise web.HTTPServiceUnavailable(text="the worker isn't set up")
        return {"Authorization": f"Bearer {self.token_file.read_text().strip()}"}

    async def hear(
        self, request: web.Request, languages: list[str] = ("en",), names: list[str] = ()
    ) -> web.Response:
        """The watch's PCM, passed on as it streams in, to be heard in
        `languages` with her `names` spelled right; the worker's text back."""
        headers = self._headers() | {"Content-Type": "audio/L16; rate=16000"}

        async def body():
            sent = 0
            async for chunk in request.content.iter_chunked(64 * 1024):
                sent += len(chunk)
                if sent > MAX_HEAR_BYTES:
                    raise web.HTTPRequestEntityTooLarge(max_size=MAX_HEAR_BYTES, actual_size=sent)
                yield chunk

        asked = urlencode({"languages": ",".join(languages), "names": ",".join(names)})
        return await self._pass(
            "POST", f"/v1/hear?{asked}", headers, body(), timeout=60, json_back=True
        )

    async def say(self, request: web.Request) -> web.StreamResponse:
        try:
            given = await request.json()
        except ValueError:
            raise web.HTTPBadRequest(text="expected {text, voice}") from None
        if not isinstance(given, dict):
            raise web.HTTPBadRequest(text="expected {text, voice}")
        return await self._pass("POST", "/v1/say", self._headers(), given, timeout=60)

    async def voices(self, request: web.Request) -> web.Response:
        return await self._pass(
            "GET", "/v1/voices", self._headers(), None, timeout=10, json_back=True
        )

    async def status(self) -> dict:
        """For the console: whether the worker is set up and answers,
        and its voices; never raises."""
        if not self.url or self.token_file is None:
            return {"set_up": False, "reachable": False, "voices": []}
        try:
            answer = await self._pass(
                "GET", "/v1/voices", self._headers(), None, timeout=5, json_back=True
            )
        except web.HTTPException:
            return {"set_up": True, "reachable": False, "voices": []}
        return {"set_up": True, "reachable": True, "voices": json.loads(answer.body)}

    async def _pass(self, method, path, headers, body, timeout, json_back=False):
        kwargs = {"json": body} if isinstance(body, dict) else {"data": body}
        limits = aiohttp.ClientTimeout(total=timeout, connect=3)
        try:
            async with (
                self._client() as http,
                http.request(
                    method, self.url + path, headers=headers, timeout=limits, **kwargs
                ) as answer,
            ):
                if answer.status >= 400:
                    text = (await answer.text())[:200]
                    log.warning("the worker answered %d: %s", answer.status, text)
                    raise _refusal(answer.status, text)
                if json_back:
                    return web.json_response(await answer.json())
                return web.Response(
                    body=await answer.read(),
                    content_type=answer.content_type,
                    headers={"X-Sample-Rate": answer.headers.get("X-Sample-Rate", "")},
                )
        except (aiohttp.ClientError, TimeoutError) as e:
            log.warning("the worker can't be reached: %s", type(e).__name__)
            raise web.HTTPServiceUnavailable(text="the worker doesn't answer") from None

    # -- the night ------------------------------------------------------------------

    async def night_state(self) -> dict:
        """Whether the worker's night models are loaded: `{"state", "error"}`."""
        return await self._json("GET", "/v1/night", timeout=10)

    async def prepare(self) -> dict:
        """Has the worker load its night models (downloading them the first time)."""
        return await self._json("POST", "/v1/night/prepare", timeout=10)

    async def piece(
        self, audio: bytes, voices: dict, languages: list[str], judges: list[dict]
    ) -> dict:
        """One piece of the night: its lines and what it changed of the voices
        (apps/worker night.answer), with the judges to ask (judges.py), keys
        included. Unreadable for audio the worker can't read."""
        form = aiohttp.FormData()
        form.add_field(
            "meta",
            json.dumps({"languages": languages, "voices": voices, "judges": judges}),
            content_type="application/json",
        )
        form.add_field("audio", audio, content_type="audio/ogg", filename="piece.ogg")
        # a ten-minute piece takes seconds on a GPU; the first loads the models
        return await self._json("POST", "/v1/night/piece", data=form, timeout=900)

    async def check_judges(self, judges: list[dict]) -> list[dict]:
        """Whether each judge answers the worker, which is what asks them:
        `[{"answers", "model", "error"?}]`."""
        answer = await self._json("POST", "/v1/judges/check", json={"judges": judges}, timeout=30)
        return answer["judges"]

    async def hear_ogg(self, audio: bytes) -> str:
        """The words in a short Ogg (a voice's sample)."""
        answer = await self._json(
            "POST", "/v1/hear", data=audio, headers={"Content-Type": "audio/ogg"}, timeout=120
        )
        return str(answer.get("text", ""))

    async def _json(
        self, method: str, path: str, *, timeout: float, headers=None, **kwargs
    ) -> dict:
        if not self.url or self.token_file is None:
            raise NotSetUp("the worker isn't set up")
        limits = aiohttp.ClientTimeout(total=timeout, connect=5)
        try:
            async with (
                self._client() as http,
                http.request(
                    method,
                    self.url + path,
                    headers=self._headers() | (headers or {}),
                    timeout=limits,
                    **kwargs,
                ) as answer,
            ):
                if answer.status == 422:
                    raise Unreadable((await answer.text())[:200])
                if answer.status >= 400:
                    raise Failed(
                        f"the worker answered {answer.status}: {(await answer.text())[:200]}"
                    )
                return await answer.json()
        except (aiohttp.ClientError, TimeoutError) as e:
            raise Failed(f"the worker can't be reached: {type(e).__name__}") from None


def _refusal(status: int, text: str) -> web.HTTPException:
    """The worker's refusal as the watch should see it: its own mistakes as they
    are, anything else as 503, so the watch hears or speaks on its own."""
    if status == 400:
        return web.HTTPBadRequest(text=text)
    if status == 413:
        return web.HTTPRequestEntityTooLarge(
            max_size=MAX_HEAR_BYTES, actual_size=MAX_HEAR_BYTES + 1
        )
    return web.HTTPServiceUnavailable(text=text)


class NotSetUp(Exception):
    """No worker is set up."""


class Failed(Exception):
    """The worker failed or couldn't be reached; the message says which."""


class Unreadable(Exception):
    """Audio the worker can't read: the recording's fault, not the worker's."""
