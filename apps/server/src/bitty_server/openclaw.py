"""OpenClaw as the watch's assistant: its Gateway's WebSocket protocol (v4)
made into Bitty's run contract (assistant.py), so the watch talks to it as
it talks to Hermes.

Why the WebSocket and not OpenClaw's OpenAI-compatible HTTP endpoints: those
end the run when the client goes, have no run id to come back to, carry no
approvals, and take the gateway's owner token. Here Bitty's server is a
paired device with operator.read, .write and .approvals only, and the watch's
run goes on at home whatever its network does.

- One connection for everything, kept open (`Connection`), signed in with
  this server's device token (the state folder's `openclaw_device_token`,
  from `bitty-server openclaw-pair`) and its Ed25519 key
  (`openclaw_device.pem`), both 0600 and never logged.
- A run is the `agent` method in the watch's session; its `agent` events
  become `message.delta`, `message.interim` (the text before a tool),
  `run.completed` or `run.failed`/`run.cancelled`, each with an id, kept
  for the watch (`Run`) so a dropped stream picks up with `Last-Event-ID`
  and `GET /v1/runs/{id}` reads the outcome.
- Approvals that name a run this server started (by its `runId`) become
  `approval.request`; any other's, one that names no run included, are never
  shown and stay on OpenClaw's own screens. The watch answers once or
  deny; never always, nor "this session", which OpenClaw hasn't.
- When the connection drops, it's opened again and each run still going is
  caught up: `agent.wait` for one that ended meanwhile, `chat.history`'s
  `inFlightRun` for text that came meanwhile, `exec.approval.list` for
  approvals asked meanwhile. Events come again by their `seq`, never twice.

What was checked against a real gateway (OpenClaw 2026.12.14, protocol 4):
the device signature (v3 payload below), pairing, the event shapes and an
approval's `sessionKey` (`agent:<agent>:bitty-watch-…`) and `runId`.
"""

import asyncio
import base64
import hashlib
import json
import logging
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

import aiohttp
from aiohttp import web
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from bitty_server.assistant import MAX_RUNS
from bitty_server.files import write_private

log = logging.getLogger("bitty-server.openclaw")

PROTOCOL = 4
SCOPES = ["operator.read", "operator.write", "operator.approvals"]
# OpenClaw sends an exec approval only to clients that say they show them;
# with none connected, a command that needs one is denied at once
CAPS = ["tool-events", "exec-approvals"]
# a Bitty server is an operator's UI (the watch). Not the "backend" mode:
# on its own machine OpenClaw trusts that without pairing and gives no
# token to keep, so pairing would work differently there than elsewhere
CLIENT = {"id": "gateway-client", "mode": "ui", "platform": "linux", "displayName": "Bitty"}
# the watch's answers, as OpenClaw names them; never allow-always
DECISIONS = {"once": "allow-once", "deny": "deny"}
CHOICES = {decision: choice for choice, decision in DECISIONS.items()}
# what the approval is for, as the watch puts it: "I need your OK to …"
WAITING = "run a command"
# Only CALL_SECONDS follows OpenClaw's protocol (its docs/gateway/protocol/),
# and FRAME_BYTES is set above its default frame limit; the rest are Bitty's own.
# a finished run's events are kept this long for a watch that lost its
# stream (it tries again within a minute or so); its outcome as long as the
# run is one of the latest MAX_RUNS
KEEP_EVENTS_SECONDS = 15 * 60
# a run's events kept at most (a long answer is a few hundred deltas)
MAX_EVENTS = 5000
# the run stream's keepalive, as often as Hermes's own events stream sends
# one: the watch's read timeout is set for it
KEEPALIVE_SECONDS = 10
# a method's answer: OpenClaw's own deadline for connecting, and for a
# request still waiting to start (then UNAVAILABLE), is 30 s
CALL_SECONDS = 30
# the largest frame taken from the gateway; a larger one drops the line
# rather than being held. The protocol caps what the gateway takes
# (hello-ok.policy.maxPayload, 25 MiB by default, which an operator may
# raise), not what it sends; what this server reads is small (events, one
# message of history, the approvals waiting). So it's a bound on memory,
# with headroom on purpose above the default, not the protocol's number
FRAME_BYTES = 32 * 1024 * 1024
CONNECT_GRACE_SECONDS = 5
# reconnecting: the protocol asks for a backoff without saying which
RETRY_SECONDS = (1, 2, 5, 10, 30)
# a refused device token (revoked, say) is tried again this rarely
REFUSED_SECONDS = 300


class Refused(Exception):
    """OpenClaw answered no: `code` is its own (NOT_PAIRED, INVALID_REQUEST…)."""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


class Unreachable(Exception):
    """The gateway can't be reached, or the line dropped."""


# -- who this server is to OpenClaw -------------------------------------------------


class Identity:
    """This server's device: an Ed25519 key it makes once, and the token
    OpenClaw gives it when the owner approves it."""

    def __init__(self, state_dir: Path):
        self.key_file = state_dir / "openclaw_device.pem"
        self.token_file = state_dir / "openclaw_device_token"
        self._key: Ed25519PrivateKey | None = None

    @property
    def key(self) -> Ed25519PrivateKey:
        if self._key is None:
            if self.key_file.exists():
                self._key = serialization.load_pem_private_key(self.key_file.read_bytes(), None)
            else:
                self._key = Ed25519PrivateKey.generate()
                pem = self._key.private_bytes(
                    serialization.Encoding.PEM,
                    serialization.PrivateFormat.PKCS8,
                    serialization.NoEncryption(),
                )
                write_private(self.key_file, pem.decode())
        return self._key

    @property
    def public(self) -> bytes:
        return self.key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )

    @property
    def device_id(self) -> str:
        # OpenClaw's fingerprint of a device: the raw public key's SHA-256
        return hashlib.sha256(self.public).hexdigest()

    def token(self) -> str | None:
        try:
            return self.token_file.read_text().strip() or None
        except FileNotFoundError:
            return None

    def keep(self, token: str) -> None:
        write_private(self.token_file, token + "\n")

    def device(self, nonce: str, signed_at: int, token: str) -> dict:
        """The connect request's `device`: this key's signature over what
        OpenClaw checks (its v3 payload: device, client, role, scopes, time,
        the token sent, the challenge's nonce, platform and device family)."""
        payload = "|".join(
            [
                "v3",
                self.device_id,
                CLIENT["id"],
                CLIENT["mode"],
                "operator",
                ",".join(SCOPES),
                str(signed_at),
                token,
                nonce,
                CLIENT["platform"],
                "",
            ]
        )
        return {
            "id": self.device_id,
            "publicKey": _b64(self.public),
            "signature": _b64(self.key.sign(payload.encode())),
            "signedAt": signed_at,
            "nonce": nonce,
        }


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def ws_url(url: str) -> str:
    """The gateway's address as a WebSocket's: http(s):// works too."""
    url = url.rstrip("/")
    if url.startswith("http://"):
        return "ws://" + url.removeprefix("http://")
    if url.startswith("https://"):
        return "wss://" + url.removeprefix("https://")
    return url


async def handshake(
    http: aiohttp.ClientSession, url: str, identity: Identity, token: str, version: str
) -> tuple[aiohttp.ClientWebSocketResponse, dict]:
    """Opens a connection and signs in: the socket and OpenClaw's hello.
    Refused (with OpenClaw's code: NOT_PAIRED with a requestId to approve,
    say) or Unreachable otherwise; the socket is closed then."""
    try:
        ws = await http.ws_connect(ws_url(url), heartbeat=30, max_msg_size=FRAME_BYTES)
    except (aiohttp.ClientError, TimeoutError, OSError) as e:
        raise Unreachable(f"OpenClaw's gateway can't be reached ({type(e).__name__})") from None
    try:
        challenge = await _frame(ws, CALL_SECONDS)
        if challenge.get("event") != "connect.challenge":
            raise Unreachable("OpenClaw's gateway didn't start with a challenge")
        nonce, signed_at = challenge["payload"]["nonce"], challenge["payload"]["ts"]
        await ws.send_json(
            {
                "type": "req",
                "id": "connect",
                "method": "connect",
                "params": {
                    "minProtocol": PROTOCOL,
                    "maxProtocol": PROTOCOL,
                    "client": CLIENT | {"version": version},
                    "role": "operator",
                    "scopes": SCOPES,
                    "caps": CAPS,
                    "auth": {"token": token},
                    "device": identity.device(nonce, signed_at, token),
                },
            }
        )
        while True:
            frame = await _frame(ws, CALL_SECONDS)
            if frame.get("type") == "res" and frame.get("id") == "connect":
                break
        if not frame.get("ok"):
            error = frame.get("error") or {}
            details = error.get("details") if isinstance(error.get("details"), dict) else {}
            raise Refused(
                details.get("code") or error.get("code") or "REFUSED",
                error.get("message") or "OpenClaw refused this server",
                details,
            )
        return ws, frame["payload"]
    except BaseException:
        await ws.close()
        raise


async def _frame(ws: aiohttp.ClientWebSocketResponse, seconds: float) -> dict:
    try:
        message = await ws.receive(timeout=seconds)
    except TimeoutError:
        raise Unreachable("OpenClaw's gateway stopped answering") from None
    if message.type != aiohttp.WSMsgType.TEXT:
        raise Unreachable("OpenClaw's gateway closed the connection")
    try:
        frame = json.loads(message.data)
    except ValueError:
        raise Unreachable("OpenClaw's gateway sent something that isn't JSON") from None
    if not isinstance(frame, dict):
        raise Unreachable("OpenClaw's gateway sent something that isn't a frame")
    return frame


# -- a run, as the watch sees it ------------------------------------------------------


@dataclass
class Run:
    """One of the watch's runs: its events in Bitty's run contract, each with
    an id, and how it ended."""

    id: str
    session: str
    events: list[tuple[int, dict]] = field(default_factory=list)
    outcome: dict | None = None
    ended_at: float | None = None
    # the highest `seq` of OpenClaw's events taken: one again is skipped
    seq: int = -1
    # the assistant's message being written: its item, its text so far, and
    # whether it was said before a tool (message.interim)
    item: str | None = None
    text: str = ""
    told: bool = True
    # approvals waiting on the watch: id -> the run's own
    asking: set[str] = field(default_factory=set)
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    _next: int = 1

    def add(self, event: dict) -> None:
        self.events.append((self._next, {"run_id": self.id, **event}))
        self._next += 1
        if len(self.events) > MAX_EVENTS:
            del self.events[: len(self.events) - MAX_EVENTS]
        self.changed.set()
        self.changed = asyncio.Event()

    def take(self, payload: dict) -> None:
        """One of OpenClaw's `agent` events for this run."""
        seq = payload.get("seq")
        if isinstance(seq, int):
            if seq <= self.seq:
                return
            self.seq = seq
        stream, data = payload.get("stream"), payload.get("data")
        if not isinstance(data, dict) or self.outcome is not None:
            return
        if stream == "assistant":
            item = data.get("itemId")
            if item != self.item:
                # a new message: the one before it was said in full
                self._interim()
                self.item, self.text = item, ""
            delta = data.get("delta")
            if data.get("replace"):
                # the text was rewritten: the watch can't take words back,
                # and the outcome carries what it became
                self.text = data.get("text") or ""
            elif isinstance(delta, str) and delta:
                self.text = data["text"] if isinstance(data.get("text"), str) else self.text + delta
                self.told = False
                self.add({"event": "message.delta", "delta": delta})
        elif _tool_starts(stream, data):
            self._interim()
        elif stream == "lifecycle" and data.get("phase") == "end":
            if data.get("aborted") or data.get("status") == "cancelled":
                self.end({"event": "run.cancelled", "error": "cancelled"})
            else:
                reply = data.get("terminalReply")
                output = reply.get("text") if isinstance(reply, dict) else None
                self.end({"event": "run.completed", "output": output or self.text})
        elif stream == "lifecycle" and data.get("phase") == "error":
            self.end({"event": "run.failed", "error": str(data.get("error") or "failed")})

    def _interim(self) -> None:
        if not self.told:
            self.told = True
            self.add({"event": "message.interim"})

    def caught_up(self, text: str) -> None:
        """What OpenClaw kept of the message being written while this server
        was away (chat.history's inFlightRun): the part not yet sent."""
        if text.startswith(self.text) and len(text) > len(self.text):
            self.add({"event": "message.delta", "delta": text[len(self.text) :]})
            self.text = text
            self.told = False

    def ask(self, approval: dict) -> None:
        """An approval OpenClaw wants for this run."""
        found, request = approval["id"], approval.get("request") or {}
        if found in self.asking or self.outcome is not None:
            return
        self.asking.add(found)
        allowed = request.get("allowedDecisions") or list(DECISIONS.values())
        event = {
            "event": "approval.request",
            "request_id": found,
            "command": str(request.get("command") or ""),
            "description": _description(request.get("warningText")),
            # never allow-always: only the user at OpenClaw's own side gives that
            "choices": [CHOICES[d] for d in allowed if d in CHOICES] or ["deny"],
        }
        expires = approval.get("expiresAtMs")
        if isinstance(expires, (int, float)):
            event["timeout_s"] = max(0, int(expires / 1000 - time.time()))
        self.add(event)

    def settle(self, approval: dict) -> None:
        found = approval.get("id")
        if found in self.asking:
            self.asking.discard(found)
            decision = approval.get("decision")
            self.add(
                {
                    "event": "approval.settled",
                    "request_id": found,
                    "choice": CHOICES.get(decision, decision),
                }
            )

    def end(self, event: dict) -> None:
        if self.outcome is None:
            self.outcome = event
            self.ended_at = time.monotonic()
            self.add(event)

    def status(self) -> dict:
        found = {"run_id": self.id, "status": "running"}
        if self.outcome is not None:
            found["status"] = self.outcome["event"].removeprefix("run.")
            for key in ("output", "error"):
                if key in self.outcome:
                    found[key] = self.outcome[key]
        return found


def _description(warning) -> str:
    """What the approval is for, as the watch says it ("I need your OK to
    run a command"), with OpenClaw's warning about the command, if any."""
    if isinstance(warning, str) and warning.strip():
        return f"{WAITING} (OpenClaw warns: {warning.strip().rstrip('.')})"
    return WAITING


def _tool_starts(stream: str | None, data: dict) -> bool:
    """Whether an event marks a tool about to run: the message before it is
    then complete (OpenClaw starts the next one under a new item)."""
    if stream == "tool":
        return data.get("phase") == "start"
    if stream == "item":
        return data.get("kind") == "tool" and data.get("phase") == "start"
    return stream == "run_status" and data.get("phase") == "preparing_tool"


# -- the gateway ------------------------------------------------------------------


class OpenClaw:
    name = "openclaw"

    def __init__(self, url: str | None, state_dir: Path, agent: str = "main", version: str = "1"):
        self.url = url
        self.identity = Identity(state_dir)
        self.agent = agent
        self.version = version
        self.http: aiohttp.ClientSession | None = None
        self.ws: aiohttp.ClientWebSocketResponse | None = None
        self.runs: OrderedDict[str, Run] = OrderedDict()
        self._calls: dict[str, tuple[asyncio.Future, object]] = {}
        self._sending = asyncio.Lock()
        self._task: asyncio.Task | None = None
        self._connected = asyncio.Event()

    @property
    def set_up(self) -> bool:
        return bool(self.url) and self.identity.token_file.exists()

    @property
    def connected(self) -> bool:
        return self._connected.is_set()

    async def start(self) -> None:
        self.http = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None, connect=10))
        if self.set_up:
            self._task = asyncio.create_task(self._keep_connected())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        if self.ws is not None:
            await self.ws.close()
        if self.http is not None:
            await self.http.close()

    # -- the connection

    async def _keep_connected(self) -> None:
        tries = 0
        while True:
            token = self.identity.token()
            if token is None:
                log.warning("no device token for OpenClaw: run `bitty-server openclaw-pair`")
                await asyncio.sleep(REFUSED_SECONDS)
                continue
            try:
                self.ws, hello = await handshake(
                    self.http, self.url, self.identity, token, self.version
                )
            except Refused as e:
                log.warning(
                    "OpenClaw refused this server (%s): run `bitty-server openclaw-pair` again",
                    e.code,
                )
                await asyncio.sleep(REFUSED_SECONDS)
                continue
            except Unreachable as e:
                await asyncio.sleep(RETRY_SECONDS[min(tries, len(RETRY_SECONDS) - 1)])
                tries += 1
                if tries in (1, 10):
                    log.warning("%s", e)
                continue
            tries = 0
            fresh = hello.get("auth", {}).get("deviceToken")
            if isinstance(fresh, str) and fresh and fresh != token:
                # OpenClaw rotated it: keep the new one, as its clients do
                await asyncio.to_thread(self.identity.keep, fresh)
            self._connected.set()
            log.info("connected to OpenClaw %s", (hello.get("server") or {}).get("version", ""))
            catching_up = asyncio.create_task(self._catch_up())
            try:
                await self._read(self.ws)
            finally:
                self._connected.clear()
                catching_up.cancel()
                for future, _ in self._calls.values():
                    if not future.done():
                        future.set_exception(Unreachable("the line to OpenClaw dropped"))
                self._calls.clear()
                await self.ws.close()
                self.ws = None
            log.info("the line to OpenClaw dropped; opening it again")

    async def _read(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        async for message in ws:
            if message.type != aiohttp.WSMsgType.TEXT:
                break
            try:
                frame = json.loads(message.data)
            except ValueError:
                continue
            if not isinstance(frame, dict):
                continue
            if frame.get("type") == "res":
                self._answered(frame)
            elif frame.get("type") == "event":
                self._event(frame.get("event"), frame.get("payload"))

    def _answered(self, frame: dict) -> None:
        # the agent method answers twice (accepted, then done): the first counts
        found = self._calls.pop(str(frame.get("id")), None)
        if found is None:
            return
        future, then = found
        if future.done():
            return
        if frame.get("ok"):
            payload = frame.get("payload")
            if then is not None:
                # right away, before the frames after it: a run's first
                # events may be next
                then(payload)
            future.set_result(payload)
        else:
            error = frame.get("error") or {}
            details = error.get("details") if isinstance(error.get("details"), dict) else {}
            future.set_exception(
                Refused(str(error.get("code") or "ERROR"), str(error.get("message") or ""), details)
            )

    def _event(self, name: str | None, payload) -> None:
        if not isinstance(payload, dict):
            return
        if name == "agent":
            run = self.runs.get(str(payload.get("runId")))
            if run is not None:
                run.take(payload)
        elif name == "exec.approval.requested":
            self._ask(payload)
        elif name == "exec.approval.resolved":
            for run in self.runs.values():
                if payload.get("id") in run.asking:
                    run.settle(payload)

    def _ask(self, approval: dict) -> None:
        """An approval OpenClaw wants: to the watch when it's for a run of ours."""
        run = self._run_of(approval)
        if run is not None:
            run.ask(approval)

    def _run_of(self, approval: dict) -> Run | None:
        """The run of ours an approval names; None for anyone else's, which
        the watch never sees. Only its run id says whose it is (OpenClaw
        2026.12.14 gives every exec approval one): an approval that names no
        run, or a run this server didn't start, stays on OpenClaw's own
        screens, even in the watch's session, where another run (from
        OpenClaw's own window, say) may be going too."""
        request = approval.get("request")
        if not isinstance(request, dict) or not isinstance(approval.get("id"), str):
            return None
        named = request.get("runId")
        if not isinstance(named, str) or not named:
            return None
        return self.runs.get(named)

    async def call(self, method: str, params: dict, then=None, seconds: float = CALL_SECONDS):
        """One of OpenClaw's methods: its answer's payload. `then` is called
        with it as soon as it arrives, before any frame after it."""
        if not self.connected:
            # just started, or the line is coming back: a moment's grace
            try:
                await asyncio.wait_for(self._connected.wait(), CONNECT_GRACE_SECONDS)
            except TimeoutError:
                raise web.HTTPServiceUnavailable(text="OpenClaw doesn't answer") from None
        ref = uuid.uuid4().hex
        future = asyncio.get_running_loop().create_future()
        self._calls[ref] = (future, then)
        try:
            async with self._sending:
                await self.ws.send_json(
                    {"type": "req", "id": ref, "method": method, "params": params}
                )
            return await asyncio.wait_for(future, seconds)
        except (TimeoutError, Unreachable, ConnectionResetError, aiohttp.ClientError):
            raise web.HTTPServiceUnavailable(text="OpenClaw doesn't answer") from None
        finally:
            self._calls.pop(ref, None)

    async def _catch_up(self) -> None:
        """After the line came back: what each run still going missed."""
        for run in [r for r in self.runs.values() if r.outcome is None]:
            try:
                await self._catch_up_run(run)
            except (web.HTTPException, Refused) as e:
                log.info("couldn't catch a run up: %s", type(e).__name__)
        try:
            pending = await self.call("exec.approval.list", {})
        except (web.HTTPException, Refused):
            return
        # what was asked while the line was down: those naming a run of ours
        for approval in pending if isinstance(pending, list) else []:
            if isinstance(approval, dict):
                self._ask(approval)

    async def _catch_up_run(self, run: Run) -> None:
        ended = await self.call("agent.wait", {"runId": run.id, "timeoutMs": 0})
        if isinstance(ended, dict) and ended.get("status") == "ok":
            texts = [
                p.get("text") or "" for p in ended.get("payloads") or [] if isinstance(p, dict)
            ]
            run.end({"event": "run.completed", "output": "\n\n".join(t for t in texts if t)})
            return
        if isinstance(ended, dict) and ended.get("status") == "error":
            run.end({"event": "run.failed", "error": str(ended.get("error") or "failed")})
            return
        history = await self.call("chat.history", {"sessionKey": run.session, "limit": 1})
        if not isinstance(history, dict):
            return
        flight = history.get("inFlightRun")
        if isinstance(flight, dict) and flight.get("runId") == run.id:
            if isinstance(flight.get("text"), str):
                run.caught_up(flight["text"])
        elif not (history.get("sessionInfo") or {}).get("hasActiveRun"):
            # it ended while this server was away, and OpenClaw no longer says how
            run.end(
                {"event": "run.interrupted", "error": "lost while Bitty was away from OpenClaw"}
            )

    # -- the watch's routes (assistant.Runs checks the session and the owner)

    async def run(self, session: str, body: bytes) -> tuple[str, web.Response]:
        try:
            asked = json.loads(body)
        except ValueError:
            raise web.HTTPBadRequest(text="expected JSON") from None
        said = asked.get("input") if isinstance(asked, dict) else None
        if not isinstance(said, str) or not said.strip():
            raise web.HTTPBadRequest(text="expected input")
        params = {
            "message": said,
            "sessionKey": session,
            "agentId": self.agent,
            "deliver": False,
            "idempotencyKey": uuid.uuid4().hex,
        }
        if isinstance(asked.get("instructions"), str) and asked["instructions"].strip():
            # this run's own instructions (an overheard follow-up, say)
            params["extraSystemPrompt"] = asked["instructions"]

        def started(payload) -> None:
            if isinstance(payload, dict) and isinstance(payload.get("runId"), str):
                self._keep(Run(payload["runId"], str(payload.get("sessionKey") or session)))

        try:
            payload = await self.call("agent", params, then=started)
        except Refused as e:
            log.warning("OpenClaw refused a run: %s", e.code)
            raise web.HTTPBadGateway(text=f"OpenClaw refused the run ({e.code})") from None
        run = payload.get("runId") if isinstance(payload, dict) else None
        if not isinstance(run, str) or run not in self.runs:
            raise web.HTTPBadGateway(text="OpenClaw didn't say which run it started")
        return run, web.json_response({"run_id": run, "status": "started"}, status=202)

    def _keep(self, run: Run) -> None:
        self.runs[run.id] = run
        while len(self.runs) > MAX_RUNS:
            self.runs.popitem(last=False)
        now = time.monotonic()
        for old in self.runs.values():
            if old.ended_at is not None and old.events and now - old.ended_at > KEEP_EVENTS_SECONDS:
                old.events.clear()

    def _run(self, run: str) -> Run:
        found = self.runs.get(run)
        if found is None:
            raise web.HTTPNotFound(text="no such run")
        return found

    async def status(self, run: str) -> web.Response:
        return web.json_response(self._run(run).status())

    async def events(self, request: web.Request, run: str) -> web.StreamResponse:
        found = self._run(run)
        try:
            after = int(request.headers.get("Last-Event-ID", "0"))
        except ValueError:
            after = 0
        response = web.StreamResponse(
            headers={
                "Content-Type": "text/event-stream",
                "Cache-Control": "no-cache",
                # nginx and other proxies: don't hold it back
                "X-Accel-Buffering": "no",
            }
        )
        await response.prepare(request)
        try:
            while True:
                changed = found.changed
                for ref, event in [e for e in found.events if e[0] > after]:
                    await response.write(f"id: {ref}\ndata: {json.dumps(event)}\n\n".encode())
                    after = ref
                if found.outcome is not None and (not found.events or after >= found.events[-1][0]):
                    break
                try:
                    await asyncio.wait_for(changed.wait(), KEEPALIVE_SECONDS)
                except TimeoutError:
                    # a long tool says nothing for minutes: proxies and the
                    # watch would take the quiet for a dead line
                    await response.write(b": keepalive\n\n")
        except ConnectionResetError:
            # the watch's line dropped: it comes back with Last-Event-ID
            log.info("a run's events stopped: the watch went")
        return response

    async def approval(self, run: str, body: dict) -> web.Response:
        found = self._run(run)
        approval = body.get("request_id")
        if not isinstance(approval, str) or approval not in found.asking:
            raise web.HTTPNotFound(text="no such approval waiting")
        decision = DECISIONS.get(body.get("choice"))
        if decision is None:
            raise web.HTTPBadRequest(text="OpenClaw takes once or deny")
        try:
            answer = await self.call(
                "approval.resolve", {"id": approval, "kind": "exec", "decision": decision}
            )
        except Refused as e:
            if e.details.get("reason") == "APPROVAL_NOT_FOUND":
                raise web.HTTPNotFound(text="no such approval waiting") from None
            log.warning("OpenClaw refused an answer: %s", e.code)
            raise web.HTTPBadGateway(text=f"OpenClaw refused the answer ({e.code})") from None
        if isinstance(answer, dict) and answer.get("applied") is False:
            raise web.HTTPConflict(text="it was answered already")
        return web.json_response({"resolved": True, "choice": body["choice"]})


# -- pairing (bitty-server openclaw-pair) -----------------------------------------


async def pair(
    url: str, gateway_token: str, state_dir: Path, version: str, say, every: float = 5
) -> bool:
    """Pairs this server with OpenClaw's gateway: signs in with the gateway's
    token, and while the owner hasn't approved it, says how and asks again
    every few seconds for ten minutes. Keeps the device token OpenClaw gives;
    True once it has one."""
    identity = Identity(state_dir)
    told = None
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None, connect=10)) as http:
        for _ in range(120):
            try:
                ws, hello = await handshake(http, url, identity, gateway_token, version)
            except Refused as e:
                if e.code != "PAIRING_REQUIRED":
                    say(f"OpenClaw refused this server: {e} ({e.code})")
                    return False
                request = e.details.get("requestId")
                if request != told:
                    say(
                        "OpenClaw asks its owner to approve this Bitty. On the gateway's "
                        f"machine run:\n\n    openclaw devices approve {request}\n\n"
                        "Waiting for it (Ctrl-C to stop)…"
                    )
                    told = request
                await asyncio.sleep(every)
                continue
            except Unreachable as e:
                say(str(e))
                return False
            await ws.close()
            auth = hello.get("auth") or {}
            token = auth.get("deviceToken")
            if not isinstance(token, str) or not token:
                say("OpenClaw let this server in without giving it a device token to keep")
                return False
            identity.keep(token)
            missing = set(SCOPES) - set(auth.get("scopes") or [])
            say(
                f"Paired with OpenClaw {(hello.get('server') or {}).get('version', '')}: "
                f"its token is kept in {identity.token_file}."
                + (f" It didn't grant {', '.join(sorted(missing))}." if missing else "")
            )
            return not missing
    say("No approval came in ten minutes: run it again when you're at the gateway")
    return False
