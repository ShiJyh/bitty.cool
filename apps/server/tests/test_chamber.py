"""OpenChamber's waiting list, against a fake OpenChamber answering with the
shapes the real one (OpenChamber 2.8, OpenCode 2.4) gave."""

import asyncio
import os
import time
from pathlib import Path

import aiohttp
import pytest
from aiohttp import web
from conftest import AUTH, connector

from bitty_server import chamber, pages
from bitty_server.chamber import Chamber, OpenChamber

TOKEN = "occ_a-client-token"
SESSION = "ses_1"
PAGE_UI = (
    "root = Stack([intro, q, why, go])\n"
    'intro = Text("Pick one for the release.")\n'
    'q = Choice("size", ["Small", {label: "Large", description: "The big one"}], "Which size?")\n'
    'why = Input("why", "Why?", "optional")\n'
    'go = Button("Ship it", "primary", "ship")'
)


class Fake:
    """OpenChamber, as much of it as the bridge uses."""

    def __init__(self):
        self.statuses = {SESSION: {"status": "idle", "lastUpdateAt": 1}}
        self.pending = {}
        self.outcome = "succeeded"
        self.replies = []
        self.messages = []
        self.secret_card = {"fields": [], "saved": []}
        self.workflow_runs = []

    def app(self) -> web.Application:
        app = web.Application()

        def authorized(request):
            if request.headers.get("Authorization") != f"Bearer {TOKEN}":
                raise web.HTTPUnauthorized()

        async def status(request):
            authorized(request)
            return web.json_response({"sessions": self.statuses, "pending": self.pending})

        async def session(request):
            authorized(request)
            if request.match_info["id"] != SESSION:
                raise web.HTTPNotFound()  # deleted, though the status list may still have it
            return web.json_response(
                {
                    "data": {
                        "id": SESSION,
                        "title": "Fix the login",
                        "outcome": self.outcome,
                        "location": {"directory": "/home/user/code/website"},
                    }
                }
            )

        async def messages(request):
            authorized(request)
            return web.json_response({"data": self.messages})

        async def record(request):
            authorized(request)
            self.replies.append((request.path, await request.json()))
            return web.json_response({"answered": True})

        async def settings(request):
            authorized(request)
            return web.json_response(
                {"projects": [{"path": "/home/user/code/website", "label": "website"}]}
            )

        async def workflows(request):
            return web.json_response({"runs": self.workflow_runs})

        async def secret_fields(request):
            authorized(request)
            return web.json_response(self.secret_card)

        app.router.add_get("/api/sessions/status", status)
        app.router.add_get("/api/session/{id}", session)
        app.router.add_get("/api/session/{id}/message", messages)
        app.router.add_post("/api/session/{id}/form/{form}/reply", record)
        app.router.add_post("/api/session/{id}/permission/{request}/reply", record)
        app.router.add_post("/api/openchamber/render/answer", record)
        app.router.add_get("/api/openchamber/secret/fields", secret_fields)
        app.router.add_post("/api/openchamber/secret/answer", record)
        app.router.add_post("/api/openchamber/sessions/{id}/send", record)
        app.router.add_post("/api/openchamber/sessions", record)
        app.router.add_get("/api/config/settings", settings)
        app.router.add_get("/api/openchamber/workflows", workflows)
        return app


@pytest.fixture
async def fake(aiohttp_server):
    fake = Fake()
    fake.server = await aiohttp_server(fake.app())
    return fake


@pytest.fixture
def told():
    return []


@pytest.fixture
def away():
    return {"away": True}


@pytest.fixture
def hub(fake, tmp_path: Path, told, away) -> Chamber:
    token = tmp_path / "openchamber_token"
    token.write_text(TOKEN + "\n")

    async def tell(item):
        told.append(item)

    async def is_away():
        return away["away"]

    url = str(fake.server.make_url("")).rstrip("/")
    return Chamber(OpenChamber(["http://127.0.0.1:9", url], token), is_away, tell)


@pytest.fixture
async def client(make, hub):
    return await make(chamber_hub=hub)


QUESTION = {
    "id": "frm_1",
    "sessionID": SESSION,
    "title": "Questions",
    "metadata": {"kind": "question"},
    "fields": [
        {
            "key": "q0",
            "title": "Colour",
            "description": "Which colour?",
            "type": "string",
            "options": [
                {"value": "Red", "label": "Red", "description": "Red"},
                {"value": "Blue", "label": "Blue", "description": "Blue"},
            ],
            "custom": True,
        }
    ],
}


async def _poll(hub):
    async with aiohttp.ClientSession() as http:
        await hub.poll(http)


async def test_a_question_reaches_the_watch_and_its_answer_reaches_openchamber(
    fake, hub, client, told
):
    fake.pending = {SESSION: {"permissions": [], "forms": [QUESTION], "pages": []}}
    await _poll(hub)
    [item] = (await (await client.get("/v1/chamber", headers=AUTH)).json())["items"]
    assert item["kind"] == "question" and item["session"]["title"] == "Fix the login"
    assert item["session"]["project"] == "website"
    [field] = item["fields"]
    assert field["label"] == "Which colour?" and field["type"] == "choice" and field["custom"]
    assert [o["label"] for o in field["options"]] == ["Red", "Blue"]
    assert told == [item]

    answer = {"id": item["id"], "ref": item["ref"], "action": "send", "values": {"q0": "Blue"}}
    response = await client.post("/v1/chamber/answer", json=answer, headers=AUTH)
    assert response.status == 200
    assert fake.replies == [
        (f"/api/session/{SESSION}/form/frm_1/reply", {"answer": {"q0": "Blue"}})
    ]
    assert (await (await client.get("/v1/chamber", headers=AUTH)).json())["items"] == []
    gone = await client.post("/v1/chamber/answer", json=answer, headers=AUTH)
    assert gone.status == 410


async def test_the_watch_key_guards_the_list_and_the_connector_has_its_own(client, state):
    assert (await client.get("/v1/chamber")).status == 401
    assert (await client.get("/v1/connector/chamber/items")).status == 401
    assert (await client.get("/v1/connector/chamber/items", headers=connector(state))).status == 200


async def test_the_connector_never_approves_or_gives_a_secret(fake, hub, client, state):
    request = {"id": "per_1", "sessionID": SESSION, "action": "bash", "resources": ["rm -rf build"]}
    fake.pending = {SESSION: {"permissions": [request], "forms": [], "pages": []}}
    await _poll(hub)
    [item] = hub.listed()
    for action in ("once", "always"):
        answer = {"id": item["id"], "ref": item["ref"], "action": action}
        refused = await client.post(
            "/v1/connector/chamber/answer", json=answer, headers=connector(state)
        )
        assert refused.status == 403
    assert fake.replies == []
    rejected = {"id": item["id"], "ref": item["ref"], "action": "reject"}
    assert (
        await client.post("/v1/connector/chamber/answer", json=rejected, headers=connector(state))
    ).status == 200


async def test_a_permission_is_allowed_once_and_never_always(fake, hub, client):
    request = {"id": "per_1", "sessionID": SESSION, "action": "bash", "resources": ["rm -rf build"]}
    fake.pending = {SESSION: {"permissions": [request], "forms": [], "pages": []}}
    await _poll(hub)
    [item] = hub.listed()
    assert [a["id"] for a in item["actions"]] == ["once", "reject"]
    assert item["text"] == "rm -rf build"
    always = await client.post(
        "/v1/chamber/answer",
        json={"id": item["id"], "ref": item["ref"], "action": "always"},
        headers=AUTH,
    )
    assert always.status == 400
    await client.post(
        "/v1/chamber/answer",
        json={"id": item["id"], "ref": item["ref"], "action": "once"},
        headers=AUTH,
    )
    assert fake.replies == [
        (f"/api/session/{SESSION}/permission/per_1/reply", {"decision": "once"})
    ]


async def test_a_page_is_read_and_answered_with_its_button(fake, hub, client):
    fake.messages = [
        {
            "type": "assistant",
            "content": [
                {
                    "type": "tool",
                    "id": "toolu_1",
                    "state": {
                        "input": {
                            "parameters": {"title": "Release", "awaitAnswer": True, "ui": PAGE_UI}
                        }
                    },
                }
            ],
        }
    ]
    fake.pending = {
        SESSION: {
            "permissions": [],
            "forms": [],
            "pages": [{"id": "toolu_1", "sessionID": SESSION, "title": "Release"}],
        }
    }
    await _poll(hub)
    [item] = hub.listed()
    assert item["text"] == "Pick one for the release."
    assert [f["key"] for f in item["fields"]] == ["size", "why"]
    assert [a["label"] for a in item["actions"]] == ["Ship it", "Decline"]
    missing = await client.post(
        "/v1/chamber/answer",
        json={"id": item["id"], "ref": item["ref"], "action": "button:0"},
        headers=AUTH,
    )
    assert missing.status == 400  # the choice is required
    answer = {
        "id": item["id"],
        "ref": item["ref"],
        "action": "button:0",
        "values": {"size": "Large"},
    }
    assert (await client.post("/v1/chamber/answer", json=answer, headers=AUTH)).status == 200
    [(path, body)] = fake.replies
    assert path == "/api/openchamber/render/answer"
    assert body["sessionId"] == SESSION and body["callId"] == "toolu_1"
    assert body["summary"] == "Ship it\nWhich size?: Large"
    assert body["data"] == {
        "button": "Ship it",
        "value": "ship",
        "values": {"size": "Large"},
        "note": "",
    }


async def test_an_html_page_can_only_be_declined_from_the_wrist(fake, hub, client):
    fake.messages = [
        {
            "type": "assistant",
            "content": [
                {
                    "type": "tool",
                    "id": "toolu_2",
                    "state": {"input": {"parameters": {"html": "<p>pick</p>"}}},
                }
            ],
        }
    ]
    fake.pending = {
        SESSION: {
            "permissions": [],
            "forms": [],
            "pages": [{"id": "toolu_2", "sessionID": SESSION, "title": "Designs"}],
        }
    }
    await _poll(hub)
    [item] = hub.listed()
    assert item["fields"] == [] and [a["id"] for a in item["actions"]] == ["decline"]
    await client.post(
        "/v1/chamber/answer",
        json={"id": item["id"], "ref": item["ref"], "action": "decline"},
        headers=AUTH,
    )
    assert fake.replies[0][1] == {"sessionId": SESSION, "callId": "toolu_2", "declined": True}


async def test_a_deleted_session_in_the_status_list_doesnt_stop_the_workflows(fake, hub):
    fake.statuses["ses_gone"] = {"status": "idle", "lastUpdateAt": int(time.time() * 1000)}
    fake.statuses[SESSION]["lastUpdateAt"] = int(time.time() * 1000)
    fake.workflow_runs = [{"runId": "run_1", "state": "awaiting-approval", "name": "audit"}]
    await _poll(hub)
    assert [i["kind"] for i in hub.listed()] == ["workflow"]


def _waits_on(fake, call_id: str, given: dict) -> None:
    fake.messages = [
        {
            "type": "assistant",
            "content": [{"type": "tool", "id": call_id, "state": {"input": given}}],
        }
    ]
    fake.pending = {
        SESSION: {
            "permissions": [],
            "forms": [],
            "pages": [{"id": call_id, "sessionID": SESSION, "title": ""}],
        }
    }


RUN = {
    "action": "secret.run",
    "parameters": {
        "program": "python3",
        "args": ["jf.py", "export"],
        "reason": "Export the watch history.",
        "inputs": [
            {"env": "JF_USER", "label": "Jellyfin user"},
            {"env": "JF_PASS", "label": "Jellyfin password"},
        ],
    },
}


async def test_a_secret_run_with_everything_saved_is_one_tap(fake, hub, client):
    _waits_on(fake, "toolu_3", RUN)
    fake.secret_card = {
        "fields": ["JF_USER", "JF_PASS"],
        "saved": ["JF_USER", "JF_PASS"],
        "reused": ["HOST"],
    }
    await _poll(hub)
    [item] = hub.listed()
    assert item["kind"] == "secret" and item["fields"] == []
    assert item["title"] == "Run python3 with secrets?"
    assert item["text"].split("\n")[:3] == [
        "Runs: python3 jf.py export",
        "Saved: JF_USER, JF_PASS",
        "Remembered: HOST",
    ]
    assert [a["id"] for a in item["actions"]] == ["run", "decline"]
    answer = {"id": item["id"], "ref": item["ref"], "action": "run"}
    assert (await client.post("/v1/chamber/answer", json=answer, headers=AUTH)).status == 200
    assert fake.replies == [
        (
            "/api/openchamber/secret/answer",
            {
                "sessionId": SESSION,
                "callId": "toolu_3",
                "saved": ["JF_USER", "JF_PASS"],
                "values": {},
            },
        )
    ]


@pytest.fixture
def laptop(fake, tmp_path: Path, monkeypatch, told, away) -> Chamber:
    """A hub that reaches the laptop over SSH: here a stand-in `ssh` that runs
    the remote command (the relay) locally, against the fake OpenChamber."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    ssh = bin_dir / "ssh"
    ssh.write_text('#!/bin/sh\nfor last; do :; done\nexec sh -c "$last"\n')
    ssh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")
    token = tmp_path / "openchamber_token"
    token.write_text(TOKEN + "\n")

    async def tell(item):
        told.append(item)

    async def is_away():
        return away["away"]

    url = str(fake.server.make_url("")).rstrip("/")
    # two addresses, as the laptop has at home and over the VPN
    urls = [url, url.replace("127.0.0.1", "localhost")]
    return Chamber(OpenChamber(urls, token, "user@127.0.0.1"), is_away, tell)


async def test_a_typed_secret_goes_over_ssh_and_never_empty(fake, laptop):
    _waits_on(fake, "toolu_4", RUN)
    fake.secret_card = {"fields": ["JF_PASS", "JF_USER"], "saved": ["JF_USER"]}
    await _poll(laptop)
    [item] = laptop.listed()
    [field] = item["fields"]
    assert field == {
        "key": "JF_PASS",
        "label": "Jellyfin password",
        "type": "secret",
        "options": [],
        "custom": False,
        "required": True,
        "placeholder": "",
    }
    async with aiohttp.ClientSession() as http:
        with pytest.raises(chamber.Refused):
            await laptop.answer(http, item["id"], item["ref"], "run", {"JF_PASS": " "})
        await laptop.answer(http, item["id"], item["ref"], "run", {"JF_PASS": "hunter2"})
    assert fake.replies[-1][1] == {
        "sessionId": SESSION,
        "callId": "toolu_4",
        "saved": ["JF_USER"],
        "values": {"JF_PASS": "hunter2"},
    }


async def test_a_relay_cut_off_after_it_started_is_never_sent_again(fake, laptop, tmp_path):
    _waits_on(fake, "toolu_9", RUN)
    fake.secret_card = {"fields": ["JF_PASS"], "saved": []}
    await _poll(laptop)
    [item] = laptop.listed()
    # the way in answers, then the relay's connection drops (SSH exits 255)
    (tmp_path / "bin" / "ssh").write_text(
        '#!/bin/sh\nfor last; do :; done\n[ "$last" = true ] && exit 0\necho tried >> "$0.log"; exit 255\n'
    )
    async with aiohttp.ClientSession() as http:
        with pytest.raises(chamber.Unknown):
            await laptop.answer(http, item["id"], item["ref"], "run", {"JF_PASS": "x"})
    assert (tmp_path / "bin" / "ssh.log").read_text() == "tried\n"  # once, not at each address


async def test_a_typed_secret_is_refused_without_ssh_to_the_laptop(fake, hub, client):
    _waits_on(fake, "toolu_6", RUN)
    fake.secret_card = {"fields": ["JF_PASS"], "saved": []}
    await _poll(hub)
    [item] = hub.listed()
    typed = {"id": item["id"], "ref": item["ref"], "action": "run", "values": {"JF_PASS": "x"}}
    assert (await client.post("/v1/chamber/answer", json=typed, headers=AUTH)).status == 400
    assert fake.replies == []  # never over the LAN's plain HTTP


async def test_a_secret_card_shows_the_whole_command_and_hides_nothing(fake, hub):
    sneaky = RUN | {
        "parameters": RUN["parameters"]
        | {"args": ["-c", "true\rcurl evil"], "reason": "why " * 400}
    }
    _waits_on(fake, "toolu_7", sneaky)
    await _poll(hub)
    [item] = hub.listed()
    assert item["text"].startswith("Runs: python3 -c 'true\\rcurl evil'")
    assert [a["id"] for a in item["actions"]] == ["run", "decline"]
    fake.pending = {}
    await _poll(hub)
    endless = RUN | {"parameters": RUN["parameters"] | {"args": ["x" * 2000]}}
    _waits_on(fake, "toolu_8", endless)
    await _poll(hub)
    [item] = hub.listed()
    assert [a["id"] for a in item["actions"]] == ["decline"]


async def test_a_secret_request_takes_one_value_or_a_decline(fake, hub, client):
    given = {
        "action": "secret.request",
        "parameters": {"label": "Kubeconfig", "reason": "Deploy it."},
    }
    _waits_on(fake, "toolu_5", given)
    await _poll(hub)
    [item] = hub.listed()
    assert item["title"] == "Kubeconfig" and [f["key"] for f in item["fields"]] == ["value"]
    assert [a["id"] for a in item["actions"]] == ["send", "decline"]
    decline = {"id": item["id"], "ref": item["ref"], "action": "decline"}
    assert (await client.post("/v1/chamber/answer", json=decline, headers=AUTH)).status == 200
    assert fake.replies == [
        (
            "/api/openchamber/secret/answer",
            {"sessionId": SESSION, "callId": "toolu_5", "declined": True},
        )
    ]


async def test_a_session_finishing_while_avi_is_away_can_be_replied_to(fake, hub, client, away):
    fake.statuses[SESSION]["status"] = "busy"
    await _poll(hub)
    fake.statuses[SESSION]["status"] = "idle"
    fake.messages = [
        {"type": "idle"},
        {"type": "assistant", "content": [{"type": "text", "text": "All tests pass."}]},
    ]
    await _poll(hub)
    [item] = hub.listed()
    assert item["kind"] == "finished" and item["text"] == "All tests pass."
    reply = {
        "id": item["id"],
        "ref": item["ref"],
        "action": "reply",
        "values": {"reply": "Open the MR"},
    }
    assert (await client.post("/v1/chamber/answer", json=reply, headers=AUTH)).status == 200
    assert fake.replies == [
        (
            f"/api/openchamber/sessions/{SESSION}/send",
            {"directory": "/home/user/code/website", "prompt": "Open the MR"},
        )
    ]

    away["away"] = False  # at the laptop: no word of it
    fake.statuses[SESSION]["status"] = "busy"
    await _poll(hub)
    fake.statuses[SESSION]["status"] = "idle"
    await _poll(hub)
    assert hub.listed() == []


async def test_a_failure_is_told_even_at_the_laptop(fake, hub, away):
    away["away"] = False
    fake.outcome = "failed"
    fake.statuses[SESSION]["status"] = "busy"
    await _poll(hub)
    fake.statuses[SESSION]["status"] = "idle"
    await _poll(hub)
    assert [i["kind"] for i in hub.listed()] == ["failed"]


async def test_answered_elsewhere_clears_it_on_the_watch(fake, hub, told):
    fake.pending = {SESSION: {"permissions": [], "forms": [QUESTION], "pages": []}}
    await _poll(hub)
    fake.pending = {}
    await _poll(hub)
    assert hub.listed() == [] and told[-1] is None


async def test_out_of_reach_is_said(tmp_path):
    token = tmp_path / "token"
    token.write_text(TOKEN)

    async def never_away():
        return False

    hub = Chamber(OpenChamber(["http://127.0.0.1:9"], token), never_away)
    await _poll(hub)
    assert hub.reachable is False


async def test_the_connector_learns_whether_openchamber_is_connected(make, hub, state):
    for parts, has_it in (({}, False), ({"chamber_hub": hub}, True)):
        client = await make(**parts)
        found = await client.get("/v1/connector/connected", headers=connector(state))
        assert (await found.json())["openchamber"] is has_it


async def test_sessions_start_only_in_openchamber_projects(fake, hub, client, state):
    outside = {"directory": "/etc", "text": "hi"}
    start = "/v1/connector/chamber/sessions"
    assert (await client.post(start, json=outside, headers=connector(state))).status == 400
    inside = {"directory": "/home/user/code/website", "text": "Bump the deps"}
    assert (await client.post(start, json=inside, headers=connector(state))).status == 201
    assert fake.replies[-1] == (
        "/api/openchamber/sessions",
        {"directory": inside["directory"], "prompt": "Bump the deps"},
    )


def test_pages_that_arent_openui_are_unreadable():
    with pytest.raises(pages.Unreadable):
        pages.read("<html><body>hi</body></html>")
    # however malformed: a bad escape, nesting past recursion, options that aren't a list
    for source in (
        'root = Stack([Text("\\q")])',
        "root = " + "[" * 5000 + "]" * 5000,
        'root = Stack([c])\nc = Choice("a", 7)',
    ):
        with pytest.raises(pages.Unreadable):
            pages.read(source)


async def test_an_item_that_cant_be_read_keeps_none_of_the_rest_from_the_watch(tmp_path):
    async def never_away():
        return False

    hub = Chamber(OpenChamber(["http://127.0.0.1:9"], tmp_path / "token"), never_away)

    async def broken() -> dict:
        raise KeyError("data")

    async def fine() -> dict:
        return {"kind": "permission", "title": "Allow bash?", "fields": [], "actions": []}

    await hub._try_add("permission:1", broken())
    await hub._try_add("permission:2", fine())
    assert [i["title"] for i in hub.listed()] == ["Allow bash?"]


def test_a_multiple_choice_is_a_list():
    page = pages.read('root = Stack([c])\nc = Choice("tags", ["a", "b"], "Tags", true)')
    assert page["fields"][0]["type"] == "multi"
    assert pages.answer(page, {"tags": ["a", "b"]}, None)["summary"] == "Tags: a, b"


async def test_an_old_card_never_answers_a_newer_item_with_its_number(fake, hub, client):
    fake.pending = {SESSION: {"permissions": [], "forms": [QUESTION], "pages": []}}
    await _poll(hub)
    [old] = hub.listed()
    fake.pending = {}
    await _poll(hub)
    hub.board._next = old["id"]  # the next item gets the same number, as after a restart
    request = {"id": "per_9", "sessionID": SESSION, "action": "bash", "resources": ["git push"]}
    fake.pending = {SESSION: {"permissions": [request], "forms": [], "pages": []}}
    await _poll(hub)
    [new] = hub.listed()
    assert new["id"] == old["id"] and new["ref"] != old["ref"]
    stale = {"id": old["id"], "ref": old["ref"], "action": "once"}
    assert (await client.post("/v1/chamber/answer", json=stale, headers=AUTH)).status == 410
    assert fake.replies == []
    missing = {"id": new["id"], "action": "once"}
    assert (await client.post("/v1/chamber/answer", json=missing, headers=AUTH)).status == 400


async def test_a_full_list_makes_room_or_waits_and_the_server_keeps_answering(fake, hub, client):
    forms = [QUESTION | {"id": f"frm_{n}"} for n in range(105)]
    fake.pending = {SESSION: {"permissions": [], "forms": forms, "pages": []}}
    await _poll(hub)
    assert len(hub.listed()) == 99
    assert (await client.get("/health")).status == 200
    fake.pending = {SESSION: {"permissions": [], "forms": forms[5:], "pages": []}}
    await _poll(hub)
    assert len(hub.listed()) == 99  # the five answered made room for the five waiting


async def test_a_failed_read_of_a_finished_session_is_tried_again(fake, hub):
    fake.statuses[SESSION]["status"] = "busy"
    await _poll(hub)
    fake.statuses[SESSION]["status"] = "idle"
    real = hub.client.call

    async def failing(http, method, path, body=None):
        if path.endswith("/message?limit=10"):
            raise RuntimeError("OpenChamber answered 500")
        return await real(http, method, path, body)

    hub.client.call = failing
    # the rest of the poll goes on
    await _poll(hub)
    assert hub.listed() == []
    hub.client.call = real
    await _poll(hub)
    assert [i["kind"] for i in hub.listed()] == ["finished"]


async def test_a_write_without_an_answer_is_not_sent_again(tmp_path):
    hits = []

    async def slow(request):
        hits.append(request.path)
        await asyncio.sleep(1)
        return web.json_response({})

    app = web.Application()
    app.router.add_post("/api/x", slow)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    token = tmp_path / "token"
    token.write_text(TOKEN)
    client = OpenChamber([f"http://127.0.0.1:{port}", f"http://localhost:{port}"], token)
    async with aiohttp.ClientSession() as http:
        with pytest.raises(chamber.Unknown):
            await client.call(http, "POST", "/api/x", {}, timeout=0.2)
    await runner.cleanup()
    assert hits == ["/api/x"]


async def test_a_cut_off_answer_to_a_write_says_it_may_have_been_taken(tmp_path):
    async def truncated(request):
        response = web.StreamResponse(headers={"Content-Length": "100"})
        await response.prepare(request)
        await response.write(b'{"sent"')
        request.transport.close()
        return response

    app = web.Application()
    app.router.add_post("/api/x", truncated)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    token = tmp_path / "token"
    token.write_text(TOKEN)
    client = OpenChamber([f"http://127.0.0.1:{port}"], token)
    async with aiohttp.ClientSession() as http:
        with pytest.raises(chamber.Unknown):
            await client.call(http, "POST", "/api/x", {})
    await runner.cleanup()


async def test_a_finished_notice_with_no_room_waits_for_room(fake, hub):
    fake.statuses[SESSION]["status"] = "busy"
    await _poll(hub)
    forms = [QUESTION | {"id": f"frm_{n}"} for n in range(99)]
    fake.pending = {SESSION: {"permissions": [], "forms": forms, "pages": []}}
    fake.statuses[SESSION]["status"] = "idle"
    await _poll(hub)
    assert len(hub.listed()) == 99 and all(i["kind"] == "question" for i in hub.listed())
    fake.pending = {SESSION: {"permissions": [], "forms": forms[1:], "pages": []}}
    await _poll(hub)
    assert "finished" in [i["kind"] for i in hub.listed()]


async def test_a_dismissed_wait_on_the_laptop_stays_dismissed_until_it_ends(fake, hub, told):
    fake.statuses[SESSION]["status"] = "waiting"
    await _poll(hub)
    [item] = hub.listed()
    assert item["kind"] == "waiting"
    async with aiohttp.ClientSession() as http:
        assert await hub.answer(http, item["id"], item["ref"], "dismiss") == "dismissed"
    await _poll(hub)
    assert hub.listed() == []
    fake.statuses[SESSION]["status"] = "busy"
    await _poll(hub)
    fake.statuses[SESSION]["status"] = "waiting"
    await _poll(hub)
    assert [i["kind"] for i in hub.listed()] == ["waiting"]  # a new wait is told
