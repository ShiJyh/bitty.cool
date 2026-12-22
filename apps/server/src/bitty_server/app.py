"""Bitty's server: the hub her watches and her console talk to, and through
which they reach what's connected to this Bitty: the assistant (Hermes or
OpenClaw),
OpenChamber (coding agents), Home Assistant, and her worker (a GPU host that
hears, speaks and transcribes the night). Each connection is optional;
`/v1/hello` says which this one has.

Three kinds of caller, told apart by the guard:

- A paired watch, with its own key (watches.py), on the watch's routes. A
  new route is a watch's unless it says otherwise.
- The console (console.py), with a session, under /v1/console/; its pages
  under /console/ are open. Hermes's dashboard, with its own token, is a
  console session: the bitty plugin there proxies the console (built again
  for it, under /hermes/console/) into a tab, behind the dashboard's login.
- The connector, the assistant's plugin (apps/hermes, apps/openclaw), with
  the connector's token, under /v1/connector/. It can do what the assistant
  may do for the user, never
  what only the user may: approve, or run with secrets.
- A computer's hook for Claude Code and Codex (apps/agent-hook), with that
  computer's token (agents.py), under /v1/agent/. It posts what waits on
  the user and waits for their answer; it never answers.

Open: /health, the console's pages and login, and asking to pair (closed
unless the console opened it).
"""

import argparse
import asyncio
import getpass
import hmac
import logging
import os
import re
import secrets
import sys
from datetime import date, datetime
from pathlib import Path

import aiohttp
import psycopg
from aiohttp import web
from psycopg_pool import ConnectionPool

from bitty_server import agents as agents_module
from bitty_server import chamber, commands, console, db, openclaw, recordings
from bitty_server import push as pushing
from bitty_server import watches as watches_module
from bitty_server import worker as working
from bitty_server.agents import Agents, Computers
from bitty_server.assistant import Assistant, Nobody, Runs
from bitty_server.board import Board
from bitty_server.chamber import Chamber
from bitty_server.commands import Commands, Refused, Unreadable
from bitty_server.config import Config
from bitty_server.files import write_private
from bitty_server.hermes import Hermes
from bitty_server.home import NEVER as HOME_NEVER
from bitty_server.home import STARTS as HOME_STARTS
from bitty_server.home import Home
from bitty_server.judges import Judges
from bitty_server.judges import Refused as judges_refused
from bitty_server.live import watch_metrics
from bitty_server.night import Busy as NightBusy
from bitty_server.night import Night
from bitty_server.openclaw import OpenClaw
from bitty_server.push import MAX_TEXT as MAX_MESSAGE
from bitty_server.push import Key, NotSetUp, Push, TooLong
from bitty_server.settings import Refused as settings_refused
from bitty_server.settings import Settings
from bitty_server.voices import Refused as voices_refused
from bitty_server.voices import VoiceStore
from bitty_server.watches import Watches
from bitty_server.worker import Worker

log = logging.getLogger("bitty-server")

VERSION = "1.0.1"
# what the watch and this server say to each other: a watch app speaks one of
# these, or asks its user to update
PROTOCOLS = [1]

WATCHES = web.AppKey("watches", Watches)
PUSH = web.AppKey("push", Push)
SESSION = web.AppKey("session", aiohttp.ClientSession)
CONSOLE_DIR = web.AppKey("console_dir", Path)
HERMES_CONSOLE_DIR = web.AppKey("hermes_console_dir", Path)
DASHBOARD_TOKEN = web.AppKey("dashboard_token", str)
# the address the watch and the user reach this server at (BITTY_PUBLIC_URL)
PUBLIC_URL = web.AppKey("public_url", object)
TELLING = web.AppKey("telling", set)
COMMANDS = web.AppKey("commands", Commands)
HOME = web.AppKey("home", Home)
AMBIENT_DIR = web.AppKey("ambient_dir", Path)
SESSIONS = web.AppKey("sessions", console.Sessions)
SETTINGS = web.AppKey("settings", Settings)
DATABASE = web.AppKey("database", ConnectionPool)
CHAMBER = web.AppKey("chamber", Chamber)
# what waits on the user, from OpenChamber and the computers' hooks, numbered together
BOARD = web.AppKey("board", Board)
AGENTS = web.AppKey("agents", Agents)
WORKER = web.AppKey("worker", Worker)
JUDGES = web.AppKey("judges", Judges)
# the watch's runs, with whichever assistant is set up
RUNS = web.AppKey("runs", Runs)
NIGHT = web.AppKey("night", Night)
CONNECTOR_TOKEN = web.AppKey("connector_token", str)
# the shortest token the guard takes (ours are 43 characters)
MIN_TOKEN = 32
# a piece the watch recorded, named for when it started (epoch ms)
PIECE = re.compile(r"\d{13}\.ogg")
MAX_PIECE = 20 * 1024 * 1024  # ten minutes of Opus is about 2 MB
MAX_BODY = 1024 * 1024
# voices merged in one go from the console: more than a household has
MAX_MERGES = 500
BATTERY = re.compile(r"\d{1,3}( charging)?")
# what listening did on the watch since it last said: counts only, as many
# as a watch newer than this server may send (eleven now)
LISTENING = re.compile(r"[a-z]{1,12}=\d{1,7}( [a-z]{1,12}=\d{1,7}){0,19}")
OPEN = {
    "/health",
    "/",
    "/console",
    "/v1/console/login",
    "/v1/console/session",
    "/v1/pair",
    "/v1/pair/status",
}
# her icons at the host's root, where a browser looks without a link (Safari
# keeps what it finds there): public artwork, from the console's build
ROOT_ICONS = {"/favicon.ico": "image/x-icon", "/apple-touch-icon.png": "image/png"}
OPEN |= set(ROOT_ICONS)
CONNECTOR = "/v1/connector/"
AGENT = "/v1/agent/"
WATCH = web.RequestKey("watch", str)
COMPUTER = web.RequestKey("computer", dict)
# what only the user may answer OpenChamber with: the connector never can
USERS_ALONE = {"once", "always", "approve", "run"}


@web.middleware
async def guard(request: web.Request, handler):
    path = request.path
    if path in OPEN or path.startswith(("/console/", "/hermes/console/")):
        return await handler(request)
    if path.startswith(CONNECTOR):
        given = request.headers.get("Authorization", "").encode()
        if not hmac.compare_digest(given, f"Bearer {request.app[CONNECTOR_TOKEN]}".encode()):
            raise web.HTTPUnauthorized()
        return await handler(request)
    if path.startswith(AGENT):
        token = _bearer(request)
        computers = request.app[AGENTS].computers
        found = computers.find(token) if len(token) >= MIN_TOKEN else None
        if found is None:
            raise web.HTTPUnauthorized()
        request[COMPUTER] = found
        computers.seen(found)
        return await handler(request)
    if path.startswith("/v1/console/"):
        if not console.signed_in(request, request.app[SESSIONS], request.app[DASHBOARD_TOKEN]):
            raise web.HTTPUnauthorized()
        return await handler(request)
    key = _bearer(request)
    watches = request.app[WATCHES]
    found = watches.find(key) if len(key) >= 16 else None
    if found is None:
        raise web.HTTPUnauthorized()
    request[WATCH] = found["id"]
    watches.seen(found, console.address(request, request.app[SESSIONS]))
    return await handler(request)


def _bearer(request: web.Request) -> str:
    return request.headers.get("Authorization", "").removeprefix("Bearer ")


async def health(_: web.Request) -> web.Response:
    return web.json_response({"status": "ok"})


# -- pairing ---------------------------------------------------------------------


async def pair(request: web.Request) -> web.Response:
    """A watch asks to pair: `{"name", "key_sha256"}`, and `adb_pass` when
    the console made it one."""
    body = await _json(request)
    watches = request.app[WATCHES]
    try:
        answer = watches.request(
            body.get("name"),
            body.get("key_sha256"),
            console.address(request, request.app[SESSIONS]),
            body.get("adb_pass"),
        )
    except watches_module.Closed as e:
        raise web.HTTPForbidden(text=str(e)) from None
    except watches_module.Refused as e:
        raise web.HTTPBadRequest(text=str(e)) from None
    log.info("a watch asked to pair%s", " with an adb pass" if answer.get("paired") else "")
    return web.json_response(answer)


async def pair_status(request: web.Request) -> web.Response:
    """A watch that asked to pair, polling with the key it made."""
    key, watches = _bearer(request), request.app[WATCHES]
    if len(key) < 16:
        raise web.HTTPUnauthorized()
    if watches.find(key) is not None:
        return web.json_response({"paired": True})
    if watches.pending(key):
        return web.json_response({"paired": False})
    raise web.HTTPNotFound(text="not waiting to pair: it expired, or pairing was closed")


async def hello(request: web.Request) -> web.Response:
    """What this Bitty is and what's connected to it, for the watch: it
    shows only what's there, and registers for pushes signed with this
    server's key (`push.vapid`)."""
    app = request.app
    return web.json_response(
        {
            "name": "Bitty",
            "version": VERSION,
            "protocols": PROTOCOLS,
            "watch": request[WATCH],
            "connected": _connected(app),
            "push": {"vapid": app[PUSH].key.public} if app[PUSH].set_up else None,
        }
    )


def _connected(app: web.Application) -> dict:
    return {
        # "hermes" says an assistant is connected, whichever: watches made
        # before OpenClaw read only that
        "hermes": app[RUNS].assistant.set_up,
        "assistant": app[RUNS].assistant.name if app[RUNS].assistant.set_up else None,
        "openchamber": CHAMBER in app,
        # anything that may wait on the user on the watch's Agents page
        "agents": CHAMBER in app or app[AGENTS].computers.any(),
        "home_assistant": app[HOME].set_up,
        "worker": app[WORKER].set_up,
        "mandarin": True,
        "live_messages": True,
        "poll_messages": True,
        "listening": DATABASE in app,
        "commands_runner": app[COMMANDS].runner.connected,
    }


# -- the watch -------------------------------------------------------------------


async def watch_notifications(request: web.Request) -> web.Response:
    """Return new notifications and the server-chosen polling interval."""
    result = await asyncio.to_thread(
        request.app[PUSH].live.poll, request[WATCH], request.headers.get("Last-Event-ID"),
        watch_metrics(request.query),
    )
    found = await asyncio.to_thread(request.app[WATCHES].find, _bearer(request))
    if found is None or found["id"] != request[WATCH]:
        # A console revocation raced the already-authorized poll. Do not
        # deliver the response or leave the recreated receipt/metrics row.
        await asyncio.to_thread(request.app[PUSH].live.forget, request[WATCH])
        raise web.HTTPUnauthorized()
    return web.json_response(result, headers={"Cache-Control": "no-store"})


async def watch_events(request: web.Request) -> web.StreamResponse:
    """Same messages as Web Push, over a private bearer-authenticated HTTPS stream."""
    key = _bearer(request)
    watch = request[WATCH]
    watches = request.app[WATCHES]

    def authorized() -> bool:
        found = watches.find(key)
        return found is not None and found["id"] == watch

    return await request.app[PUSH].live.serve(request, watch, authorized)


async def register(request: web.Request) -> web.Response:
    """The watch gives where its push service reaches it and the keys to seal
    for it (`{"endpoint", "keys": {"p256dh", "auth"}}`), or `{"endpoint":
    null}` to drop them."""
    body = await _json(request)
    watches = request.app[WATCHES]
    if "token" in body and "endpoint" not in body:
        # an app older than Web Push, with its Firebase token: never kept
        await asyncio.to_thread(watches.register_push, request[WATCH], watches_module.OUTDATED)
        raise web.HTTPBadRequest(text="this server sends by Web Push: update the watch app")
    if body.get("endpoint") is None:
        await asyncio.to_thread(watches.register_push, request[WATCH], None)
        log.info("a watch dropped its registration for messages")
        return web.json_response({"registered": False})
    try:
        registration = pushing.subscription(body, request.app[PUSH].hosts)
    except pushing.Refused as e:
        raise web.HTTPBadRequest(text=str(e)) from None
    await asyncio.to_thread(watches.register_push, request[WATCH], registration)
    log.info("a watch registered for messages")
    return web.json_response({"registered": True})


async def command_list(request: web.Request) -> web.Response:
    """What the watch can say to run a command, each command's id, what
    Bitty has proposed for the user to approve, and how a home command starts
    (none when Home Assistant isn't connected)."""
    home = request.app[HOME]
    return web.json_response(
        request.app[COMMANDS].listed() | {"home": list(HOME_STARTS) if home.set_up else []}
    )


async def ask_home(request: web.Request) -> web.Response:
    """Hands `{"text": …}` to Home Assistant's assistant: what it did or
    answered, or 404 when it didn't understand (ask Hermes instead)."""
    text = (await _json(request)).get("text")
    if not isinstance(text, str) or not text.strip() or len(text) > 500:
        raise web.HTTPBadRequest(text="expected text")
    phrase = commands.said(text)
    if not phrase.startswith(HOME_STARTS) or any(word in phrase for word in HOME_NEVER):
        raise web.HTTPNotFound(text="not a home command")
    reply = await request.app[HOME].ask(request.app[SESSION], text)
    if reply is None:
        raise web.HTTPNotFound(text="Home Assistant didn't take it")
    log.info("Home Assistant took a command from the watch")
    return web.json_response({"reply": reply})


async def run_command(request: web.Request) -> web.Response:
    """Runs a command by its id: `{"id": "wake desktop"}`; says what came of it."""
    command = await _command_id(request)
    reply = await request.app[COMMANDS].run(command)
    if reply is None:
        raise web.HTTPNotFound(text="no such command")
    log.info("ran a command for the watch: %s", command.partition(" ")[0])
    return web.json_response({"reply": reply})


async def approve_command(request: web.Request) -> web.Response:
    """The user's yes to one of Bitty's proposals: `{"id": …}`."""
    if not _changed(request.app[COMMANDS].approve, await _command_id(request)):
        raise web.HTTPNotFound(text="no such proposal")
    log.info("a command was approved")
    return web.json_response({"approved": True})


async def remove_command(request: web.Request) -> web.Response:
    """The user's no to a proposal, or an approved command dropped: `{"id": …}`."""
    if not _changed(request.app[COMMANDS].remove, await _command_id(request)):
        raise web.HTTPNotFound(text="no such command")
    log.info("a command was removed")
    return web.json_response({"removed": True})


def _changed(change, command: str) -> bool:
    try:
        return change(command)
    except Unreadable as e:
        raise web.HTTPServiceUnavailable(text=str(e)) from None


async def _command_id(request: web.Request) -> str:
    command = (await _json(request)).get("id")
    if not isinstance(command, str):
        raise web.HTTPBadRequest(text="expected id")
    return command


async def enable_command(request: web.Request) -> web.Response:
    """Switches one of Bitty's commands on or off: `{"id": …, "enabled": …}`."""
    body = await _json(request)
    command, on = body.get("id"), body.get("enabled")
    if not isinstance(command, str) or not isinstance(on, bool):
        raise web.HTTPBadRequest(text="expected id and enabled")
    if not _changed(lambda c: request.app[COMMANDS].enable(c, on), command):
        raise web.HTTPNotFound(text="no such command")
    return web.json_response({"enabled": on})


async def update_command(request: web.Request) -> web.Response:
    """The user's edit of one of Bitty's commands, on the console: `{"id": …}`
    with any of `phrases`, `command` and `description`."""
    return await _update_command(request, ("phrases", "command", "description"))


async def rephrase_command(request: web.Request) -> web.Response:
    """New phrases for a command, from the watch: `{"id", "phrases"}`. What a
    command runs is changed only on the console, never with a watch's key."""
    return await _update_command(request, ("phrases",))


async def _update_command(request: web.Request, allowed: tuple[str, ...]) -> web.Response:
    body = await _json(request)
    command = body.get("id")
    if not isinstance(command, str):
        raise web.HTTPBadRequest(text="expected id")
    if set(body) - {"id", *allowed}:
        raise web.HTTPForbidden(text=f"only {', '.join(allowed)} can be changed here")
    changes = {k: body[k] for k in allowed if k in body}
    try:
        if not _changed(lambda c: request.app[COMMANDS].update(c, changes), command):
            raise web.HTTPNotFound(text="no such command")
    except Refused as e:
        raise web.HTTPConflict(text=str(e)) from None
    return web.json_response({"updated": True})


async def receive_piece(request: web.Request) -> web.Response:
    """A piece the watch recorded in the background, kept for the night in
    incoming/<watch>/. Sending one twice is harmless: the second is dropped."""
    name = request.match_info["name"]
    if not PIECE.fullmatch(name):
        raise web.HTTPBadRequest(text="expected <epoch ms>.ogg")
    if DATABASE not in request.app:
        raise web.HTTPServiceUnavailable(text="listening all day needs Bitty's database")
    folder = request.app[AMBIENT_DIR]
    incoming = folder / "incoming" / request[WATCH]
    piece = incoming / name
    if await asyncio.to_thread(piece.exists):
        return web.json_response({"kept": True})
    await asyncio.to_thread(incoming.mkdir, parents=True, exist_ok=True)
    # a request's own: a watch that gave up waiting sends the piece again
    # while the first one may still be arriving
    partial = incoming / f".{name}.{secrets.token_hex(4)}.part"
    size = 0
    try:
        out = await asyncio.to_thread(partial.open, "wb")
        with out:
            async for chunk in request.content.iter_chunked(64 * 1024):
                size += len(chunk)
                if size > MAX_PIECE:
                    raise web.HTTPRequestEntityTooLarge(max_size=MAX_PIECE, actual_size=size)
                await asyncio.to_thread(out.write, chunk)
        if not await asyncio.to_thread(_publish, partial, piece):
            return web.json_response({"kept": True})
    finally:
        await asyncio.to_thread(partial.unlink, missing_ok=True)
    battery = request.headers.get("X-Bitty-Battery", "")
    if BATTERY.fullmatch(battery):
        # what listening all day costs the watch, one line per piece, with
        # what it did meanwhile (seconds heard, kept, spotted…) when it says
        listening = request.headers.get("X-Bitty-Listening", "")
        listening = f" {listening}" if LISTENING.fullmatch(listening) else ""
        line = f"{datetime.now().astimezone().isoformat(timespec='seconds')} {name} {battery}{listening}\n"
        await asyncio.to_thread(_append, folder / "battery.log", line)
    log.info("kept a piece from a watch: %d bytes", size)
    return web.json_response({"kept": True}, status=201)


def _publish(partial: Path, piece: Path) -> bool:
    """Puts a piece that arrived whole where the night finds it; False when
    another request for the same piece got there first."""
    try:
        os.link(partial, piece)
    except FileExistsError:
        return False
    except OSError:
        # a filesystem without hard links: the check and the move aren't one
        if piece.exists():
            return False
        partial.replace(piece)
    return True


def _append(path: Path, line: str) -> None:
    with path.open("a") as out:
        out.write(line)


async def watch_settings(request: web.Request) -> web.Response:
    settings = request.app[SETTINGS].read()
    return web.json_response({"watch": settings["watch"], "changed_at": settings["changed_at"]})


async def watch_settings_change(request: web.Request) -> web.Response:
    """The watch's own change of its settings, `{"watch": {…}}`: the latest,
    from now on; on its first sync also `{"unset": {…}}`, its settings, kept
    for any never set from either side."""
    body = await _json(request)
    try:
        changed = request.app[SETTINGS].change_watch(body.get("watch", {}), body.get("unset"))
    except settings_refused as e:
        raise web.HTTPBadRequest(text=str(e)) from None
    return web.json_response(changed)


async def watch_voices(request: web.Request) -> web.Response:
    try:
        request.app[SETTINGS].offer_voices((await _json(request)).get("voices"))
    except settings_refused as e:
        raise web.HTTPBadRequest(text=str(e)) from None
    return web.json_response({"kept": True})


async def voice_hear(request: web.Request) -> web.Response:
    """The watch's speech, to the worker (worker.py), heard in the languages
    the user speaks to her and with her names; 503 has the watch hear it itself."""
    watch = request.app[SETTINGS].read()["watch"]
    languages = ["en", *([watch["second_language"]] if watch["second_language"] else [])]
    return await request.app[WORKER].hear(request, languages, watch["wake_words"])


async def voice_say(request: web.Request) -> web.Response:
    return await request.app[WORKER].say(request)


async def voice_voices(request: web.Request) -> web.Response:
    return await request.app[WORKER].voices(request)


async def runs(request: web.Request) -> web.Response:
    return await request.app[RUNS].run(request, request[WATCH])


async def run_status(request: web.Request) -> web.Response:
    return await request.app[RUNS].status(request, request[WATCH])


async def run_events(request: web.Request) -> web.StreamResponse:
    return await request.app[RUNS].events(request, request[WATCH])


async def run_approval(request: web.Request) -> web.Response:
    return await request.app[RUNS].approval(request, request[WATCH])


# -- OpenChamber, for the watch and the connector ----------------------------------


def _chamber(request: web.Request) -> Chamber:
    if CHAMBER not in request.app:
        raise web.HTTPServiceUnavailable(text="OpenChamber isn't connected to this Bitty")
    return request.app[CHAMBER]


def _board(request: web.Request) -> Board:
    """What waits on the user, when anything that may wait is connected."""
    if not _connected(request.app)["agents"] and not request.app[BOARD].listed():
        raise web.HTTPServiceUnavailable(text="no agents are connected to this Bitty")
    return request.app[BOARD]


async def chamber_items(request: web.Request) -> web.Response:
    """What waits on the user, numbered: OpenChamber's questions, approvals,
    choice pages, workflows, and sessions that finished while they were away,
    and what Claude Code and Codex wait for on the computers; `reachable`
    is OpenChamber's (null without it)."""
    board = _board(request)
    reachable = request.app[CHAMBER].reachable if CHAMBER in request.app else None
    return web.json_response({"items": board.listed(), "reachable": reachable})


async def chamber_answer(request: web.Request) -> web.Response:
    """The user's answer: `{"id": 7, "ref": "…", "action": "send", "values":
    {"q0": "Blue"}}`, the ref the item's own (410 when it's gone), the action
    one of its own. The connector may not approve or run anything."""
    body = await _json(request)
    number, ref = body.get("id"), body.get("ref")
    action, values = body.get("action"), body.get("values") or {}
    if (
        not isinstance(number, int)
        or not isinstance(ref, str)
        or not isinstance(action, str)
        or not isinstance(values, dict)
    ):
        raise web.HTTPBadRequest(text="expected id, ref, action and values")
    hub = _board(request)
    if request.path.startswith(CONNECTOR):
        kind = next((i["kind"] for i in hub.listed() if i["id"] == number), None)
        if action in USERS_ALONE or (kind == "secret" and action != "decline"):
            raise web.HTTPForbidden(
                text="only the user approves or gives secrets, on the watch or in OpenChamber"
            )
    done = await _from_openchamber(hub.answer(request.app[SESSION], number, ref, action, values))
    log.info("answered #%d: %s", number, done)
    return web.json_response({"done": done})


async def _from_openchamber(reading):
    """What OpenChamber gave, or the HTTP error for why it couldn't."""
    try:
        return await reading
    except chamber.Offline as e:
        raise web.HTTPServiceUnavailable(text=str(e)) from None
    except chamber.Gone as e:
        raise web.HTTPGone(text=str(e)) from None
    except chamber.Refused as e:
        raise web.HTTPBadRequest(text=str(e)) from None


async def chamber_sessions(request: web.Request) -> web.Response:
    hub = _chamber(request)
    return web.json_response(await _from_openchamber(hub.sessions(request.app[SESSION])))


async def chamber_projects(request: web.Request) -> web.Response:
    hub = _chamber(request)
    return web.json_response(await _from_openchamber(hub.projects(request.app[SESSION])))


async def chamber_session(request: web.Request) -> web.Response:
    hub = _chamber(request)
    reading = hub.read(request.app[SESSION], request.match_info["id"])
    return web.json_response(await _from_openchamber(reading))


async def chamber_send(request: web.Request) -> web.Response:
    text = (await _json(request)).get("text")
    if not isinstance(text, str) or not text.strip():
        raise web.HTTPBadRequest(text="expected text")
    hub = _chamber(request)
    await _from_openchamber(hub.send(request.app[SESSION], request.match_info["id"], text))
    return web.json_response({"sent": True})


async def chamber_start(request: web.Request) -> web.Response:
    body = await _json(request)
    directory, text, title = body.get("directory"), body.get("text"), body.get("title")
    if not isinstance(directory, str) or not isinstance(text, str) or not text.strip():
        raise web.HTTPBadRequest(text="expected directory and text")
    hub = _chamber(request)
    title = title if isinstance(title, str) else None
    started = await _from_openchamber(hub.start(request.app[SESSION], directory, text, title))
    return web.json_response(started, status=201)


# -- a computer's hook for Claude Code and Codex -------------------------------------


async def agent_ask(request: web.Request) -> web.Response:
    """What Claude Code or Codex waits on the user for: `{"harness":
    "claude-code"|"codex", "computer", "kind": "permission"|"question"|
    "finished"|"failed", "session": {"id", "cwd"}, "tool", "input",
    "questions", "message"}`. Gives `{"ref"}` to wait on at once."""
    body = await _json(request)
    try:
        ref = await request.app[AGENTS].ask(request[COMPUTER], body)
    except agents_module.Refused as e:
        raise web.HTTPBadRequest(text=str(e)) from None
    except agents_module.Busy as e:
        raise web.HTTPServiceUnavailable(text=str(e)) from None
    return web.json_response({"ref": ref}, status=201)


async def agent_wait(request: web.Request) -> web.Response:
    """The user's answer, `{"action", "values"}`, once given; 204 after `wait`
    seconds (25 by default, under a proxy's idle limit) without one; 410
    when it isn't waiting any more. Each poll keeps it on the watch."""
    try:
        wait = min(max(float(request.query.get("wait", "25")), 0.0), 50.0)
    except ValueError:
        raise web.HTTPBadRequest(text="wait is seconds") from None
    agents = request.app[AGENTS]
    try:
        answer = await agents.wait(request[COMPUTER], request.match_info["ref"], wait)
    except agents_module.Gone as e:
        raise web.HTTPGone(text=str(e)) from None
    if answer is None:
        return web.Response(status=204)
    return web.json_response(answer)


async def agent_withdraw(request: web.Request) -> web.Response:
    """The hook is done with it (answered in the terminal, or it ended)."""
    await request.app[AGENTS].withdraw(request[COMPUTER], request.match_info["ref"])
    return web.Response(status=204)


# -- the connector (Hermes's plugin) -------------------------------------------------


async def notify(request: web.Request) -> web.Response:
    """Bitty's message to the user's watches: `{"text": …, "title": …}`, at
    most MAX_MESSAGE bytes of UTF-8 (a push holds bytes, not characters)."""
    body = await _json(request)
    text, title = body.get("text"), body.get("title") or "Bitty"
    if not isinstance(text, str) or not text.strip() or not isinstance(title, str):
        raise web.HTTPBadRequest(text="expected text")
    size = len(text.encode())
    if size > MAX_MESSAGE:
        raise web.HTTPRequestEntityTooLarge(
            max_size=MAX_MESSAGE,
            actual_size=size,
            text=f"the text is {size} bytes of UTF-8; a message holds {MAX_MESSAGE} at most",
        )
    try:
        await request.app[PUSH].send(request.app[SESSION], title[:100], text)
    except TooLong as e:
        raise web.HTTPRequestEntityTooLarge(
            max_size=MAX_MESSAGE, actual_size=size, text=f"too long for a push: {e}"
        ) from None
    except NotSetUp as e:
        raise web.HTTPServiceUnavailable(text=str(e)) from None
    except (aiohttp.ClientError, RuntimeError) as e:
        log.warning("sending to the watch failed: %s", e)
        raise web.HTTPBadGateway(text=str(e)) from None
    return web.json_response({"sent": True})


async def propose_command(request: web.Request) -> web.Response:
    """Bitty's proposal: `{"phrases": […], "command": …, "description": …}`.
    Kept for the user, who is told on the watch; it runs only once they approve."""
    body = await _json(request)
    try:
        proposal = request.app[COMMANDS].propose(
            body.get("phrases"), body.get("command"), body.get("description")
        )
    except Refused as e:
        raise web.HTTPConflict(text=str(e)) from None
    except Unreadable as e:
        raise web.HTTPServiceUnavailable(text=str(e)) from None
    log.info("Bitty proposed a command")
    _tell_later(
        request.app,
        "about the proposal",
        request.app[PUSH].send(
            request.app[SESSION],
            "New command",
            f'I can make "{proposal["phrases"][0]}" instant: {proposal["description"]} '
            "Approve it in Settings, Commands.",
        ),
    )
    return web.json_response({"id": proposal["id"]}, status=201)


async def next_command(request: web.Request) -> web.Response:
    """The next approved command to run, for the plugin to run where Hermes
    runs: `{"id", "command", "seconds"}`, or 204 after `wait` seconds without one."""
    try:
        wait = min(max(float(request.query.get("wait", "25")), 0.0), 50.0)
    except ValueError:
        raise web.HTTPBadRequest(text="wait is seconds") from None
    job = await request.app[COMMANDS].runner.next(wait)
    if job is None:
        return web.Response(status=204)
    return web.json_response(job)


async def command_done(request: web.Request) -> web.Response:
    """What came of a command: `{"exit", "out", "err", "timed_out"}`."""
    body = await _json(request)
    if not request.app[COMMANDS].runner.done(request.match_info["job"], body):
        raise web.HTTPGone(text="no one is waiting for that any more")
    return web.json_response({"kept": True})


async def connector_connected(request: web.Request) -> web.Response:
    """What's connected to this Bitty, as the watch's hello says it: the
    plugin offers Hermes the OpenChamber tools only when OpenChamber is."""
    return web.json_response(_connected(request.app))


async def connector_name_voice(request: web.Request) -> web.Response:
    """Hermes, on the user's word, names a voice: `{"voice", "name"}`."""
    body = await _json(request)
    if not isinstance(body.get("voice"), str) or not isinstance(body.get("name"), str):
        raise web.HTTPBadRequest(text="expected voice and name")
    voices = _voices(request)
    changed = await _change_voices(lambda: voices.name(body["voice"], body["name"]))
    return web.json_response({"lines": changed})


async def connector_day(request: web.Request) -> web.Response:
    """A day's lines, for Hermes's digest of it."""
    found = await _in_db(console.day, _database(request), _day(request))
    if found is None:
        raise web.HTTPNotFound()
    return web.json_response(found)


async def day_note(request: web.Request) -> web.Response:
    """Hermes's note on a day: `{"text": markdown}`; it replaces any before."""
    which = _day(request)
    text = (await _json(request)).get("text")
    if not isinstance(text, str) or not text.strip() or len(text) > 50_000:
        raise web.HTTPBadRequest(
            text="expected text, the note in markdown, at most 50,000 characters"
        )
    await _in_db(_write_note, _database(request), which, text)
    return web.json_response({"kept": True})


def _write_note(database: ConnectionPool, which: str, text: str) -> None:
    with database.connection() as conn:
        conn.execute(
            """insert into day_notes (day, text) values (%s, %s)
               on conflict (day) do update set text = excluded.text, written_at = now()""",
            (which, text),
        )


def _tell_later(app: web.Application, what: str, telling) -> None:
    """Tells the watch something in the background: what's told is already
    kept, so the answer doesn't wait on the push service (or fail with it)."""

    async def tell():
        try:
            await telling
        except Exception as e:  # noqa: BLE001 (only the telling failed)
            log.warning("couldn't tell the watch %s: %s", what, e)

    task = asyncio.create_task(tell())
    app[TELLING].add(task)
    task.add_done_callback(app[TELLING].discard)


# -- the console -------------------------------------------------------------------


async def console_root(request: web.Request) -> web.Response:
    raise web.HTTPFound("/console/")


# the console's pages can't be framed, sniffed or followed back here; and a
# CDN in front leaves them as they are (no script added on the way)
PAGE_HEADERS = {
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


async def root_icon(request: web.Request) -> web.FileResponse:
    """The console's icon at the host's root (`ROOT_ICONS`)."""
    path = console.built_file(request.app[CONSOLE_DIR], request.path.lstrip("/"))
    if path is None:
        raise web.HTTPNotFound()
    return web.FileResponse(
        path,
        headers={
            "Content-Type": ROOT_ICONS[request.path],
            "Cache-Control": "public, max-age=86400",
        },
    )


async def console_page(request: web.Request) -> web.FileResponse:
    """The built console (apps/console): its files, and for any other page
    under /console/ its single page, which routes in the browser."""
    return _console_file(request, request.app[CONSOLE_DIR], PAGE_HEADERS)


async def hermes_console_page(request: web.Request) -> web.FileResponse:
    """The console built for Hermes's dashboard, which the bitty plugin
    there proxies into a tab: framed by the dashboard's own pages, so the
    same origin may frame it (from here, only static files)."""
    headers = PAGE_HEADERS | {"X-Frame-Options": "SAMEORIGIN"}
    return _console_file(request, request.app[HERMES_CONSOLE_DIR], headers)


def _console_file(request: web.Request, built: Path, page_headers: dict) -> web.FileResponse:
    name = request.match_info["name"]
    if ".." in name.split("/"):
        raise web.HTTPNotFound()
    path = console.built_file(built, name)
    if path is not None and name.startswith("_app/immutable/"):
        # named for their content: a new build gets new names
        return web.FileResponse(
            path,
            headers=page_headers
            | {"Cache-Control": "public, max-age=31536000, immutable, no-transform"},
        )
    if path is None:
        # a page; a missing file (one with a dot in its name) isn't
        page = console.built_file(built, "200.html")
        if "." in name.rsplit("/", 1)[-1] or page is None:
            raise web.HTTPNotFound()
        path = page
    return web.FileResponse(
        path, headers=page_headers | {"Cache-Control": "no-cache, no-transform"}
    )


async def console_login(request: web.Request) -> web.Response:
    password = (await _json(request)).get("password")
    if not isinstance(password, str) or len(password) > 200:
        raise web.HTTPBadRequest(text="expected password")
    try:
        sessions = request.app[SESSIONS]
        token = await sessions.login(console.address(request, sessions), password)
    except console.TooMany:
        log.warning("too many failed console logins")
        raise web.HTTPTooManyRequests(text="too many tries; wait a while") from None
    if token is None:
        log.info("a failed console login")
        raise web.HTTPUnauthorized(text="wrong password")
    log.info("a console login")
    response = web.json_response({"in": True})
    response.set_cookie(
        console.COOKIE,
        token,
        max_age=console.SESSION_SECONDS,
        httponly=True,
        secure=True,
        samesite="Strict",
        path="/",
    )
    return response


async def console_logout(request: web.Request) -> web.Response:
    request.app[SESSIONS].logout(request.cookies.get(console.COOKIE))
    response = web.json_response({"in": False})
    response.del_cookie(console.COOKIE, path="/")
    return response


async def console_session(request: web.Request) -> web.Response:
    sessions = request.app[SESSIONS]
    signed_in = sessions.valid(request.cookies.get(console.COOKIE)) or console.is_dashboard(
        request, request.app[DASHBOARD_TOKEN]
    )
    return web.json_response({"in": signed_in, "set_up": sessions.set_up})


async def console_connected(request: web.Request) -> web.Response:
    """What's connected to this Bitty, and whether each answers now."""
    app = request.app
    found = _connected(app)
    found["push"] = app[PUSH].set_up
    # how many watches pushes reach, and what keeps the others out
    found["push_watches"] = await asyncio.to_thread(app[WATCHES].push_summary, app[PUSH].allowed)
    found["worker_status"] = await app[WORKER].status()
    found["computers"] = len(app[AGENTS].computers.listed())
    if CHAMBER in app:
        found["openchamber_reachable"] = app[CHAMBER].reachable
    return web.json_response(found)


def _database(request: web.Request) -> ConnectionPool:
    found = request.app.get(DATABASE)
    if found is None:
        raise web.HTTPServiceUnavailable(text="Bitty's database isn't set up")
    return found


async def _in_db(act, *args):
    """Reads from the database off the event loop, so the watch isn't kept
    waiting; the database not answering is a 503, not a crash."""
    try:
        return await asyncio.to_thread(act, *args)
    except psycopg.Error as e:
        log.warning("Bitty's database didn't answer: %s", type(e).__name__)
        raise web.HTTPServiceUnavailable(text="Bitty's database isn't answering") from None


def _voices(request: web.Request) -> VoiceStore:
    return VoiceStore(_database(request), request.app[AMBIENT_DIR])


async def voice_list(request: web.Request) -> web.Response:
    voices = _voices(request)
    return web.json_response(
        {"voices": await _in_db(voices.listed), "kinds": await _in_db(voices.kinds)}
    )


async def console_waiting(request: web.Request) -> web.Response:
    """What waits on the user, counted, for the console's badge: voices to
    name (null without the database) and Bitty's proposals."""
    try:
        unnamed = await _in_db(_voices(request).to_name)
    except web.HTTPServiceUnavailable:
        unnamed = None
    proposals = len(request.app[COMMANDS].listed()["proposals"])
    return web.json_response({"unnamed": unnamed, "proposals": proposals})


async def kind_add(request: web.Request) -> web.Response:
    """A new kind of sound that isn't a person: `{"name": …}`."""
    body = await _json(request)
    if not isinstance(body.get("name"), str):
        raise web.HTTPBadRequest(text="expected a name")
    voices = _voices(request)
    added = await _change_voices(lambda: voices.add_kind(body["name"]))
    return web.json_response({"id": added})


async def kind_change(request: web.Request) -> web.Response:
    """Renames a kind (`{"name": …}`) or removes it (`{"remove": true}`), its
    voices unmarked again."""
    try:
        kind = int(request.match_info["kind"])
    except ValueError:
        raise web.HTTPNotFound(text="no such kind") from None
    body = await _json(request)
    voices = _voices(request)
    if body.get("remove") is True:
        changed = await _change_voices(lambda: voices.remove_kind(kind))
    elif isinstance(body.get("name"), str):
        changed = await _change_voices(lambda: voices.rename_kind(kind, body["name"]))
    else:
        raise web.HTTPBadRequest(text="expected a name, or remove")
    return web.json_response({"voices": changed})


async def voice_sample(request: web.Request) -> web.FileResponse:
    path = await _in_db(_voices(request).sample, request.match_info["voice"])
    if path is None:
        raise web.HTTPNotFound()
    return web.FileResponse(
        path, headers={"Content-Type": "audio/ogg", "Cache-Control": "no-store"}
    )


async def voice_change(request: web.Request) -> web.Response:
    """Names, merges, marks, sets apart, samples again or forgets a voice:
    `{"name": …}`, `{"into": …}`, `{"kind": id | "person" | null}`,
    `{"from": …}`, `{}`."""
    voices, voice, change = (
        _voices(request),
        request.match_info["voice"],
        request.match_info["change"],
    )
    body = await _json(request) if request.can_read_body else {}
    if change == "name" and isinstance(body.get("name"), str):
        changed = await _change_voices(lambda: voices.name(voice, body["name"]))
    elif change == "merge" and isinstance(body.get("into"), str):
        changed = await _change_voices(lambda: voices.merge(voice, body["into"]))
    elif change == "kind" and "kind" in body and _a_kind(body["kind"]):
        person = body["kind"] == "person"
        kind = None if person else body["kind"]
        changed = await _change_voices(lambda: voices.mark(voice, kind, person))
    elif change == "apart" and isinstance(body.get("from"), str):
        changed = await _change_voices(lambda: voices.apart(voice, body["from"]))
    elif change == "resample":
        changed = await _change_voices(lambda: voices.resample(voice))
    elif change == "forget":
        changed = await _change_voices(lambda: voices.forget(voice))
    else:
        raise web.HTTPBadRequest(
            text="expected name, merge (into), kind, apart (from), resample or forget"
        )
    log.info("a voice was changed from the console: %s", change)
    return web.json_response({"lines": changed})


def _a_kind(kind) -> bool:
    """A voice's mark as the console sends it: a kind's id, `person`, or none."""
    return kind is None or kind == "person" or (type(kind) is int and kind > 0)


async def voice_merge_all(request: web.Request) -> web.Response:
    """Merges voices in one go: `{"pairs": [[voice, into], …]}`, those the
    user picked, as they are; or `{"sure": [[voice, into, kind], …]}`, those
    the console showed as surely someone (`kind` person or background), each
    only while it still is (voices.merge_sure)."""
    body = await _json(request)
    sure, pairs = "sure" in body, body.get("sure", body.get("pairs"))
    size = 3 if sure else 2
    if not (
        isinstance(pairs, list)
        and len(pairs) <= MAX_MERGES
        and all(
            isinstance(p, list) and len(p) == size and all(isinstance(v, str) for v in p)
            for p in pairs
        )
    ):
        raise web.HTTPBadRequest(
            text=f"expected up to {MAX_MERGES} pairs [voice, into], or sure [voice, into, kind]"
        )
    voices = _voices(request)
    merge = voices.merge_sure if sure else voices.merge_all
    merged = await _change_voices(lambda: merge([tuple(p) for p in pairs]))
    log.info("%d voices merged from the console", merged)
    return web.json_response({"merged": merged})


async def _change_voices(act) -> int:
    """Runs a voice change off the event loop (it may wait on the database)."""
    try:
        return await _in_db(act)
    except KeyError:
        raise web.HTTPNotFound(text="no such voice") from None
    except voices_refused as e:
        raise web.HTTPConflict(text=str(e)) from None


async def listening_status(request: web.Request) -> web.Response:
    settings = request.app[SETTINGS].read()
    # the days kept are the database's; the rest is kept here, and shows without it
    try:
        days = await _in_db(_day_count, _database(request))
    except web.HTTPServiceUnavailable:
        days = None

    def here() -> dict:
        return console.listening(request.app[AMBIENT_DIR], settings["keep_days"], days) | {
            "night_status": request.app[NIGHT].status()
        }

    return web.json_response(
        await asyncio.to_thread(here)
        | {
            "keep_audio_days": settings["keep_audio_days"],
            "ambient": settings["watch"]["ambient"],
            "paused": settings["watch"]["paused"],
            "night": settings["night"],
            # heard at night too (night.night_languages)
            "second_language": settings["watch"]["second_language"],
        }
    )


def _day_count(database: ConnectionPool) -> int:
    """The days with lines, from their pieces: a row a piece, not a line."""
    with database.connection() as conn:
        return conn.execute(
            """select count(distinct p.day) from pieces p
               where exists (select 1 from lines l where l.piece = p.piece)"""
        ).fetchone()[0]


async def listening_keep(request: web.Request) -> web.Response:
    """How long transcripts (`keep_days`) and recordings (`keep_audio_days`) are kept."""
    body = await _json(request)
    try:
        kept = request.app[SETTINGS].keep(body.get("keep_days"), body.get("keep_audio_days"))
    except settings_refused as e:
        raise web.HTTPBadRequest(text=str(e)) from None
    # kept for less from now: what's older goes now, queued or not, not at the next night
    await request.app[NIGHT].forget_recordings(queued=True)
    return web.json_response(kept)


async def night_change(request: web.Request) -> web.Response:
    """When the night runs, and the languages spoken around the user."""
    try:
        night = request.app[SETTINGS].change_night(await _json(request))
    except settings_refused as e:
        raise web.HTTPBadRequest(text=str(e)) from None
    return web.json_response({"night": night})


async def night_run(request: web.Request) -> web.Response:
    """Starts the night now, without waiting for it."""
    night = request.app[NIGHT]
    if not night.set_up:
        raise web.HTTPServiceUnavailable(text="the night needs a worker and Bitty's database")
    if night.running:
        raise web.HTTPConflict(text="the night is running already")
    _tell_later(request.app, "the night", night.run())
    return web.json_response(await asyncio.to_thread(night.status) | {"running": True}, status=202)


def _day(request: web.Request) -> str:
    which = request.match_info["day"]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", which):
        raise web.HTTPNotFound()
    return which


async def day_list(request: web.Request) -> web.Response:
    return web.json_response({"days": await _in_db(console.day_list, _database(request))})


async def console_day_list(request: web.Request) -> web.Response:
    """The days transcribed, and those with recordings only (today's, before
    its night), each with how many recordings it has."""
    listed = await _in_db(console.day_list, _database(request))
    audio = await asyncio.to_thread(recordings.days, request.app[AMBIENT_DIR])
    return web.json_response({"days": console.with_recordings(listed, audio)})


async def one_day(request: web.Request) -> web.Response:
    """A day's lines and its recordings, for the console."""
    which = _day(request)
    found = await _in_db(console.day, _database(request), which)
    try:
        audio = await asyncio.to_thread(
            recordings.for_day, request.app[AMBIENT_DIR], date.fromisoformat(which)
        )
    except ValueError:
        raise web.HTTPNotFound() from None
    if found is None and not audio:
        raise web.HTTPNotFound()
    return web.json_response(
        (found or {"day": which, "said": [], "note": None}) | {"recordings": audio}
    )


async def recording(request: web.Request) -> web.FileResponse:
    """A watch's piece's audio, to be played on the console (ranges, so it seeks)."""
    name = request.match_info["piece"]
    if not PIECE.fullmatch(name):
        raise web.HTTPNotFound()
    path = await asyncio.to_thread(
        recordings.path_of,
        request.app[AMBIENT_DIR],
        request.match_info["watch"],
        int(name.removesuffix(".ogg")),
    )
    if path is None:
        raise web.HTTPNotFound()
    return web.FileResponse(
        path, headers={"Content-Type": "audio/ogg", "Cache-Control": "no-store"}
    )


async def transcribe_again(request: web.Request) -> web.Response:
    """Has the night transcribe again the recordings kept of some days,
    `{"days": ["YYYY-MM-DD", …]}`, or all of them, `{"all": true}`; how many
    pieces. Their lines stay until the new ones are in."""
    body = await _json(request)
    if body.get("all") is True:
        days = None
    else:
        given = body.get("days")
        if not isinstance(given, list) or not given or len(given) > 400:
            raise web.HTTPBadRequest(text="expected days, a list of YYYY-MM-DD, or all")
        try:
            days = {date.fromisoformat(day) for day in given if isinstance(day, str)}
        except ValueError:
            raise web.HTTPBadRequest(text="expected days as YYYY-MM-DD") from None
        if len(days) != len(given):
            raise web.HTTPBadRequest(text="expected days as YYYY-MM-DD")
    try:
        queued = await request.app[NIGHT].redo(days)
    except NightBusy:
        raise web.HTTPConflict(text="the night is running; ask again when it's done") from None
    log.info("%d recorded pieces to transcribe again", queued)
    return web.json_response({"queued": queued})


async def console_watch(request: web.Request) -> web.Response:
    return web.json_response(request.app[SETTINGS].read())


async def console_worker(request: web.Request) -> web.Response:
    """The worker, for the console: set up, answering, its voices."""
    return web.json_response(await request.app[WORKER].status())


async def console_judges(request: web.Request) -> web.Response:
    """The night's judges, in the order the worker tries them, whether each
    has a key (never the key), and whether they're the console's or the
    environment's."""
    return web.json_response(request.app[JUDGES].listed())


async def console_judges_change(request: web.Request) -> web.Response:
    """The night's judges: `{"judges": [{"url", "model", "key"}]}`, in order;
    a key left out stays as it was."""
    try:
        listed = request.app[JUDGES].change((await _json(request)).get("judges"))
    except judges_refused as e:
        raise web.HTTPBadRequest(text=str(e)) from None
    log.info("the night's judges changed: %d", len(listed["judges"]))
    return web.json_response(listed)


async def console_judges_check(request: web.Request) -> web.Response:
    """Whether each judge answers the worker, which is what asks them."""
    judges = request.app[JUDGES].for_worker()
    if not judges:
        return web.json_response({"judges": []})
    try:
        found = await request.app[WORKER].check_judges(judges)
    except working.NotSetUp:
        raise web.HTTPServiceUnavailable(text="no worker is set up to ask them") from None
    except working.Failed as e:
        raise web.HTTPServiceUnavailable(text=str(e)) from None
    return web.json_response({"judges": found})


async def console_watch_change(request: web.Request) -> web.Response:
    """Changes the watch's settings from the console; the watches are told to
    fetch them (each applies them when it hears, or next time Bitty opens)."""
    try:
        changed = request.app[SETTINGS].change_watch((await _json(request)).get("watch"))
    except settings_refused as e:
        raise web.HTTPBadRequest(text=str(e)) from None
    _tell_later(
        request.app,
        "its settings changed",
        request.app[PUSH].send_settings(request.app[SESSION]),
    )
    return web.json_response(changed)


async def console_watches(request: web.Request) -> web.Response:
    """The paired watches, and pairing: whether it's open, who waits, and the
    address a watch pairs with (null when not set: the console's own then)."""
    watches = request.app[WATCHES]
    return web.json_response(
        {"watches": watches.listed(request.app[PUSH].allowed), "address": request.app[PUBLIC_URL]}
        | watches.window()
    )


async def console_watch_metrics(request: web.Request) -> web.Response:
    """Private battery/connection diagnostics; only still-paired watches."""
    watches = await asyncio.to_thread(request.app[WATCHES].listed)
    result = await asyncio.to_thread(request.app[PUSH].live.diagnostics, [w["id"] for w in watches])
    for watch in watches:
        if watch["id"] in result["watches"]:
            result["watches"][watch["id"]]["name"] = watch["name"]
    return web.json_response(result, headers={"Cache-Control": "no-store"})


async def pairing_change(request: web.Request) -> web.Response:
    """Opens pairing for a while, closes it, approves a waiting watch by its
    code, or makes a one-time pass for a watch reached over adb:
    `{"open": true}`, `{"open": false}`, `{"approve": "123456"}`, `{"adb": true}`."""
    body = await _json(request)
    watches = request.app[WATCHES]
    if body.get("open") is True:
        watches.open()
    elif body.get("open") is False:
        watches.close()
    elif "approve" in body:
        try:
            paired = watches.approve(body["approve"])
        except watches_module.Refused as e:
            raise web.HTTPBadRequest(text=str(e)) from None
        log.info("a watch was paired")
        return web.json_response({"paired": paired})
    elif body.get("adb") is True:
        return web.json_response({"adb_pass": watches.adb_pass()})
    else:
        raise web.HTTPBadRequest(text="expected open, approve or adb")
    return web.json_response(watches.window())


async def watch_change(request: web.Request) -> web.Response:
    """Renames a paired watch (`{"name"}`) or unpairs it (`{"forget": true}`)."""
    body = await _json(request)
    watches, watch = request.app[WATCHES], request.match_info["watch"]
    if body.get("forget") is True:
        done = watches.forget(watch)
        if done:
            await asyncio.to_thread(request.app[PUSH].live.forget, watch)
    elif isinstance(body.get("name"), str):
        done = watches.rename(watch, body["name"])
    else:
        raise web.HTTPBadRequest(text="expected name or forget")
    if not done:
        raise web.HTTPNotFound(text="no such watch")
    return web.json_response({"done": True})


async def console_computers(request: web.Request) -> web.Response:
    """The computers whose Claude Code and Codex reach the watch."""
    return web.json_response({"computers": request.app[AGENTS].computers.listed()})


async def computer_add(request: web.Request) -> web.Response:
    """Connects a computer: `{"name"}`. Gives its token, shown this once."""
    body = await _json(request)
    try:
        made = request.app[AGENTS].computers.make(body.get("name"))
    except agents_module.Refused as e:
        raise web.HTTPBadRequest(text=str(e)) from None
    log.info("a computer was connected")
    return web.json_response(made, status=201)


async def computer_change(request: web.Request) -> web.Response:
    """Renames a computer (`{"name"}`) or revokes its token (`{"forget": true}`)."""
    body = await _json(request)
    agents, computer = request.app[AGENTS], request.match_info["computer"]
    if body.get("forget") is True:
        done = agents.computers.forget(computer)
        await agents.forget_computer(computer)
    elif "name" in body:
        try:
            done = agents.computers.rename(computer, body["name"])
        except agents_module.Refused as e:
            raise web.HTTPBadRequest(text=str(e)) from None
    else:
        raise web.HTTPBadRequest(text="expected name or forget")
    if not done:
        raise web.HTTPNotFound(text="no such computer")
    return web.json_response({"done": True})


async def _json(request: web.Request) -> dict:
    try:
        body = await request.json()
    except ValueError:
        raise web.HTTPBadRequest(text="expected JSON") from None
    if not isinstance(body, dict):
        raise web.HTTPBadRequest(text="expected a JSON object")
    return body


# -- putting it together -------------------------------------------------------------


def make_app(
    *,
    state_dir: Path,
    ambient_dir: Path | None = None,
    push: Push | None = None,
    commands_: Commands | None = None,
    home: Home | None = None,
    sessions: console.Sessions | None = None,
    settings: Settings | None = None,
    console_dir: Path = console.BUILT,
    hermes_console_dir: Path = console.BUILT_FOR_HERMES,
    database: ConnectionPool | None = None,
    chamber_hub: Chamber | None = None,
    agents: Agents | None = None,
    worker: Worker | None = None,
    assistant: Assistant | None = None,
    judges: Judges | None = None,
    public_url: str | None = None,
    watches: Watches | None = None,
    nightly: bool = False,
) -> web.Application:
    """The server, from its parts; whatever isn't given isn't set up."""
    # what's read whole (JSON, mostly from routes open to anyone); pieces and
    # speech stream through with limits of their own
    app = web.Application(middlewares=[guard], client_max_size=MAX_BODY)
    app[WATCHES] = watches or Watches(state_dir / "watches.json")
    app[CONSOLE_DIR] = console_dir
    app[HERMES_CONSOLE_DIR] = hermes_console_dir
    app[PUBLIC_URL] = public_url
    app[SESSIONS] = sessions or console.Sessions(None)
    app[SETTINGS] = settings or Settings(state_dir / "settings.json")
    app[PUSH] = push or Push(None, app[WATCHES], state_path=state_dir / "watch_notifications.sqlite3")
    app[COMMANDS] = commands_ or Commands([], state_dir / "commands.json")
    app[HOME] = home or Home(None, None)
    app[AMBIENT_DIR] = ambient_dir or state_dir / "ambient"
    app[WORKER] = worker or Worker(None, None)
    app[JUDGES] = judges or Judges(app[SETTINGS], state_dir / "judge_keys.json")
    app[RUNS] = Runs(assistant or Nobody())
    app[CONNECTOR_TOKEN] = _token_of(state_dir / "connector_token")
    app[DASHBOARD_TOKEN] = _token_of(state_dir / "dashboard_token")
    if database is not None:
        app[DATABASE] = database
    # OpenChamber's items and the computers' share one board: one numbering,
    # one list for the watch (a hub made with its own telling keeps it)
    board = chamber_hub.board if chamber_hub is not None else Board()
    if board.on_change is None:

        async def told(item: dict | None) -> None:
            # in the background: OpenChamber's poll holds its lock meanwhile
            data = _chamber_data(item)
            _tell_later(app, "about what waits", app[PUSH].send_chamber(app[SESSION], data))

        board.on_change = told
    app[BOARD] = board
    app[AGENTS] = agents or Agents(Computers(state_dir / "computers.json"))
    board.join(app[AGENTS])
    if chamber_hub is not None:
        app[CHAMBER] = chamber_hub

    def tell(text: str) -> None:
        _tell_later(app, "about the night", app[PUSH].send(app[SESSION], "Bitty", text))

    app[NIGHT] = Night(database, app[AMBIENT_DIR], app[WORKER], app[SETTINGS], tell, app[JUDGES])

    async def running(app: web.Application):
        app[SESSION] = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20))
        app[TELLING] = set()
        await app[RUNS].assistant.start()
        await app[WORKER].start()
        background = []
        if CHAMBER in app:
            background.append(asyncio.create_task(app[CHAMBER].run(app[SESSION])))
        background.append(asyncio.create_task(app[AGENTS].run()))
        if nightly:
            background.append(asyncio.create_task(app[NIGHT].every_night()))
        yield
        for task in background + list(app[TELLING]):
            task.cancel()
        await asyncio.gather(*background, *app[TELLING], return_exceptions=True)
        await app[WORKER].stop()
        await app[RUNS].assistant.stop()
        await app[SESSION].close()
        await asyncio.to_thread(app[PUSH].live.store.close)

    app.cleanup_ctx.append(running)
    add = app.router
    add.add_get("/health", health)
    # pairing, and what this Bitty is
    add.add_post("/v1/pair", pair)
    add.add_get("/v1/pair/status", pair_status)
    add.add_get("/v1/hello", hello)
    # the watch's
    add.add_post("/v1/push/register", register)
    add.add_get("/v1/watch/events", watch_events)
    add.add_get("/v1/watch/notifications", watch_notifications)
    add.add_get("/v1/commands", command_list)
    add.add_post("/v1/commands/run", run_command)
    add.add_post("/v1/commands/approve", approve_command)
    add.add_post("/v1/commands/remove", remove_command)
    add.add_post("/v1/commands/home", ask_home)
    add.add_post("/v1/commands/enable", enable_command)
    add.add_post("/v1/commands/update", rephrase_command)
    add.add_put("/v1/ambient/{name}", receive_piece)
    add.add_get("/v1/watch/settings", watch_settings)
    add.add_put("/v1/watch/settings", watch_settings_change)
    add.add_put("/v1/watch/voices", watch_voices)
    add.add_post("/v1/voice/hear", voice_hear)
    add.add_post("/v1/voice/say", voice_say)
    add.add_get("/v1/voice/voices", voice_voices)
    add.add_get("/v1/chamber", chamber_items)
    add.add_post("/v1/chamber/answer", chamber_answer)
    add.add_post("/v1/runs", runs)
    add.add_get("/v1/runs/{run}", run_status)
    add.add_get("/v1/runs/{run}/events", run_events)
    add.add_post("/v1/runs/{run}/approval", run_approval)
    # the connector's
    add.add_get(CONNECTOR + "connected", connector_connected)
    add.add_post(CONNECTOR + "notify", notify)
    add.add_post(CONNECTOR + "commands/propose", propose_command)
    add.add_get(CONNECTOR + "commands/next", next_command)
    add.add_post(CONNECTOR + "commands/{job}/done", command_done)
    add.add_post(CONNECTOR + "voices/name", connector_name_voice)
    add.add_get(CONNECTOR + "days", day_list)
    add.add_get(CONNECTOR + "days/{day}", connector_day)
    add.add_put(CONNECTOR + "days/{day}/note", day_note)
    add.add_get(CONNECTOR + "chamber/items", chamber_items)
    add.add_post(CONNECTOR + "chamber/answer", chamber_answer)
    add.add_get(CONNECTOR + "chamber/sessions", chamber_sessions)
    add.add_post(CONNECTOR + "chamber/sessions", chamber_start)
    add.add_get(CONNECTOR + "chamber/sessions/{id}", chamber_session)
    add.add_post(CONNECTOR + "chamber/sessions/{id}/send", chamber_send)
    add.add_get(CONNECTOR + "chamber/projects", chamber_projects)
    # a computer's hook's
    add.add_post(AGENT + "ask", agent_ask)
    add.add_get(AGENT + "ask/{ref}", agent_wait)
    add.add_delete(AGENT + "ask/{ref}", agent_withdraw)
    # the console's
    add.add_get("/", console_root)
    add.add_get("/console", console_root)
    add.add_get("/console/{name:.*}", console_page)
    for icon in ROOT_ICONS:
        add.add_get(icon, root_icon)
    add.add_get("/hermes/console/{name:.*}", hermes_console_page)
    add.add_post("/v1/console/login", console_login)
    add.add_post("/v1/console/logout", console_logout)
    add.add_get("/v1/console/session", console_session)
    add.add_get("/v1/console/connected", console_connected)
    add.add_get("/v1/console/waiting", console_waiting)
    add.add_get("/v1/console/voices", voice_list)
    add.add_get("/v1/console/voices/{voice}/sample", voice_sample)
    add.add_post("/v1/console/voices/merge", voice_merge_all)
    add.add_post("/v1/console/voices/{voice}/{change}", voice_change)
    add.add_post("/v1/console/kinds", kind_add)
    add.add_post("/v1/console/kinds/{kind}", kind_change)
    add.add_get("/v1/console/listening", listening_status)
    add.add_post("/v1/console/listening", listening_keep)
    add.add_post("/v1/console/night", night_change)
    add.add_post("/v1/console/night/run", night_run)
    add.add_get("/v1/console/days", console_day_list)
    add.add_post("/v1/console/days/again", transcribe_again)
    add.add_get("/v1/console/days/{day}", one_day)
    add.add_get("/v1/console/recordings/{watch}/{piece}", recording)
    add.add_get("/v1/console/commands", command_list)
    for route, handler in [
        ("approve", approve_command),
        ("remove", remove_command),
        ("enable", enable_command),
        ("update", update_command),
    ]:
        add.add_post(f"/v1/console/commands/{route}", handler)
    add.add_get("/v1/console/watch", console_watch)
    add.add_post("/v1/console/watch", console_watch_change)
    add.add_get("/v1/console/worker", console_worker)
    add.add_get("/v1/console/judges", console_judges)
    add.add_post("/v1/console/judges", console_judges_change)
    add.add_get("/v1/console/judges/check", console_judges_check)
    add.add_get("/v1/console/watches", console_watches)
    add.add_get("/v1/console/watch-metrics", console_watch_metrics)
    add.add_post("/v1/console/watches/pairing", pairing_change)
    add.add_post("/v1/console/watches/{watch}", watch_change)
    add.add_get("/v1/console/computers", console_computers)
    add.add_post("/v1/console/computers", computer_add)
    add.add_post("/v1/console/computers/{computer}", computer_change)
    return app


def _token(path: Path) -> Path:
    """A token made the first time: the connector's, which Hermes's plugin
    connects with (`bitty-server connector-token` prints it), or Hermes's
    dashboard's, which signs its Bitty tab in (`bitty-server dashboard-token`)."""
    if not path.exists():
        write_private(path, secrets.token_urlsafe(32) + "\n")
    return path


def _token_of(path: Path) -> str:
    """A token as the guard checks it, read once: one too short to be ours
    (an empty file, say) would let in anyone who sends just as little."""
    token = _token(path).read_text().strip()
    if len(token) < MIN_TOKEN:
        raise RuntimeError(f"{path} holds no token: delete it, and a new one is made at start")
    return token


def _chamber_data(item: dict | None) -> dict | None:
    """What the watches are told of an OpenChamber item that's new (None:
    some went, to clear what they show); its words are cut to fit the push."""
    if item is None:
        return None
    fields = item["fields"]
    about = item["text"] or (fields[0]["label"] if fields else "")
    about = about or (item["session"] or {}).get("title", "")
    return {
        "id": item["id"],
        "ref": item["ref"],
        "title": _fit(f"#{item['id']} {item['title']}", 100),
        "text": about,
    }


def _fit(text: str, size: int) -> str:
    """`text` cut to at most `size` bytes of UTF-8, never inside a character."""
    return text.encode()[:size].decode(errors="ignore")


def chamber_hub(config: Config) -> Chamber | None:
    """OpenChamber's waiting list, when its addresses and token are set up;
    each new item buzzes the watches, and a settled one clears it there
    (make_app tells them)."""
    if not config.openchamber_urls or config.openchamber_token_file is None:
        return None
    return Chamber(
        chamber.OpenChamber(
            config.openchamber_urls, config.openchamber_token_file, config.openchamber_ssh
        ),
        chamber.away_check(config.openchamber_ssh),
    )


def _database_pool(config: Config) -> ConnectionPool | None:
    """Without the database (not set up), all but listening all day, the
    voices and the days still work: the watch never needs it otherwise."""
    if config.database_url_file is None:
        return None
    dsn = db.url(config.database_url_file)
    db.migrate(dsn)
    return db.pool(dsn)


def assistant_of(config: Config) -> Assistant:
    """The assistant the watch talks to, as the configuration says."""
    try:
        which = config.which_assistant
    except ValueError as e:
        sys.exit(str(e))
    if which == "hermes":
        return Hermes(config.hermes_url, config.hermes_key_file)
    if which == "openclaw":
        return OpenClaw(config.openclaw_url, config.state_dir, config.openclaw_agent, VERSION)
    return Nobody()


def serve(config: Config) -> None:
    watches = Watches(config.state_dir / "watches.json")
    push = Push(Key(config.state_dir / "push_key.pem"), watches, config.push_hosts, poll_seconds=config.watch_poll_seconds, poll_seconds_file=config.watch_poll_seconds_file, state_path=config.state_dir / "watch_notifications.sqlite3")
    settings = Settings(config.state_dir / "settings.json")
    database = _database_pool(config)
    app = make_app(
        state_dir=config.state_dir,
        ambient_dir=config.ambient_dir,
        push=push,
        commands_=Commands(commands.load(config.machines_file), config.state_dir / "commands.json"),
        home=Home(config.home_assistant_url, config.home_assistant_token_file),
        sessions=console.Sessions(
            config.console_password_file,
            config.trusted_proxies,
            config.client_address_header,
            config.state_dir / "console_sessions.json",
        ),
        database=database,
        chamber_hub=chamber_hub(config),
        worker=Worker(config.worker_url, config.worker_token_file),
        assistant=assistant_of(config),
        settings=settings,
        public_url=config.public_url,
        judges=Judges(
            settings,
            config.state_dir / "judge_keys.json",
            config.judge_url,
            config.judge_model,
            config.judge_key_file,
        ),
        watches=watches,
        nightly=True,
    )
    log.info("Bitty's server %s on %s:%d", VERSION, config.host, config.port)
    try:
        web.run_app(app, host=config.host, port=config.port, access_log=None)
    finally:
        if database is not None:
            database.close()


def main() -> None:
    parser = argparse.ArgumentParser(prog="bitty-server", description=__doc__.split("\n\n")[0])
    commands_ = parser.add_subparsers(dest="command")
    commands_.add_parser("serve", help="run the server (the default)")
    commands_.add_parser(
        "password", help="set the console's password (asked for, or one line on stdin)"
    )
    commands_.add_parser("connector-token", help="print the token Hermes's plugin connects with")
    commands_.add_parser(
        "dashboard-token", help="print the token Hermes's dashboard shows the console with"
    )
    commands_.add_parser(
        "openclaw-pair", help="pair with OpenClaw's gateway, for its owner to approve"
    )
    commands_.add_parser("doctor", help="say what's set up, and whether each answers")
    notes = commands_.add_parser(
        "import-notes", help="keep day notes (YYYY-MM-DD.md) from a folder"
    )
    notes.add_argument("folder", type=Path)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    config = Config.from_env()
    if args.command in (None, "serve"):
        serve(config)
    elif args.command == "password":
        _password(config)
    elif args.command == "connector-token":
        print(_token(config.connector_token_file).read_text().strip())
    elif args.command == "dashboard-token":
        print(_token(config.dashboard_token_file).read_text().strip())
    elif args.command == "openclaw-pair":
        _openclaw_pair(config)
    elif args.command == "doctor":
        from bitty_server import doctor

        sys.exit(doctor.main(config))
    elif args.command == "import-notes":
        _import_notes(config, args.folder)


def _openclaw_pair(config: Config) -> None:
    if not config.openclaw_url or config.openclaw_token_file is None:
        sys.exit("set BITTY_OPENCLAW_URL and BITTY_OPENCLAW_TOKEN_FILE first")
    try:
        token = config.openclaw_token_file.read_text().strip()
    except OSError as e:
        sys.exit(f"can't read {config.openclaw_token_file} ({e.strerror})")

    def say(line: str) -> None:
        # at once, even into a pipe or a log: the owner acts on it meanwhile
        print(line, flush=True)

    paired = asyncio.run(openclaw.pair(config.openclaw_url, token, config.state_dir, VERSION, say))
    sys.exit(0 if paired else 1)


def _password(config: Config) -> None:
    if config.console_password_file is None:
        sys.exit("set BITTY_CONSOLE_PASSWORD_FILE first")
    if sys.stdin.isatty():
        password = getpass.getpass("The console's password (12 characters or more): ")
        if getpass.getpass("Again: ") != password:
            sys.exit("they differ")
    else:
        password = sys.stdin.readline().rstrip("\n")
    try:
        console.set_password(config.console_password_file, password)
    except ValueError as e:
        sys.exit(str(e))
    print("the console's password is set")


def _import_notes(config: Config, folder: Path) -> None:
    """Day notes kept as files before (YYYY-MM-DD.md), into the database;
    one there already is kept."""
    if config.database_url_file is None:
        sys.exit("set BITTY_DATABASE_URL_FILE first")
    dsn = db.url(config.database_url_file)
    db.migrate(dsn)
    kept = 0
    with psycopg.connect(dsn) as conn:
        for path in sorted(folder.glob("[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9].md")):
            kept += conn.execute(
                "insert into day_notes (day, text, written_at) values (%s, %s, %s) on conflict (day) do nothing",
                (
                    path.stem,
                    path.read_text(),
                    datetime.fromtimestamp(path.stat().st_mtime).astimezone(),
                ),
            ).rowcount
    print(f"kept {kept} day notes")
