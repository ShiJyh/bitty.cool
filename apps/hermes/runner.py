"""The user's approved instant commands, run where Hermes runs.

Bitty's server keeps the commands; when the watch says one, the server hands
it to this plugin, which asks for the next with a long poll, runs it with
`sh -c` as Hermes's own user, stops it (and all it started) after the
seconds the server gives (MAX_SECONDS at most), and sends back what came of
it. A command gets only a plain environment (ENVIRONMENT, and the names the
user lists in BITTY_COMMAND_ENV), never Hermes's own: that holds its
providers' keys and the connector's token. No Hermes imports, so it's
tested on its own."""

from __future__ import annotations

import asyncio
import logging
import math
import os
import signal
import time
from urllib.parse import quote

from .client import Server, ServerError

log = logging.getLogger("bitty")

MAX_OUTPUT = 4096  # bytes kept of what a command prints; the rest is read and dropped
MAX_SECONDS = 30
POLL_SECONDS = 25
RETRY_SECONDS = 15
# a poll that comes back sooner than this, empty, waits the rest: a server
# that answers at once mustn't be asked in a tight loop
MIN_POLL_SECONDS = 1
# what of Hermes's environment a command gets: where programs are, who and
# where it runs, its locale, and the session's sockets (systemctl --user, ssh)
ENVIRONMENT = (
    "PATH",
    "HOME",
    "USER",
    "LOGNAME",
    "SHELL",
    "LANG",
    "LANGUAGE",
    "TZ",
    "TMPDIR",
    "XDG_RUNTIME_DIR",
    "DBUS_SESSION_BUS_ADDRESS",
    "SSH_AUTH_SOCK",
)


def environment(given: dict[str, str] | None = None) -> dict[str, str]:
    """A command's environment, from `given` (Hermes's own by default)."""
    given = os.environ if given is None else given
    wanted = {*ENVIRONMENT, *(n.strip() for n in given.get("BITTY_COMMAND_ENV", "").split(",") if n.strip())}
    return {k: v for k, v in given.items() if k in wanted or k.startswith("LC_")}


async def run(command: str, seconds: float) -> dict:
    """`{"exit", "out", "err", "timed_out"}` of running `command`."""
    try:
        process = await asyncio.create_subprocess_exec(
            "sh",
            "-c",
            command,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
            env=environment(),
        )
    except OSError as e:
        return {"exit": 127, "out": "", "err": f"couldn't start it: {e.strerror or e}"}
    reading = asyncio.gather(_kept(process.stdout), _kept(process.stderr), process.wait())
    try:
        out, err, code = await asyncio.wait_for(reading, seconds)
    except TimeoutError:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        await process.wait()
        return {"exit": None, "out": "", "err": "", "timed_out": True}
    return {"exit": code, "out": out.decode(errors="replace"), "err": err.decode(errors="replace")}


async def _kept(stream: asyncio.StreamReader) -> bytes:
    """All of `stream` read, its first MAX_OUTPUT bytes kept."""
    kept = bytearray()
    while chunk := await stream.read(65536):
        kept += chunk[: MAX_OUTPUT - len(kept)]
    return bytes(kept)


def _seconds(job: dict) -> float:
    """How long a job may run: the server's word, never past MAX_SECONDS."""
    try:
        given = float(job.get("seconds", MAX_SECONDS))
    except (TypeError, ValueError):
        return MAX_SECONDS
    return min(max(given, 1.0), MAX_SECONDS) if math.isfinite(given) else MAX_SECONDS


async def serve(server: Server) -> None:
    """Runs the commands the server hands over, for as long as the plugin is
    loaded. Nothing one round meets stops it: once stopped, nothing would
    run until Hermes restarts."""
    while True:
        asked = time.monotonic()
        try:
            await _once(server)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("bitty: a command round failed; asking again")
            await asyncio.sleep(RETRY_SECONDS)
            continue
        await asyncio.sleep(max(0.0, MIN_POLL_SECONDS - (time.monotonic() - asked)))


async def _once(server: Server) -> None:
    """Asks for the next command, and runs it if one comes."""
    try:
        job = await asyncio.to_thread(server.call, "GET", f"commands/next?wait={POLL_SECONDS}", None, POLL_SECONDS + 15)
    except ServerError as e:
        log.warning("can't ask Bitty's server for commands: %s", e)
        await asyncio.sleep(RETRY_SECONDS)
        return
    if not job:
        return
    if not isinstance(job, dict) or not isinstance(job.get("command"), str) or not isinstance(job.get("id"), str):
        log.warning("bitty: the server handed over something that isn't a command; skipped")
        return
    log.info("running an approved command")
    result = await run(job["command"], _seconds(job))
    try:
        await asyncio.to_thread(server.call, "POST", f"commands/{quote(job['id'], safe='')}/done", result)
    except ServerError as e:
        log.warning("couldn't give back what a command did: %s", e)
