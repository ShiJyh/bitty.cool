"""Bitty's worker: her ears, her voice and the night's transcription, as a
small HTTP service on a GPU.

Only Bitty's server talks to it (a token of their own); the watch reaches it
through that server, never directly.

- `POST /v1/hear`: 16 kHz mono signed 16-bit PCM (it may stream in as the
  user speaks), up to MAX_HEAR_BYTES, or a short Ogg (`Content-Type:
  audio/ogg`, a voice's sample); answers `{"text", "language", "seconds",
  "took"}`.
- `POST /v1/say` with `{"text", "voice"}`: the speech as 24 kHz mono signed
  16-bit PCM (`audio/L16; rate=24000`).
- `GET /v1/voices`: `[{"id", "name", "about", "language"}]`, the first being
  the default.
- `GET /v1/night`: whether the night's models are loaded (`{"state",
  "error"}`); `POST /v1/night/prepare` loads them (downloading them the first
  time) without waiting.
- `POST /v1/night/piece`: multipart, `meta` (JSON: `{"languages": [...],
  "voices": {"voices": [...], "next": n}, "judges": [{"url", "model",
  "key"}]}`, the judges in the order to try them, judge.py) and `audio` (the
  piece's Ogg); answers night.answer's JSON, each sample's Ogg in base64. 422
  for audio that can't be read.
- `POST /v1/judges/check` with `{"judges": [...]}`: whether each answers
  (`{"judges": [{"answers", "model", "error"?}]}`, judge.check).
- `GET /health`: no token.

The GPU does one thing at a time (a single thread), and only GPU work goes
on it: the night's models load on a thread of their own, and the judges and
a transcription server are waited on off it. While it works on a piece of
the night, hearing (with Whisper here) and speaking answer 503 at once, and
the watch does them itself, rather than wait up to a minute.
"""

import argparse
import asyncio
import base64
import hmac
import logging
import os
import re
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from aiohttp import web

from bitty_worker import hear, night, speak
from bitty_worker.judge import Endpoint, Judge, check

log = logging.getLogger("bitty-worker")

MAX_HEAR_BYTES = hear.RATE * 2 * hear.MAX_SECONDS
MAX_SAMPLE_BYTES = 1024 * 1024
MAX_PIECE_BYTES = 20 * 1024 * 1024
MAX_SAY_CHARS = 600
EARS = web.AppKey("ears", object)
MOUTH = web.AppKey("mouth", object)
NIGHT = web.AppKey("night", night.Night)
# when each judge may be asked again, from piece to piece
RESTING = web.AppKey("resting", dict)
GPU = web.AppKey("gpu", ThreadPoolExecutor)
TOKEN_FILE = web.AppKey("token_file", Path)
STATE = web.AppKey("state", dict)


@web.middleware
async def guard(request: web.Request, handler):
    if request.path == "/health":
        return await handler(request)
    token = request.app[TOKEN_FILE].read_text().strip()
    given = request.headers.get("Authorization", "").encode()
    if len(token) < 16 or not hmac.compare_digest(given, f"Bearer {token}".encode()):
        raise web.HTTPUnauthorized()
    return await handler(request)


async def run_on_gpu(request: web.Request, fn, *args):
    return await asyncio.get_running_loop().run_in_executor(request.app[GPU], fn, *args)


def _live(request: web.Request) -> None:
    """Hearing and speaking don't queue behind the night."""
    if request.app[STATE]["pieces"]:
        raise web.HTTPServiceUnavailable(text="busy with the night; the watch does it meanwhile")


# what the server may ask for: Whisper's codes, up to five, and her names as
# the user typed them, in any alphabet
LANGUAGE = re.compile(r"[a-z]{2,3}")
MAX_LANGUAGES = 5


def _name(given: str) -> bool:
    # letters and the marks some alphabets write vowels with (Devanagari's)
    return (
        2 <= len(given) <= 30
        and given[0].isalpha()
        and all(unicodedata.category(c)[0] in "LM" or c in "' " for c in given)
    )


def _languages(given: object) -> tuple[str, ...]:
    """`given` as languages to hear in; ValueError if they aren't."""
    if (
        not isinstance(given, (list, tuple))
        or not 0 < len(given) <= MAX_LANGUAGES
        or not all(isinstance(c, str) and LANGUAGE.fullmatch(c) for c in given)
    ):
        raise ValueError("languages are Whisper's codes, like en,hi")
    return tuple(given)


def _asked(request: web.Request) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The languages to hear in (`?languages=en,hi`, English when none) and her
    names to spell right (`?names=Bitty,Nova`). Any of Whisper's codes, up to
    five as the night takes them: which the watch may ask for is the server's
    to say (settings.py), not the worker's."""
    try:
        languages = _languages([c for c in request.query.get("languages", "en").split(",") if c])
    except ValueError as e:
        raise web.HTTPBadRequest(text=str(e)) from None
    names = tuple(n.strip() for n in request.query.get("names", "").split(",") if n.strip())
    if len(names) > 5 or not all(_name(n) for n in names):
        raise web.HTTPBadRequest(text="names are up to five, letters, spaces and apostrophes")
    return languages, names


async def hear_route(request: web.Request) -> web.Response:
    ears = request.app[EARS]
    # a transcription server's ears don't wait on this GPU
    on_gpu = getattr(ears, "on_gpu", True)
    if on_gpu:
        _live(request)
    languages, names = _asked(request)
    ogg = request.content_type == "audio/ogg"
    limit = MAX_SAMPLE_BYTES if ogg else MAX_HEAR_BYTES
    data = bytearray()
    async for chunk in request.content.iter_chunked(64 * 1024):
        data += chunk
        if len(data) > limit:
            raise web.HTTPRequestEntityTooLarge(max_size=limit, actual_size=len(data))
    started = time.monotonic()
    if ogg:
        try:
            samples = await asyncio.to_thread(night.decode, bytes(data))
        except night.Unreadable:
            raise web.HTTPUnprocessableEntity(text="not audio that can be read") from None
        seconds = len(samples) / hear.RATE
        fn, given = ears.hear_samples, samples
    else:
        seconds = len(data) / 2 / hear.RATE
        fn, given = ears.hear, bytes(data)
    if on_gpu:
        # a piece may have come while the speech streamed in: it'd go first
        _live(request)
        heard = run_on_gpu(request, fn, given, languages, names)
    else:
        heard = asyncio.to_thread(fn, given, languages, names)
    try:
        text, language = await heard
    except hear.Unavailable as e:
        # the watch hears on its own meanwhile
        raise web.HTTPServiceUnavailable(text=str(e)) from None
    took = time.monotonic() - started
    log.info("heard %.1f s in %.2f s", seconds, took)
    return web.json_response(
        {"text": text, "language": language, "seconds": round(seconds, 2), "took": round(took, 2)}
    )


async def say_route(request: web.Request) -> web.Response:
    _live(request)
    try:
        body = await request.json()
        text, voice = str(body["text"]).strip(), body.get("voice")
    except (ValueError, KeyError, TypeError):
        raise web.HTTPBadRequest(text='expected {"text", "voice"}') from None
    if not text or len(text) > MAX_SAY_CHARS:
        raise web.HTTPBadRequest(text=f"text must be 1-{MAX_SAY_CHARS} characters")
    mouth = request.app[MOUTH]
    if voice is not None and voice not in mouth.voice_ids():
        raise web.HTTPBadRequest(text=f"no voice {voice!r}")
    started = time.monotonic()
    pcm = await run_on_gpu(request, mouth.say, text, voice)
    log.info("said %d characters in %.2f s", len(text), time.monotonic() - started)
    return web.Response(body=pcm, content_type="audio/L16", headers={"X-Sample-Rate": str(speak.RATE)})


async def voices_route(request: web.Request) -> web.Response:
    return web.json_response(request.app[MOUTH].voices())


def _night_state(app: web.Application) -> dict:
    return {
        "state": app[NIGHT].state,
        "error": app[NIGHT].error,
    }


async def night_route(request: web.Request) -> web.Response:
    return web.json_response(_night_state(request.app))


async def prepare_route(request: web.Request) -> web.Response:
    app = request.app
    if app[NIGHT].state in ("unloaded", "failed"):

        async def load():
            try:
                # minutes the first time (downloading): not on the GPU's
                # thread, or every question would wait behind it
                await asyncio.to_thread(app[NIGHT].ready)
            except Exception:  # noqa: BLE001 (the state says it failed, and why)
                return
            _rest_later(app)

        app[STATE]["tasks"].add(task := asyncio.create_task(load()))
        task.add_done_callback(app[STATE]["tasks"].discard)
        app[NIGHT].state = "loading"
    return web.json_response(_night_state(app), status=202)


async def piece_route(request: web.Request) -> web.Response:
    meta, audio = None, None
    reader = await request.multipart()
    async for part in reader:
        if part.name == "meta":
            meta = await part.json()
        elif part.name == "audio":
            audio = bytearray()
            while chunk := await part.read_chunk(64 * 1024):
                audio += chunk
                if len(audio) > MAX_PIECE_BYTES:
                    raise web.HTTPRequestEntityTooLarge(max_size=MAX_PIECE_BYTES, actual_size=len(audio))
    try:
        languages = _languages(meta["languages"] or ["en"])
        known = meta["voices"]
        if not isinstance(known, dict) or not isinstance(known.get("voices", []), list):
            raise TypeError
        endpoints = _endpoints(meta.get("judges", []))
    except (TypeError, KeyError, ValueError):
        raise web.HTTPBadRequest(text='expected meta {"languages", "voices", "judges"} and audio') from None
    if audio is None:
        raise web.HTTPBadRequest(text="expected audio")
    app = request.app
    try:
        # seconds of the CPU for a long piece: off the loop, which hears meanwhile
        samples = await asyncio.to_thread(night.decode, bytes(audio))
    except night.Unreadable:
        raise web.HTTPUnprocessableEntity(text="not audio that can be read") from None

    judge = Judge(endpoints, app[RESTING]) if endpoints else None
    ears = app[EARS]
    started = time.monotonic()
    try:
        # what doesn't need the GPU's thread is done before taking it: the
        # models loading (the first piece of a night) and a transcription
        # server's words, at once
        loading = asyncio.to_thread(app[NIGHT].ready)
        if getattr(ears, "on_gpu", True):
            await loading
            words = None
        else:
            _, words = await asyncio.gather(loading, asyncio.to_thread(ears.words, samples, languages))

        def work():
            # ready() again: freed while the words were awaited, they load here
            return night.listen(app[NIGHT].ready(), known, samples, languages, words)

        # from when it's queued: what's heard meanwhile would wait behind it
        app[STATE]["pieces"] += 1
        try:
            listened = await run_on_gpu(request, work)
        finally:
            app[STATE]["pieces"] -= 1
        # the judges answer in seconds or minutes, never on the GPU's thread
        answer = await asyncio.to_thread(night.judged, listened, judge)
    except Exception as e:
        log.exception("a piece failed")
        raise web.HTTPInternalServerError(text=f"the piece failed: {type(e).__name__}") from None
    finally:
        # a failed piece too: the models it loaded are freed once idle
        _rest_later(app)
    log.info(
        "a piece of %.0f s in %.1f s: %d lines",
        len(samples) / night.RATE,
        time.monotonic() - started,
        len(answer["lines"]),
    )
    answer["samples"] = {
        voice: {"audio": base64.b64encode(s["audio"]).decode(), "text": s["text"]}
        for voice, s in answer["samples"].items()
    }
    return web.json_response(answer)


def _rest_later(app: web.Application) -> None:
    """Frees the night's models once no piece has come for night.IDLE_SECONDS."""
    state = app[STATE]
    if state["rest"] is not None:
        state["rest"].cancel()
    loop = asyncio.get_running_loop()
    state["rest"] = loop.call_later(night.IDLE_SECONDS, lambda: loop.run_in_executor(app[GPU], _free, app))


def _free(app: web.Application) -> None:
    """On the GPU's thread: frees the night's models, unless a piece came
    meanwhile (queued behind this, it would load them all again)."""
    if app[STATE]["pieces"]:
        return
    try:
        app[NIGHT].free()
    except Exception:
        log.exception("the night's models weren't freed")


def _endpoints(given: object) -> list[Endpoint]:
    if not isinstance(given, list):
        raise TypeError
    return [Endpoint.read(e) for e in given]


async def check_route(request: web.Request) -> web.Response:
    """Whether each judge answers, asked off the GPU's thread."""
    try:
        endpoints = _endpoints((await request.json())["judges"])
    except (ValueError, KeyError, TypeError):
        raise web.HTTPBadRequest(text='expected {"judges": [{"url", "model", "key"}]}') from None
    found = await asyncio.gather(*(asyncio.to_thread(check, e) for e in endpoints))
    return web.json_response({"judges": found})


async def health(request: web.Request) -> web.Response:
    return web.json_response({"status": "ok"})


def make_app(token_file: Path, ears, mouth, load_night=None) -> web.Application:
    app = web.Application(middlewares=[guard], client_max_size=MAX_PIECE_BYTES + 1024 * 1024)
    app[TOKEN_FILE] = token_file
    app[EARS] = ears
    app[MOUTH] = mouth
    app[NIGHT] = night.Night(load_night or (lambda: night.Models(ears)))
    app[RESTING] = {}
    app[GPU] = ThreadPoolExecutor(max_workers=1, thread_name_prefix="gpu")
    app[STATE] = {"pieces": 0, "rest": None, "tasks": set()}
    app.router.add_post("/v1/hear", hear_route)
    app.router.add_post("/v1/say", say_route)
    app.router.add_get("/v1/voices", voices_route)
    app.router.add_get("/v1/night", night_route)
    app.router.add_post("/v1/night/prepare", prepare_route)
    app.router.add_post("/v1/night/piece", piece_route)
    app.router.add_post("/v1/judges/check", check_route)
    app.router.add_get("/health", health)

    async def stop(app: web.Application):
        yield
        if app[STATE]["rest"] is not None:
            app[STATE]["rest"].cancel()
        app[GPU].shutdown(wait=False, cancel_futures=True)

    app.cleanup_ctx.append(stop)
    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="Bitty's ears, voice and night, on the GPU")
    parser.add_argument("--port", type=int, default=int(os.environ.get("BITTY_WORKER_PORT", "8660")))
    parser.add_argument(
        "--token-file", type=Path, default=Path(os.environ.get("BITTY_WORKER_TOKEN_FILE", "/data/token"))
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    # every request of the models' downloads, otherwise
    for noisy in ("httpx", "httpx2", "huggingface_hub"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    if not args.token_file.exists():
        parser.error(f"no token in {args.token_file}: put the one Bitty's server has for its worker there")
    ears, mouth = hear.ears(), speak.Mouth()
    log.info(
        "ready: hearing with %s, speaking as %s", ears.described, ", ".join(v["id"] for v in mouth.voices())
    )
    web.run_app(make_app(args.token_file, ears, mouth), port=args.port, access_log=None)
