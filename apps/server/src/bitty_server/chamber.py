"""OpenChamber, answered from the wrist.

OpenChamber runs the user's coding agents on their computer. The agents wait
on the user for questions, tool approvals, choice pages (pages.py) and
workflow approvals, and some finish while the user is away. This reads OpenChamber's waiting list
(`GET /api/sessions/status`, every few seconds, with a client token of its
own), keeps each waiting thing as a numbered item, tells the watch, and
takes the user's answer back to the route OpenChamber's own window uses.

It never subscribes to OpenChamber's notification stream: OpenChamber skips
the phone's pushes while any window listens there.

A secret card (OpenChamber's secret.run and secret.request) is an item too:
the whole command and why, run with one tap when every secret it needs is
already saved in OpenChamber, and a masked field for each one that isn't.
Typed secrets are never logged here and never sent over the LAN's plain HTTP:
they reach OpenChamber over SSH to the laptop (`OpenChamber.post_privately`),
or not at all."""

import asyncio
import json
import logging
import secrets
import shlex
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from urllib.parse import quote, urlparse

import aiohttp

from bitty_server import pages
from bitty_server.board import Board, Gone, Refused, public

__all__ = ["Chamber", "Gone", "Offline", "OpenChamber", "Refused", "Unknown"]

log = logging.getLogger("bitty-server.chamber")

POLL_SECONDS = 3
WORKFLOW_EVERY = 10  # polls; workflows are listed per folder, so less often
RECENT_MS = 24 * 3600 * 1000
MAX_TEXT = 600
# a secret card's command is shown whole; one longer than this is answered on the laptop
MAX_COMMAND = 1500
FINISHED_KEPT_MS = 12 * 3600 * 1000
# whether the laptop's screen is locked: the user is away from it
LOCKED = (
    "for s in $(loginctl list-sessions --no-legend | awk '$4==\"seat0\"{print $1}'); "
    'do loginctl show-session "$s" -p LockedHint --value; done'
)
# run on the laptop over SSH: posts what it reads on stdin to OpenChamber there,
# so a typed secret never crosses the LAN as plain HTTP, nor sits in argv
RELAY = """
import json, sys, urllib.error, urllib.request
given = json.load(sys.stdin)
request = urllib.request.Request(
    given["url"], data=json.dumps(given["body"]).encode(), method="POST",
    headers={"Authorization": "Bearer " + given["token"], "Content-Type": "application/json"})
try:
    with urllib.request.urlopen(request, timeout=15) as response:
        status, text = response.status, response.read().decode()
except urllib.error.HTTPError as e:
    status, text = e.code, e.read().decode()
print(json.dumps({"status": status, "text": text}))
"""
ACTION_LABELS = {
    "send": "Send",
    "once": "Allow",
    "reject": "Deny",
    "approve": "Approve",
    "run": "Run",
    "decline": "Decline",
    "reply": "Reply",
    "dismiss": "Dismiss",
}


class Offline(Exception):
    """OpenChamber can't be reached (the laptop is asleep or away)."""


class Unknown(Offline):
    """A write whose answer was lost: OpenChamber may or may not have taken it."""


class OpenChamber:
    """OpenChamber's HTTP API, at the first of its addresses that answers
    (the home network's name, then the laptop's VPN address)."""

    def __init__(self, urls: list[str], token_file: Path, laptop_ssh: str | None = None):
        self.urls = [u.rstrip("/") for u in urls]
        self._token_file = token_file
        self._good = 0
        self._laptop_ssh = laptop_ssh

    async def post_privately(self, path: str, body: dict):
        """POSTs over SSH to the laptop, at each of its addresses (the host key
        pinned for the first serves the others), to OpenChamber on its loopback.
        For what must not cross the LAN as plain HTTP: typed secrets. Without
        SSH, only over OpenChamber's HTTPS addresses, if it has any."""
        if not self._laptop_ssh:
            secure = [u for u in self.urls if u.startswith("https://")]
            if not secure:
                raise Refused(
                    "typed secrets need OpenChamber over HTTPS or SSH: answer it on the laptop"
                )
            async with aiohttp.ClientSession() as http:
                return await OpenChamber(secure, self._token_file).call(http, "POST", path, body)
        user, _, pinned = self._laptop_ssh.rpartition("@")
        hosts = [pinned] + [
            h for h in (urlparse(u).hostname for u in self.urls) if h and h != pinned
        ]
        port = urlparse(self.urls[0]).port or 80
        payload = json.dumps(
            {
                "url": f"http://127.0.0.1:{port}{path}",
                "token": self._token_file.read_text().strip(),
                "body": body,
            }
        ).encode()
        for host in hosts:
            alias = [] if host == pinned else ["-o", f"HostKeyAlias={pinned}"]
            target = [*alias, f"{user}@{host}" if user else host]
            # only a way in proven first is used, once: a relay cut off after
            # it started may have been taken, and is never sent again
            try:
                reached, _ = await _ssh(target, "true", b"", 10)
            except TimeoutError:
                continue
            if reached != 0:
                continue
            try:
                code, out = await _ssh(target, "python3 -c " + shlex.quote(RELAY), payload, 30)
                answered = json.loads(out) if code == 0 else None
            except (TimeoutError, ValueError):
                answered = None
            if not answered:
                raise Unknown("OpenChamber may or may not have taken it; look on the laptop")
            if answered["status"] == 404:
                raise Gone(_error(answered["text"]) or "not found")
            if answered["status"] >= 400:
                raise RuntimeError(
                    f"OpenChamber answered {answered['status']}: {_error(answered['text'])}"
                )
            return json.loads(answered["text"]) if answered["text"] else None
        raise Offline("the laptop can't be reached over SSH: answer it on the laptop")

    async def call(
        self, http: aiohttp.ClientSession, method: str, path: str, body=None, timeout: float = 15
    ):
        token = self._token_file.read_text().strip()
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        order = self.urls[self._good :] + self.urls[: self._good]
        for url in order:
            try:
                async with http.request(
                    method,
                    url + path,
                    json=body,
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=timeout, connect=4),
                ) as response:
                    text = await response.text()
                    self._good = self.urls.index(url)
                    if response.status == 404:
                        raise Gone(_error(text) or "not found")
                    if response.status >= 400:
                        raise RuntimeError(
                            f"OpenChamber answered {response.status}: {_error(text)}"
                        )
                    return json.loads(text) if text else None
            except (aiohttp.ClientConnectorError, aiohttp.ConnectionTimeoutError):
                continue  # never reached it: the next address is safe to try
            except (aiohttp.ClientConnectionError, aiohttp.ClientPayloadError, TimeoutError):
                if method == "GET":
                    continue
                # sent, but no answer: sending it again could do it twice
                raise Unknown(
                    "OpenChamber may or may not have taken it; look on the laptop"
                ) from None
        raise Offline("OpenChamber can't be reached")


async def _ssh(target: list[str], command: str, stdin: bytes, seconds: float) -> tuple[int, bytes]:
    """Runs `command` over SSH with `stdin`: its exit code and output. A run
    that outlasts `seconds` is killed and raises TimeoutError."""
    process = await asyncio.create_subprocess_exec(
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=5",
        # only the host key install.sh had the user compare is trusted
        "-o",
        "UpdateHostKeys=no",
        *target,
        command,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        out, _ = await asyncio.wait_for(process.communicate(stdin), seconds)
    except TimeoutError:
        process.kill()
        raise
    return process.returncode, out


def _error(text: str) -> str:
    try:
        return str(json.loads(text).get("error", ""))[:200]
    except (ValueError, AttributeError):
        return text[:200]


async def laptop_locked(destination: str) -> bool:
    """True when the laptop's screen is locked, or SSH can't reach it."""
    process = await asyncio.create_subprocess_exec(
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=5",
        # only the host key install.sh had the user compare is trusted
        "-o",
        "UpdateHostKeys=no",
        destination,
        LOCKED,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        out, _ = await asyncio.wait_for(process.communicate(), 15)
    except TimeoutError:
        process.kill()
        return True
    return process.returncode != 0 or "yes" in out.decode().split()


def _clip(text: str, limit: int = MAX_TEXT) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _form_fields(form: dict) -> list[dict]:
    """An OpenCode form's fields, the way the watch shows them."""
    fields = []
    for field in form.get("fields", []):
        if field.get("hidden"):
            continue
        kind = field.get("type")
        label = field.get("description") or field.get("title") or field.get("key")
        base = {
            "key": field["key"],
            "label": _clip(label, 300),
            "required": bool(field.get("required")),
        }
        if kind == "string" and field.get("options"):
            options = [
                {"value": o["value"], "label": o["label"]}
                | (
                    {"description": o["description"]}
                    if o.get("description") not in (None, o["label"])
                    else {}
                )
                for o in field["options"]
            ]
            fields.append(
                base | {"type": "choice", "options": options, "custom": bool(field.get("custom"))}
            )
        elif kind == "string":
            fields.append(base | {"type": "text", "options": [], "custom": True})
        elif kind == "multiselect":
            options = [{"value": o["value"], "label": o["label"]} for o in field.get("options", [])]
            fields.append(
                base | {"type": "multi", "options": options, "custom": bool(field.get("custom"))}
            )
        elif kind == "boolean":
            yes_no = [{"value": "yes", "label": "Yes"}, {"value": "no", "label": "No"}]
            fields.append(
                base | {"type": "choice", "options": yes_no, "custom": False, "boolean": True}
            )
        elif kind in ("number", "integer"):
            fields.append(
                base
                | {"type": "number", "options": [], "custom": True, "integer": kind == "integer"}
            )
    return fields


def _visible(text: str, keep: str = " ") -> str:
    """Control characters written out (\\n, \\x1b), so nothing in a command hides."""
    return "".join(c if c.isprintable() or c in keep else repr(c)[1:-1] for c in text)


def _secret_field(key: str, label: str, placeholder=None) -> dict:
    """A secret to type: on the watch only, masked."""
    return {
        "key": key,
        "label": str(label),
        "type": "secret",
        "options": [],
        "custom": False,
        "required": True,
        "placeholder": str(placeholder or ""),
    }


def _form_answer(item: dict, values: dict) -> dict:
    answer = {}
    for field in item["fields"]:
        value = values.get(field["key"])
        if value in (None, "", []):
            if field["required"]:
                raise Refused(f"{field['label']} needs an answer")
            continue
        if field.get("boolean"):
            value = value in (True, "yes", "Yes", "true")
        elif field["type"] == "number":
            try:
                value = int(value) if field.get("integer") else float(value)
            except (TypeError, ValueError):
                raise Refused(f"{field['label']} needs a number") from None
        elif field["type"] == "multi":
            value = [str(v) for v in (value if isinstance(value, list) else [value])]
        else:
            value = str(value)
        answer[field["key"]] = value
    return answer


def _last_words(messages: list[dict]) -> str:
    """The text of the newest assistant message (messages come newest first)."""
    for message in messages:
        if message.get("type") != "assistant":
            continue
        text = "\n".join(
            part.get("text", "")
            for part in message.get("content", [])
            if part.get("type") == "text"
        )
        if text.strip():
            return text
    return ""


class Chamber:
    """What OpenChamber waits on the user for, numbered, and how to answer it.

    Its items are numbered on a board (board.py) shared with the other
    sources; on its own, it has a board of its own, which tells
    `on_change(item_or_None)` of each new item (to tell the watch) and of
    items that went (None, to clear what the watch shows)."""

    def __init__(
        self,
        client: OpenChamber,
        away: Callable[[], Awaitable[bool]],
        on_change: Callable[[dict | None], Awaitable[None]] | None = None,
    ):
        self.client = client
        self._away = away
        self.items: dict[str, dict] = {}
        self.reachable: bool | None = None
        Board(on_change).join(self)
        self._statuses: dict[str, str] = {}
        self._sessions: dict[str, dict] = {}
        self._polls = 0
        self._lock = asyncio.Lock()
        self._answering: set[str] = set()
        # sessions whose "waiting on the laptop" the user dismissed: not told again
        # until they stop waiting
        self._dismissed: set[str] = set()
        # items that couldn't be read, told of once while they wait
        self._unreadable: set[str] = set()

    # --- what's waiting -------------------------------------------------

    def listed(self) -> list[dict]:
        """OpenChamber's items alone (the board lists every source's)."""
        return sorted((public(i) for i in self.items.values()), key=lambda i: i["id"])

    async def _add(self, key: str, item: dict) -> bool:
        """Numbers and keeps the item, and tells the watch; False when all 99
        numbers are taken (it's tried again next poll)."""
        number = self.board.number()
        if number is None:
            # all 99 taken: the oldest finished notice makes room, or this
            # waits for the next poll
            done = sorted(
                (i for k, i in self.items.items() if k.startswith("done:")), key=lambda i: i["at"]
            )
            if done:
                await self._drop([done[0]["_key"]])
                number = self.board.number()
        if number is None:
            log.warning("99 things wait on the user already; another waits its turn")
            return False
        # the number is what the user sees and says; the ref is what an answer must
        # carry, so an old card never answers a newer item given the same number
        item = {
            "id": number,
            "ref": secrets.token_hex(4),
            "at": int(time.time() * 1000),
            "harness": "OpenChamber",
            "computer": None,
        } | item
        item["_key"] = key
        self.items[key] = item
        await self._tell(item)
        return True

    async def _drop(self, keys) -> None:
        dropped = [self.items.pop(k) for k in list(keys) if k in self.items]
        if dropped:
            await self._tell(None)

    async def _tell(self, item: dict | None) -> None:
        await self.board.tell(item)

    # --- reading OpenChamber ---------------------------------------------

    async def run(self, http: aiohttp.ClientSession) -> None:
        while True:
            try:
                await self.poll(http)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 (one bad poll mustn't end the loop)
                log.warning("reading OpenChamber failed: %s", e)
            await asyncio.sleep(POLL_SECONDS)

    async def poll(self, http: aiohttp.ClientSession) -> None:
        async with self._lock:
            try:
                status = await self.client.call(http, "GET", "/api/sessions/status")
            except Offline:
                if self.reachable is not False:
                    log.info("OpenChamber is out of reach")
                self.reachable = False
                return
            if self.reachable is False:
                log.info("OpenChamber is back")
            self.reachable = True
            self._polls += 1
            sessions = status.get("sessions") or {}
            pending = status.get("pending") or {}
            # what no longer waits goes first, so its number is free for what's new
            still = {
                f"{kind}:{entry['id']}"
                for waits in pending.values()
                for kind, entries in (
                    ("permission", waits.get("permissions")),
                    ("form", waits.get("forms")),
                )
                for entry in entries or []
            }
            still |= {
                f"page:{session_id}:{page['id']}"
                for session_id, waits in pending.items()
                for page in waits.get("pages") or []
            }
            still |= {
                f"waiting:{session_id}"
                for session_id, state in sessions.items()
                if state.get("status") == "waiting" and not pending.get(session_id)
            }
            await self._drop(
                k
                for k in list(self.items)
                if k.split(":")[0] in ("permission", "form", "page", "waiting") and k not in still
            )
            waiting_keys = set()
            for session_id, waits in pending.items():
                for request in waits.get("permissions") or []:
                    key = f"permission:{request['id']}"
                    waiting_keys.add(key)
                    if key not in self.items:
                        await self._try_add(key, self._permission(http, request))
                for form in waits.get("forms") or []:
                    key = f"form:{form['id']}"
                    waiting_keys.add(key)
                    if key not in self.items:
                        await self._try_add(key, self._form(http, form))
                for page in waits.get("pages") or []:
                    key = f"page:{session_id}:{page['id']}"
                    waiting_keys.add(key)
                    if key not in self.items:
                        await self._try_add(key, self._page(http, session_id, page))
            # what OpenChamber no longer lists isn't remembered either
            for gone in set(self._statuses) - set(sessions):
                del self._statuses[gone]
            for gone in set(self._sessions) - set(sessions):
                del self._sessions[gone]
            self._dismissed &= set(sessions)
            for session_id, state in sessions.items():
                kind = state.get("status")
                was = self._statuses.get(session_id)
                if kind != "waiting":
                    self._dismissed.discard(session_id)
                if (
                    kind == "waiting"
                    and not pending.get(session_id)
                    and session_id not in self._dismissed
                ):
                    key = f"waiting:{session_id}"
                    waiting_keys.add(key)
                    if key not in self.items:
                        await self._try_add(key, self._waiting(http, session_id))
                if kind == "busy":
                    await self._drop(k for k in self.items if k == f"done:{session_id}")
                finishing = was in ("busy", "waiting") and kind == "idle"
                try:
                    if finishing and not await self._finished(http, session_id):
                        continue  # no room for its notice yet: seen as finishing next poll
                except Offline:
                    raise
                except Exception as e:  # noqa: BLE001 (its notice, never the rest)
                    # tried again next poll, as still finishing
                    if f"done:{session_id}" not in self._unreadable:
                        log.warning("a finished session couldn't be read: %s", type(e).__name__)
                    self._unreadable.add(f"done:{session_id}")
                    continue
                self._unreadable.discard(f"done:{session_id}")
                # only once handled: a failed read is tried again next poll
                self._statuses[session_id] = kind
            if self._polls % WORKFLOW_EVERY == 1:
                waiting_keys |= await self._workflows(http, sessions)
            else:
                waiting_keys |= {k for k in self.items if k.startswith("workflow:")}
            now = int(time.time() * 1000)
            stale = [
                k
                for k, item in self.items.items()
                if (not k.startswith("done:") and k not in waiting_keys)
                or (k.startswith("done:") and now - item["at"] > FINISHED_KEPT_MS)
            ]
            await self._drop(stale)
            self._unreadable &= waiting_keys | {f"done:{s}" for s in sessions}

    async def _try_add(self, key: str, making: Awaitable[dict]) -> None:
        """Adds the item `making` reads; one that can't be read (a session
        deleted meanwhile, a page this can't parse) is tried again next poll,
        and never keeps the rest from the watch."""
        try:
            await self._add(key, await making)
            self._unreadable.discard(key)
        except Offline:
            raise
        except Exception as e:  # noqa: BLE001 (one item, not the poll)
            if key not in self._unreadable:
                log.warning("an item in OpenChamber couldn't be read: %s", type(e).__name__)
            self._unreadable.add(key)

    async def _session(self, http, session_id: str) -> dict:
        if session_id not in self._sessions:
            info = (await self.client.call(http, "GET", f"/api/session/{session_id}"))["data"]
            location = info.get("location") or {}
            directory = location.get("directory") if isinstance(location, dict) else None
            self._sessions[session_id] = {
                "id": session_id,
                "title": info.get("title") or "A session",
                "directory": directory,
                "project": _project(directory),
                "child": bool(info.get("parentID")),
            }
        return self._sessions[session_id]

    def _about(self, session: dict) -> dict:
        return {"id": session["id"], "title": session["title"], "project": session["project"]}

    async def _permission(self, http, request: dict) -> dict:
        session = await self._session(http, request["sessionID"])
        resources = "\n".join(request.get("resources") or [])
        return {
            "kind": "permission",
            "session": self._about(session),
            "title": f"Allow {request.get('action', 'this')}?",
            "text": _clip(request.get("message") or resources),
            "fields": [],
            "actions": self._actions("once", "reject"),
            "_session": request["sessionID"],
            "_request": request["id"],
        }

    async def _form(self, http, form: dict) -> dict:
        session = await self._session(http, form["sessionID"])
        fields = _form_fields(form)
        links = [f.get("url") for f in form.get("fields", []) if f.get("type") == "external"]
        return {
            "kind": "question",
            "session": self._about(session),
            "title": form.get("title") or "A question",
            "text": _clip("\n".join(filter(None, links))),
            "fields": fields,
            "actions": self._actions("send"),
            "_session": form["sessionID"],
            "_form": form["id"],
        }

    async def _page(self, http, session_id: str, page: dict) -> dict:
        session = await self._session(http, session_id)
        call = await self._call_input(http, session_id, page["id"])
        if call.get("action") in ("secret.run", "secret.request"):
            return await self._secret(http, session, page["id"], call)
        params = call.get("parameters") if isinstance(call.get("parameters"), dict) else {}
        read = {"text": "", "fields": [], "buttons": []}
        source = params.get("ui")
        if isinstance(source, str):
            try:
                read = pages.read(source)
            except pages.Unreadable as e:
                log.info("a page couldn't be read here (%s); it's answered on the laptop", e)
                source = None
        drawable = isinstance(source, str)
        buttons = read["buttons"] if drawable else []
        actions = (
            [{"id": f"button:{n}", "label": b["label"]} for n, b in enumerate(buttons)]
            if buttons
            else (self._actions("send") if drawable else [])
        )
        return {
            "kind": "page",
            "session": self._about(session),
            "title": page.get("title") or params.get("title") or "A page",
            "text": read["text"] if drawable else "This page needs the laptop to answer.",
            "fields": read["fields"],
            "actions": actions + self._actions("decline"),
            "_session": session_id,
            "_call": page["id"],
            "_page": read,
            "_buttons": buttons,
        }

    async def _call_input(self, http, session_id: str, call_id: str) -> dict:
        """The input of the tool call that waits: its action and parameters."""
        messages = (
            await self.client.call(http, "GET", f"/api/session/{session_id}/message?limit=20")
        )["data"]
        for message in messages:
            for part in message.get("content") or []:
                if part.get("type") == "tool" and part.get("id") == call_id:
                    given = (part.get("state") or {}).get("input") or {}
                    return given if isinstance(given, dict) else {}
        return {}

    async def _secret(self, http, session: dict, call_id: str, call: dict) -> dict:
        params = call.get("parameters") if isinstance(call.get("parameters"), dict) else {}
        about = {
            "kind": "secret",
            "session": self._about(session),
            "_session": session["id"],
            "_call": call_id,
        }
        if call["action"] == "secret.request":
            label = str(params.get("label") or "A secret")
            field = _secret_field("value", label, params.get("placeholder"))
            return about | {
                "title": label,
                "text": _clip(str(params.get("reason") or "")),
                "fields": [field],
                "actions": self._actions("send", "decline"),
            }
        card = await self.client.call(
            http,
            "GET",
            f"/api/openchamber/secret/fields?sessionId={_q(session['id'])}&callId={_q(call_id)}",
        )
        saved = list(card.get("saved") or [])
        inputs = {i.get("env"): i for i in params.get("inputs") or [] if isinstance(i, dict)}
        missing = [env for env in card.get("fields") or [] if env not in saved]
        program = str(params.get("program") or "the command")
        command = _visible(shlex.join([program, *map(str, params.get("args") or [])]))
        if len(command) > MAX_COMMAND:
            return about | {
                "title": f"Run {_visible(program.rsplit('/', 1)[-1])} with secrets?",
                "text": "The command is too long to show here: answer it on the laptop.",
                "fields": [],
                "actions": self._actions("decline"),
            }
        # the whole command and every secret it gets, then why, which alone may be cut
        text = [f"Runs: {command}"]
        if saved:
            text.append("Saved: " + ", ".join(map(_visible, saved)))
        reused = list(card.get("reused") or [])
        if reused:
            text.append("Remembered: " + ", ".join(map(_visible, reused)))
        text.append(_clip(_visible(str(params.get("reason") or ""), keep=" \n")))
        return about | {
            "title": f"Run {_visible(program.rsplit('/', 1)[-1])} with secrets?",
            "text": "\n".join(filter(None, text)),
            "fields": [
                _secret_field(
                    env,
                    (inputs.get(env) or {}).get("label") or env,
                    (inputs.get(env) or {}).get("placeholder"),
                )
                for env in missing
            ],
            "actions": self._actions("run", "decline"),
            "_saved": saved,
        }

    async def _waiting(self, http, session_id: str) -> dict:
        session = await self._session(http, session_id)
        return {
            "kind": "waiting",
            "session": self._about(session),
            "title": "Waiting for you on the laptop",
            "text": "Something only the laptop can answer.",
            "fields": [],
            "actions": self._actions("dismiss"),
            "_session": session_id,
        }

    async def _finished(self, http, session_id: str) -> bool:
        """Tells of a session that finished, when that's worth telling; False
        only when its notice found no room."""
        session = await self._session(http, session_id)
        if session["child"]:
            return True
        info = (await self.client.call(http, "GET", f"/api/session/{session_id}"))["data"]
        outcome = info.get("outcome")
        if outcome not in ("succeeded", "failed"):
            return True  # interrupted: the user stopped it themselves
        if outcome == "succeeded" and not await self._away():
            return True
        messages = (
            await self.client.call(http, "GET", f"/api/session/{session_id}/message?limit=10")
        )["data"]
        key = f"done:{session_id}"
        await self._drop([key])
        return await self._add(
            key,
            {
                "kind": "finished" if outcome == "succeeded" else "failed",
                "session": self._about(session),
                "title": "Done" if outcome == "succeeded" else "Failed",
                "text": _clip(_last_words(messages)),
                "fields": [
                    {
                        "key": "reply",
                        "label": "Reply",
                        "type": "text",
                        "options": [],
                        "custom": True,
                        "required": False,
                    }
                ],
                "actions": self._actions("reply", "dismiss"),
                "_session": session_id,
            },
        )

    async def _workflows(self, http, sessions: dict) -> set[str]:
        now = int(time.time() * 1000)
        folders = set()
        for session_id, state in sessions.items():
            if now - (state.get("lastUpdateAt") or 0) < RECENT_MS:
                try:
                    folders.add((await self._session(http, session_id))["directory"])
                except Gone:
                    continue  # deleted, though the status list still has it
        keys = set()
        for folder in filter(None, folders):
            try:
                runs = (
                    await self.client.call(
                        http, "GET", f"/api/openchamber/workflows?directory={_q(folder)}"
                    )
                ).get("runs") or []
            except (Gone, RuntimeError, AttributeError) as e:
                # one folder's list, not every folder's
                log.warning("a folder's workflows couldn't be read: %s", type(e).__name__)
                continue
            for run in runs:
                if run.get("state") != "awaiting-approval":
                    continue
                run_id = run.get("runId") or run.get("id")
                key = f"workflow:{run_id}"
                keys.add(key)
                if key not in self.items:
                    await self._try_add(key, self._workflow(http, run, run_id))
        return keys

    async def _workflow(self, http, run: dict, run_id: str) -> dict:
        session_id = run.get("sessionId") or run.get("sessionID")
        session = await self._session(http, session_id) if session_id else None
        phases = ", ".join(map(str, run.get("phases") or []))
        return {
            "kind": "workflow",
            "session": self._about(session) if session else None,
            "title": f"Run the workflow {run.get('name') or ''}?".replace("  ", " "),
            "text": _clip(
                "\n".join(filter(None, [run.get("description"), phases and f"Phases: {phases}"]))
            ),
            "fields": [],
            "actions": self._actions("approve", "decline"),
            "_run": run_id,
        }

    @staticmethod
    def _actions(*ids: str) -> list[dict]:
        return [{"id": i, "label": ACTION_LABELS[i]} for i in ids]

    # --- answering -------------------------------------------------------

    async def answer(
        self, http, number: int, ref: str, action: str, values: dict | None = None
    ) -> str:
        """The user's answer to item `number`, which must still be the item `ref`
        (the card they answered); says what was done. Each item is answered once:
        a second answer meanwhile is Gone."""
        values = values or {}
        item = next((i for i in self.items.values() if i["id"] == number), None)
        if item is None or item["ref"] != ref or item["_key"] in self._answering:
            raise Gone("that isn't waiting any more")
        if action not in {a["id"] for a in item["actions"]}:
            raise Refused(f"#{number} can't be answered with {action}")
        self._answering.add(item["_key"])
        try:
            return await self._answer(http, item, action, values)
        finally:
            self._answering.discard(item["_key"])

    async def _answer(self, http, item: dict, action: str, values: dict) -> str:
        kind = item["kind"]
        if action == "dismiss":
            if kind == "waiting":
                self._dismissed.add(item["_session"])
            await self._drop([item["_key"]])
            return "dismissed"
        if kind == "permission":
            await self.client.call(
                http,
                "POST",
                f"/api/session/{item['_session']}/permission/{item['_request']}/reply",
                {"decision": action},
            )
        elif kind == "question":
            await self.client.call(
                http,
                "POST",
                f"/api/session/{item['_session']}/form/{item['_form']}/reply",
                {"answer": _form_answer(item, values)},
            )
        elif kind == "page":
            body = {"sessionId": item["_session"], "callId": item["_call"]}
            if action == "decline":
                body["declined"] = True
            else:
                button = (
                    item["_buttons"][int(action.split(":")[1])]
                    if action.startswith("button:")
                    else None
                )
                for field in item["fields"]:
                    if field["required"] and values.get(field["key"]) in (None, "", []):
                        raise Refused(f"{field['label']} needs an answer")
                body |= pages.answer(item["_page"], values, button)
            await self.client.call(http, "POST", "/api/openchamber/render/answer", body)
        elif kind == "secret":
            body = {"sessionId": item["_session"], "callId": item["_call"]}
            if action == "decline":
                body["declined"] = True
            else:
                typed = {f["key"]: values.get(f["key"]) for f in item["fields"]}
                if any(not isinstance(v, str) or not v.strip() for v in typed.values()):
                    raise Refused("type each secret first")
                if "_saved" in item:
                    body |= {"saved": item["_saved"], "values": typed}
                else:
                    body["value"] = typed["value"]
            if action != "decline" and item["fields"]:
                await self.client.post_privately("/api/openchamber/secret/answer", body)
            else:
                await self.client.call(http, "POST", "/api/openchamber/secret/answer", body)
        elif kind == "workflow":
            await self.client.call(
                http, "POST", f"/api/openchamber/workflows/{item['_run']}/{action}", {}
            )
        elif kind in ("finished", "failed") and action == "reply":
            text = str(values.get("reply") or "").strip()
            if not text:
                raise Refused("the reply is empty")
            await self.send(http, item["_session"], text)
        await self._drop([item["_key"]])
        return {
            "once": "allowed",
            "reject": "denied",
            "approve": "approved",
            "run": "approved",
            "decline": "declined",
            "reply": "sent",
        }.get(action, "answered")

    # --- sessions, for Hermes --------------------------------------------

    async def sessions(self, http, limit: int = 15) -> list[dict]:
        status = await self.client.call(http, "GET", "/api/sessions/status")
        listed = []
        ordered = sorted(
            (status.get("sessions") or {}).items(), key=lambda kv: -(kv[1].get("lastUpdateAt") or 0)
        )
        for session_id, state in ordered:
            session = await self._session(http, session_id)
            if session["child"]:
                continue
            listed.append(
                self._about(session)
                | {"status": state.get("status"), "updated": state.get("lastUpdateAt")}
            )
            if len(listed) >= limit:
                break
        return listed

    async def read(self, http, session_id: str) -> dict:
        session = await self._session(http, session_id)
        messages = (
            await self.client.call(http, "GET", f"/api/session/{session_id}/message?limit=10")
        )["data"]
        status = (
            (await self.client.call(http, "GET", "/api/sessions/status"))
            .get("sessions", {})
            .get(session_id, {})
        )
        return self._about(session) | {
            "status": status.get("status"),
            "last": _clip(_last_words(messages), 4000),
        }

    async def send(self, http, session_id: str, text: str) -> None:
        session = await self._session(http, session_id)
        await self.client.call(
            http,
            "POST",
            f"/api/openchamber/sessions/{session_id}/send",
            {"directory": session["directory"], "prompt": text},
        )

    async def projects(self, http) -> list[dict]:
        settings = await self.client.call(http, "GET", "/api/config/settings")
        return [
            {"name": p.get("label") or Path(p["path"]).name, "path": p["path"]}
            for p in settings.get("projects") or []
            if p.get("path")
        ]

    async def start(self, http, directory: str, text: str, title: str | None = None) -> dict:
        known = {p["path"] for p in await self.projects(http)}
        if directory not in known:
            raise Refused("that folder isn't one of OpenChamber's projects")
        created = await self.client.call(
            http,
            "POST",
            "/api/openchamber/sessions",
            {"directory": directory, "prompt": text} | ({"title": title} if title else {}),
        )
        return {
            "id": created.get("sessionId") or created.get("id"),
            "dispatched": created.get("promptDispatched"),
        }


def _project(directory: str | None) -> str:
    """The folder's name; OpenChamber's own chats live in dated folders."""
    if not directory:
        return ""
    return "chat" if "/openchamber/chats/" in directory else Path(directory).name


def _q(text: str) -> str:
    return quote(text, safe="")


def away_check(destination: str | None) -> Callable[[], Awaitable[bool]]:
    """Whether the user is away from the laptop: always, when no SSH destination
    is set up (every finished session is then told)."""

    async def away() -> bool:
        return True if destination is None else await laptop_locked(destination)

    return away
