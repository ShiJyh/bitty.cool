"""bitty-server doctor: what this Bitty has set up, and whether each part
answers. A connection that isn't set up is fine (it's optional); one that's
set up and fails is not, and makes the exit status 1."""

import asyncio
import os
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import aiohttp
import psycopg

from bitty_server import db, openclaw, push
from bitty_server.config import Config
from bitty_server.watches import Watches

OK, OFF, BAD = "ok  ", "--  ", "FAIL"


def main(config: Config) -> int:
    return asyncio.run(_check(config))


async def _check(config: Config) -> int:
    failed = 0

    def say(mark: str, what: str, detail: str = "") -> None:
        nonlocal failed
        failed += mark == BAD
        print(f"{mark} {what}{': ' + detail if detail else ''}")

    # the server itself
    try:
        config.state_dir.mkdir(parents=True, exist_ok=True)
        probe = config.state_dir / ".doctor"
        probe.write_text("")
        probe.unlink()
        say(OK, "state folder", str(config.state_dir))
    except OSError as e:
        say(BAD, "state folder", f"{config.state_dir} isn't writable ({e.strerror})")
    if not config.public_url:
        say(BAD, "public address", "set BITTY_PUBLIC_URL (https://…): the watch pairs with it")
    elif not config.public_url.startswith("https://"):
        say(BAD, "public address", "the watch and the console's login need HTTPS")
    else:
        say(OK, "public address", config.public_url)
    say(*_zone(os.environ.get("TZ", "")))
    _file(say, "console password", config.console_password_file, "run `bitty-server password`")

    # what it keeps
    if config.database_url_file is None:
        say(OFF, "database", "not set up: no listening all day, voices or days")
    else:
        try:
            dsn = db.url(config.database_url_file)
            version = await asyncio.to_thread(db.migrate, dsn)
            say(OK, "database", f"schema {version}")
        except (OSError, psycopg.Error) as e:
            say(BAD, "database", type(e).__name__ + (f" ({e})" if isinstance(e, OSError) else ""))

    # push
    key_file = config.state_dir / "push_key.pem"
    if not key_file.exists():
        say(OK, "push key", "made at first start")
    else:
        try:
            push.Key(key_file)
            say(OK, "push key", str(key_file))
        except (OSError, ValueError) as e:
            say(BAD, "push key", str(e))
    _registrations(say, config)

    # the connections
    try:
        which = config.which_assistant
        say(OK if which else OFF, "assistant", which or "none: the watch runs only its commands")
    except ValueError as e:
        say(BAD, "assistant", str(e))
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8)) as http:
        await _answers(say, http, "Hermes", config.hermes_url, config.hermes_key_file, "/health")
        await _openclaw(say, http, config)
        await _answers(
            say, http, "worker", config.worker_url, config.worker_token_file, "/v1/night"
        )
        await _answers(
            say,
            http,
            "Home Assistant",
            config.home_assistant_url,
            config.home_assistant_token_file,
            "/api/",
        )
        if config.openchamber_urls and config.openchamber_token_file:
            await _answers(
                say,
                http,
                "OpenChamber",
                config.openchamber_urls[0],
                config.openchamber_token_file,
                "/api/sessions/status",
            )
        else:
            say(OFF, "OpenChamber", "not connected")
    if config.machines_file is not None:
        _file(say, "machines", config.machines_file, "")
    print("\n" + ("All set up parts answer." if not failed else f"{failed} to fix."))
    return 1 if failed else 0


def _registrations(say, config: Config) -> None:
    """Which watches are registered for pushes, and what stops the others."""
    allowed = push.allowed_hosts(config.push_hosts)
    try:
        found = Watches(config.state_dir / "watches.json").push_summary(
            lambda sub: push.on_allowed_host(sub, allowed)
        )
    except (OSError, ValueError) as e:
        say(BAD, "pushes", f"can't read the paired watches ({e})")
        return
    hosts = ", ".join(sorted(allowed))
    if found["update"]:
        say(BAD, "pushes", f"{found['update']} watch(es) run an app older than Web Push: update it")
    if found["refused"]:
        say(
            BAD,
            "pushes",
            f"{found['refused']} watch(es)' push service refused this server's key: "
            "open Bitty on each to register again",
        )
    if found["blocked"]:
        say(
            BAD,
            "pushes",
            f"{found['blocked']} watch(es) registered on a push service not in "
            "BITTY_PUSH_HOSTS: add its host there, or they get no messages",
        )
    if found["update"] or found["refused"] or found["blocked"]:
        return
    if not found["watches"]:
        say(OFF, "pushes", f"no watch paired yet (sending through {hosts})")
    elif not found["registered"]:
        say(OFF, "pushes", "no watch has registered yet: open Bitty on it")
    else:
        say(OK, "pushes", f"{found['registered']} of {found['watches']} watch(es), through {hosts}")


def _zone(zone: str) -> tuple[str, str, str]:
    """Whether TZ names a time zone this machine knows: a misspelt one
    isn't an error anywhere else, the clock just quietly reads UTC."""
    if not zone:
        return BAD, "time zone", "set TZ (like Europe/Berlin): the days and the night follow it"
    try:
        ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError):
        return BAD, "time zone", f"{zone} isn't a time zone (like Europe/Berlin) known here"
    return OK, "time zone", zone


def _file(say, what: str, path: Path | None, fix: str) -> None:
    if path is not None and path.exists():
        say(OK, what, str(path))
    else:
        say(BAD, what, fix or f"no file at {path}")


async def _answers(
    say, http, what: str, url: str | None, token_file: Path | None, path: str
) -> None:
    if not url or token_file is None:
        say(OFF, what, "not connected")
        return
    try:
        token = token_file.read_text().strip()
        async with http.get(
            url.rstrip("/") + path, headers={"Authorization": f"Bearer {token}"}
        ) as answer:
            if answer.status in (401, 403):
                say(BAD, what, f"{url} refuses the token in {token_file}")
            elif answer.status >= 400:
                say(BAD, what, f"{url} answered {answer.status}")
            else:
                say(OK, what, url)
    except (aiohttp.ClientError, TimeoutError) as e:
        say(BAD, what, f"{url} doesn't answer ({type(e).__name__})")
    except OSError as e:
        say(BAD, what, f"can't read {token_file} ({e.strerror})")


async def _openclaw(say, http, config: Config) -> None:
    """Whether OpenClaw's gateway answers, speaks protocol 4, knows this
    server as a paired device, and granted what the watch needs."""
    if not config.openclaw_url:
        say(OFF, "OpenClaw", "not connected")
        return
    identity = openclaw.Identity(config.state_dir)
    token = identity.token()
    if token is None:
        say(BAD, "OpenClaw", "not paired: run `bitty-server openclaw-pair`")
        return
    try:
        ws, hello = await openclaw.handshake(http, config.openclaw_url, identity, token, "doctor")
    except openclaw.Refused as e:
        say(BAD, "OpenClaw", f"refused this server ({e.code}): run `bitty-server openclaw-pair`")
        return
    except openclaw.Unreachable as e:
        say(BAD, "OpenClaw", f"{config.openclaw_url}: {e}")
        return
    await ws.close()
    granted = set((hello.get("auth") or {}).get("scopes") or [])
    missing = sorted(set(openclaw.SCOPES) - granted)
    version = (hello.get("server") or {}).get("version", "")
    if hello.get("protocol") != openclaw.PROTOCOL:
        say(BAD, "OpenClaw", f"speaks protocol {hello.get('protocol')}, not {openclaw.PROTOCOL}")
    elif missing:
        say(BAD, "OpenClaw", f"paired without {', '.join(missing)}: pair again and approve them")
    else:
        say(OK, "OpenClaw", f"{config.openclaw_url}, {version}, paired")
        # what Bitty can't check with its scopes: OpenClaw's own approval policy
        print(
            "     the watch answers approvals once or deny; for OpenClaw to ask before every "
            "command and never offer allow-always anywhere: "
            "`openclaw exec-policy set --host gateway --security allowlist --ask always`"
        )
