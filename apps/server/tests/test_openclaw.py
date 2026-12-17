"""The watch's runs with OpenClaw, through a stand-in gateway that speaks its
WebSocket protocol as OpenClaw 2026.12.14 did when tried: the frames below
are shaped as that gateway sent them."""

import asyncio
import base64
import hashlib
import json
import os
import stat

import pytest
from aiohttp import web
from conftest import AUTH, pair
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from bitty_server import openclaw
from bitty_server.openclaw import Identity, OpenClaw

SESSION = {"X-Hermes-Session-Key": "bitty-watch-1234"}
GATEWAY_TOKEN = "the-gateway-s-shared-token"
DEVICE_TOKEN = "a-device-token-openclaw-gave"


class Gateway:
    """A stand-in OpenClaw gateway: checks each connect as OpenClaw does
    (the challenge's nonce, the device's signature), answers methods, and
    lets a test send events to whoever is connected."""

    def __init__(self):
        self.paired = True
        self.requests: list[tuple[str, dict]] = []
        self.sockets: list[web.WebSocketResponse] = []
        self.answers = {
            "agent.wait": {"runId": "run_1", "status": "timeout"},
            "chat.history": {"messages": [], "sessionInfo": {"hasActiveRun": True}},
            "exec.approval.list": [],
            "approval.resolve": {"applied": True},
        }
        self.connected = asyncio.Event()
        # the id the next `agent` call starts
        self.next_run = "run_1"
        # methods whose answer waits until their event is set
        self.held: dict[str, asyncio.Event] = {}

    async def handle(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        nonce, ts = "nonce-1", 1797517598942
        await ws.send_json(
            {"type": "event", "event": "connect.challenge", "payload": {"nonce": nonce, "ts": ts}}
        )
        connect = json.loads((await ws.receive()).data)
        params = connect["params"]
        self.check(params, nonce, ts)
        token = params["auth"]["token"]
        if not self.paired:
            await ws.send_json(
                {
                    "type": "res",
                    "id": connect["id"],
                    "ok": False,
                    "error": {
                        "code": "NOT_PAIRED",
                        "message": "pairing required: device is not approved yet",
                        "details": {"code": "PAIRING_REQUIRED", "requestId": "req-42"},
                    },
                }
            )
            await ws.close()
            return ws
        assert token in (GATEWAY_TOKEN, DEVICE_TOKEN)
        auth = {"role": "operator", "scopes": params["scopes"]}
        if token == GATEWAY_TOKEN:
            auth["deviceToken"] = DEVICE_TOKEN
        await ws.send_json(
            {
                "type": "res",
                "id": connect["id"],
                "ok": True,
                "payload": {
                    "type": "hello-ok",
                    "protocol": 4,
                    "server": {"version": "2026.12.14"},
                    "auth": auth,
                },
            }
        )
        self.sockets.append(ws)
        self.connected.set()
        async for message in ws:
            frame = json.loads(message.data)
            method, params = frame["method"], frame["params"]
            self.requests.append((method, params))
            if method == "agent":
                await ws.send_json(
                    {
                        "type": "res",
                        "id": frame["id"],
                        "ok": True,
                        "payload": {
                            "runId": self.next_run,
                            "sessionKey": f"agent:main:{params['sessionKey']}",
                            "status": "accepted",
                        },
                    }
                )
            else:
                if method in self.held:
                    await self.held[method].wait()
                answer = self.answers[method]
                ok = not (isinstance(answer, dict) and "error" in answer)
                reply = {"type": "res", "id": frame["id"], "ok": ok}
                reply |= {"payload": answer} if ok else answer
                await ws.send_json(reply)
        return ws

    def check(self, params: dict, nonce: str, ts: int) -> None:
        """What OpenClaw checks of a device: its id is its key's
        fingerprint, and it signed the v3 payload with the challenge in it."""
        device = params["device"]
        raw = base64.urlsafe_b64decode(device["publicKey"] + "==")
        assert device["id"] == hashlib.sha256(raw).hexdigest()
        assert device["nonce"] == nonce and device["signedAt"] == ts
        client = params["client"]
        payload = "|".join(
            [
                "v3",
                device["id"],
                client["id"],
                client["mode"],
                params["role"],
                ",".join(params["scopes"]),
                str(ts),
                params["auth"]["token"],
                nonce,
                client["platform"],
                "",
            ]
        )
        signature = base64.urlsafe_b64decode(device["signature"] + "==")
        Ed25519PublicKey.from_public_bytes(raw).verify(signature, payload.encode())
        assert params["minProtocol"] == params["maxProtocol"] == 4
        assert "exec-approvals" in params["caps"]

    async def send(self, event: str, payload: dict) -> None:
        await self.sockets[-1].send_json({"type": "event", "event": event, "payload": payload})

    async def agent(self, seq: int, stream: str, data: dict, run: str = "run_1") -> None:
        await self.send(
            "agent",
            {
                "runId": run,
                "sessionKey": "agent:main:bitty-watch-1234",
                "stream": stream,
                "data": data,
                "seq": seq,
                "ts": 1797517616297,
            },
        )


def approval(found: str, run: str = "run_1", session: str = "agent:main:bitty-watch-1234"):
    return {
        "id": found,
        "request": {
            "command": "uname -s",
            "warningText": None,
            "allowedDecisions": ["allow-once", "allow-always", "deny"],
            "sessionKey": session,
            "runId": run,
        },
        "createdAtMs": 1797517693052,
        "expiresAtMs": 4102444800000,
    }


@pytest.fixture
async def gateway(aiohttp_server):
    found = Gateway()
    app = web.Application()
    app.router.add_get("/", found.handle)
    server = await aiohttp_server(app)
    found.url = str(server.make_url("/")).replace("http://", "ws://")
    return found


@pytest.fixture
async def client(gateway, make, state):
    # the gateway first, so Bitty's server stops (and hangs up) before it does
    Identity(state).keep(DEVICE_TOKEN)
    made = await make(assistant=OpenClaw(gateway.url, state, "main", "test"))
    await asyncio.wait_for(gateway.connected.wait(), 5)
    return made


async def events(response, until: str = "run.") -> list[tuple[str, dict]]:
    """The run's events as the watch reads them: (id, data), until one
    whose name starts with `until`."""
    found, block = [], {}
    async for line in response.content:
        line = line.decode().rstrip("\n")
        if line.startswith("id: "):
            block["id"] = line[4:]
        elif line.startswith("data: "):
            block["data"] = json.loads(line[6:])
        elif not line and "data" in block:
            found.append((block["id"], block["data"]))
            if block["data"]["event"].startswith(until):
                break
            block = {}
    return found


async def started(client) -> None:
    response = await client.post("/v1/runs", json={"input": "hi"}, headers=AUTH | SESSION)
    assert response.status == 202
    assert (await response.json())["run_id"] == "run_1"


async def test_pairing_keeps_the_device_token_once_approved(gateway, state):
    gateway.paired = False
    said = []

    async def approve_later():
        while not said:
            await asyncio.sleep(0.01)
        gateway.paired = True

    approving = asyncio.create_task(approve_later())
    assert await openclaw.pair(gateway.url, GATEWAY_TOKEN, state, "test", said.append, every=0.01)
    await approving
    assert "openclaw devices approve req-42" in said[0]
    token_file = state / "openclaw_device_token"
    assert token_file.read_text().strip() == DEVICE_TOKEN
    assert stat.S_IMODE(os.stat(token_file).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(state / "openclaw_device.pem").st_mode) == 0o600
    assert not any(DEVICE_TOKEN in line or GATEWAY_TOKEN in line for line in said)


async def test_the_watch_is_told_which_assistant(client):
    hello = await (await client.get("/v1/hello", headers=AUTH)).json()
    assert hello["connected"]["assistant"] == "openclaw"
    # a watch made before OpenClaw reads "hermes" as "an assistant is there"
    assert hello["connected"]["hermes"] is True


async def test_a_run_streams_as_the_watch_reads_hermes(client, gateway):
    await started(client)
    method, params = gateway.requests[-1]
    assert method == "agent"
    assert params["sessionKey"] == "bitty-watch-1234" and params["message"] == "hi"
    assert params["agentId"] == "main" and params["deliver"] is False

    response = await client.get("/v1/runs/run_1/events", headers=AUTH)
    item = "c459c5b1:1"
    await gateway.agent(1, "lifecycle", {"phase": "start"})
    await gateway.agent(3, "assistant", {"text": "Let me", "delta": "Let me", "itemId": item})
    await gateway.agent(4, "assistant", {"delta": " check.", "itemId": item})
    # the same event again (after a reconnect, say) is taken once
    await gateway.agent(4, "assistant", {"delta": " check.", "itemId": item})
    await gateway.agent(5, "run_status", {"phase": "preparing_tool"})
    await gateway.agent(7, "tool", {"phase": "start", "name": "exec"})
    await gateway.agent(
        12, "assistant", {"text": "Linux.", "delta": "Linux.", "itemId": "c459c5b1:2"}
    )
    await gateway.agent(
        20,
        "lifecycle",
        {"phase": "end", "aborted": False, "terminalReply": {"text": "Linux."}},
    )
    found = await events(response)
    assert [data["event"] for _, data in found] == [
        "message.delta",
        "message.delta",
        "message.interim",
        "message.delta",
        "run.completed",
    ]
    assert [data.get("delta") for _, data in found][:2] == ["Let me", " check."]
    assert found[-1][1]["output"] == "Linux."
    assert [ref for ref, _ in found] == ["1", "2", "3", "4", "5"]

    # a stream that dropped picks up after the last id it had
    again = await client.get("/v1/runs/run_1/events", headers=AUTH | {"Last-Event-ID": "3"})
    assert [ref for ref, _ in await events(again)] == ["4", "5"]
    status = await (await client.get("/v1/runs/run_1", headers=AUTH)).json()
    assert status == {"run_id": "run_1", "status": "completed", "output": "Linux."}


async def test_a_failed_and_a_cancelled_run_end_as_hermes_s_do(client, gateway):
    await started(client)
    await gateway.agent(5, "lifecycle", {"phase": "error", "error": "LLM request rejected"})
    response = await client.get("/v1/runs/run_1/events", headers=AUTH)
    found = await events(response)
    assert found[-1][1] == {
        "run_id": "run_1",
        "event": "run.failed",
        "error": "LLM request rejected",
    }
    status = await (await client.get("/v1/runs/run_1", headers=AUTH)).json()
    assert status["status"] == "failed"


async def test_the_watch_answers_its_own_runs_approvals_once_or_deny(client, gateway):
    await started(client)
    response = await client.get("/v1/runs/run_1/events", headers=AUTH)
    # another conversation's approval is never the watch's
    await gateway.send("exec.approval.requested", approval("theirs", "run_9", "agent:main:main"))
    await gateway.send("exec.approval.requested", approval("ours"))
    found = await events(response, until="approval.request")
    asked = found[-1][1]
    assert asked["request_id"] == "ours"
    assert asked["command"] == "uname -s"
    # as the watch says it: "I need your OK to run a command"
    assert asked["description"] == "run a command"
    assert asked["choices"] == ["once", "deny"]
    assert asked["timeout_s"] > 0

    for choice in ("always", "session"):
        body = {"request_id": "ours", "choice": choice}
        answer = await client.post("/v1/runs/run_1/approval", json=body, headers=AUTH)
        assert answer.status == 400
    body = {"request_id": "theirs", "choice": "once"}
    assert (await client.post("/v1/runs/run_1/approval", json=body, headers=AUTH)).status == 404

    body = {"request_id": "ours", "choice": "once"}
    assert (await client.post("/v1/runs/run_1/approval", json=body, headers=AUTH)).status == 200
    assert gateway.requests[-1] == (
        "approval.resolve",
        {"id": "ours", "kind": "exec", "decision": "allow-once"},
    )
    await gateway.send("exec.approval.resolved", {"id": "ours", "decision": "allow-once"})
    settled = await asyncio.wait_for(events(response, until="approval.settled"), 5)
    assert settled[-1][1]["choice"] == "once"
    assert not any(m == "approval.resolve" and p["id"] == "theirs" for m, p in gateway.requests)


async def test_another_run_s_approval_in_the_watch_s_session_isnt_the_watch_s(client, gateway):
    await started(client)
    response = await client.get("/v1/runs/run_1/events", headers=AUTH)
    # a run the server didn't start (from OpenClaw's own window, say) in the
    # same session, while the watch's is live: its id says it isn't ours
    await gateway.send("exec.approval.requested", approval("theirs", "run_9"))
    await gateway.send("exec.approval.requested", approval("ours"))
    found = await events(response, until="approval.request")
    assert [d["request_id"] for _, d in found if d["event"] == "approval.request"] == ["ours"]
    body = {"request_id": "theirs", "choice": "once"}
    assert (await client.post("/v1/runs/run_1/approval", json=body, headers=AUTH)).status == 404


async def test_after_the_line_drops_another_run_s_approval_stays_unseen(client, gateway):
    await started(client)
    response = await client.get("/v1/runs/run_1/events", headers=AUTH)
    # asked while the line was down: another run's in the same session, and ours
    gateway.answers["exec.approval.list"] = [approval("theirs", "run_9"), approval("ours")]
    gateway.connected.clear()
    await gateway.sockets[-1].close()
    await asyncio.wait_for(gateway.connected.wait(), 10)
    found = await events(response, until="approval.request")
    assert [d["request_id"] for _, d in found if d["event"] == "approval.request"] == ["ours"]
    body = {"request_id": "theirs", "choice": "once"}
    assert (await client.post("/v1/runs/run_1/approval", json=body, headers=AUTH)).status == 404


async def reconnected(gateway) -> None:
    """The line dropped and came back, and the runs were caught up."""
    gateway.requests.clear()
    gateway.connected.clear()
    await gateway.sockets[-1].close()
    await asyncio.wait_for(gateway.connected.wait(), 10)
    await asked_for(gateway, "exec.approval.list")


async def asked_for(gateway, method: str) -> None:
    for _ in range(500):
        if any(m == method for m, _ in gateway.requests):
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"{method} never asked")


def unnamed(found: str) -> dict:
    asked = approval(found)
    del asked["request"]["runId"]
    return asked


async def asked_on_the_watch(response, count: int) -> list[str]:
    found = []
    while len(found) < count:
        got = await asyncio.wait_for(events(response, until="approval.request"), 5)
        found += [d["request_id"] for _, d in got if d["event"] == "approval.request"]
    return found


async def test_an_approval_that_names_no_run_never_reaches_the_watch(client, gateway):
    # OpenClaw gives each exec approval its run's id: one without it is left
    # to OpenClaw's own screens, even with the watch's run alone in its session
    await started(client)
    response = await client.get("/v1/runs/run_1/events", headers=AUTH)
    await gateway.send("exec.approval.requested", unnamed("before"))
    await gateway.send("exec.approval.requested", approval("ours-before"))
    assert await asked_on_the_watch(response, 1) == ["ours-before"]

    # the line drops; while it's caught up (chat.history not answered yet),
    # and in what's listed after, only the approvals naming the run count
    gateway.held["chat.history"] = asyncio.Event()
    gateway.answers["chat.history"] = {
        "messages": [],
        "inFlightRun": {"runId": "run_1", "text": ""},
        "sessionInfo": {"hasActiveRun": True},
    }
    gateway.answers["exec.approval.list"] = [unnamed("listed"), approval("ours-listed")]
    gateway.requests.clear()
    gateway.connected.clear()
    await gateway.sockets[-1].close()
    await asyncio.wait_for(gateway.connected.wait(), 10)
    await asked_for(gateway, "chat.history")
    await gateway.send("exec.approval.requested", unnamed("during"))
    await gateway.send("exec.approval.requested", approval("ours-during"))
    gateway.held["chat.history"].set()
    await asked_for(gateway, "exec.approval.list")
    assert set(await asked_on_the_watch(response, 2)) == {"ours-during", "ours-listed"}

    # and after
    await gateway.send("exec.approval.requested", unnamed("after"))
    await gateway.send("exec.approval.requested", approval("ours-after"))
    assert await asked_on_the_watch(response, 1) == ["ours-after"]

    for found in ("before", "listed", "during", "after"):
        body = {"request_id": found, "choice": "once"}
        answer = await client.post("/v1/runs/run_1/approval", json=body, headers=AUTH)
        assert answer.status == 404
    body = {"request_id": "ours-during", "choice": "once"}
    assert (await client.post("/v1/runs/run_1/approval", json=body, headers=AUTH)).status == 200
    resolved = [p["id"] for m, p in gateway.requests if m == "approval.resolve"]
    assert resolved == ["ours-during"]


async def test_an_answer_given_elsewhere_first_is_a_conflict(client, gateway):
    await started(client)
    await gateway.send("exec.approval.requested", approval("ours"))
    await asyncio.sleep(0.05)
    gateway.answers["approval.resolve"] = {"applied": False}
    body = {"request_id": "ours", "choice": "deny"}
    assert (await client.post("/v1/runs/run_1/approval", json=body, headers=AUTH)).status == 409


async def test_a_run_is_only_the_watch_s_that_started_it(client, watches):
    pair(watches, "another-paired-watch-key", "Another watch")
    theirs = {"Authorization": "Bearer another-paired-watch-key"}
    await started(client)
    assert (await client.get("/v1/runs/run_1", headers=theirs)).status == 404
    assert (await client.get("/v1/runs/run_1/events", headers=theirs)).status == 404


async def test_after_the_line_drops_a_run_is_caught_up(client, gateway):
    await started(client)
    response = await client.get("/v1/runs/run_1/events", headers=AUTH)
    item = "c31055ce:1"
    await gateway.agent(3, "assistant", {"text": "Word 0.", "delta": "Word 0.", "itemId": item})
    await events(response, until="message.delta")
    # while the line is down, OpenClaw wrote more, and asked for an approval
    gateway.answers["chat.history"] = {
        "messages": [],
        "inFlightRun": {"runId": "run_1", "text": "Word 0. Word 1."},
        "sessionInfo": {"hasActiveRun": True},
    }
    gateway.answers["exec.approval.list"] = [approval("meanwhile")]
    gateway.connected.clear()
    await gateway.sockets[-1].close()
    await asyncio.wait_for(gateway.connected.wait(), 10)
    found = await events(response, until="approval.request")
    assert [(d["event"], d.get("delta")) for _, d in found] == [
        ("message.delta", " Word 1."),
        ("approval.request", None),
    ]
    # and the run's events go on from where OpenClaw is, never twice
    await gateway.agent(3, "assistant", {"delta": "Word 0.", "itemId": item})
    await gateway.agent(9, "lifecycle", {"phase": "end", "terminalReply": {"text": "Done."}})
    rest = await events(response)
    assert [d["event"] for _, d in rest] == ["run.completed"]


async def test_a_run_that_ended_while_the_line_was_down_has_its_outcome(client, gateway):
    await started(client)
    gateway.answers["agent.wait"] = {
        "runId": "run_1",
        "status": "ok",
        "payloads": [{"text": "Hello from the stub."}],
    }
    gateway.connected.clear()
    await gateway.sockets[-1].close()
    await asyncio.wait_for(gateway.connected.wait(), 10)
    for _ in range(100):
        status = await (await client.get("/v1/runs/run_1", headers=AUTH)).json()
        if status["status"] != "running":
            break
        await asyncio.sleep(0.02)
    assert status == {"run_id": "run_1", "status": "completed", "output": "Hello from the stub."}


async def test_without_a_device_token_openclaw_isnt_connected(make, state):
    client = await make(assistant=OpenClaw("ws://192.0.2.1:18789", state))
    hello = await (await client.get("/v1/hello", headers=AUTH)).json()
    assert hello["connected"]["hermes"] is False and hello["connected"]["assistant"] is None
    response = await client.post("/v1/runs", json={"input": "hi"}, headers=AUTH | SESSION)
    assert response.status == 503
