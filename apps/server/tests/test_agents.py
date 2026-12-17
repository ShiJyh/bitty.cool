"""Claude Code and Codex through a computer's hook: what it posts reaches the
watch's list beside OpenChamber's, and the user's answer reaches the hook."""

import asyncio
import os
import stat
from pathlib import Path

import pytest
from conftest import AUTH, connector
from test_console import CHANGE, PASSWORD, log_in

from bitty_server import agents, console
from bitty_server.agents import Agents, Computers
from bitty_server.chamber import Chamber, OpenChamber


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def hub(state: Path, clock) -> Agents:
    return Agents(Computers(state / "computers.json"), clock)


@pytest.fixture
async def client(make, hub):
    return await make(agents=hub)


def computer(hub: Agents, name: str = "Studio") -> dict:
    """A computer connected as the console does it, and its header."""
    made = hub.computers.make(name)
    return {"Authorization": f"Bearer {made['token']}"}


BASH = {
    "harness": "claude-code",
    "computer": "studio",
    "kind": "permission",
    "session": {"id": "4f1c-session", "cwd": "/home/user/code/website"},
    "tool": "Bash",
    "input": {"command": "rm -rf build", "description": "Clean the build"},
}
QUESTION = {
    "harness": "claude-code",
    "kind": "question",
    "session": {"id": "4f1c-session", "cwd": "/home/user/code/website"},
    "tool": "AskUserQuestion",
    "questions": [
        {
            "question": "Which colour?",
            "header": "Colour",
            "options": [
                {"label": "Red", "description": "Warm"},
                {"label": "Blue", "description": "Cool"},
            ],
            "multiSelect": False,
        },
        {
            "question": "Which sizes?",
            "header": "Sizes",
            "options": [{"label": "S", "description": ""}, {"label": "L", "description": ""}],
            "multiSelect": True,
        },
    ],
}


async def _listed(client) -> list[dict]:
    response = await client.get("/v1/chamber", headers=AUTH)
    assert response.status == 200
    return (await response.json())["items"]


async def _answer(client, item: dict, action: str, values: dict | None = None, headers=AUTH):
    answer = {"id": item["id"], "ref": item["ref"], "action": action, "values": values or {}}
    path = "/v1/chamber/answer" if headers is AUTH else "/v1/connector/chamber/answer"
    return await client.post(path, json=answer, headers=headers)


async def test_a_permission_reaches_the_watch_and_its_answer_the_hook(client, hub):
    mine = computer(hub)
    posted = await client.post("/v1/agent/ask", json=BASH, headers=mine)
    assert posted.status == 201
    ref = (await posted.json())["ref"]
    [item] = await _listed(client)
    assert item["kind"] == "permission" and item["title"] == "Allow Bash?"
    assert (item["harness"], item["computer"]) == ("Claude Code", "Studio (studio)")
    assert item["session"]["project"] == "website"
    assert item["text"].startswith("rm -rf build\nClean the build")
    # never always, never for the session: this one call, or the computer's own prompt
    assert [a["id"] for a in item["actions"]] == ["once", "reject", "laptop"]
    assert not any(k.startswith("_") for k in item)

    polled = await client.get(f"/v1/agent/ask/{ref}?wait=0", headers=mine)
    assert polled.status == 204
    waiting = asyncio.create_task(client.get(f"/v1/agent/ask/{ref}?wait=10", headers=mine))
    await asyncio.sleep(0.05)
    assert (await _answer(client, item, "once")).status == 200
    answered = await waiting
    assert answered.status == 200
    assert await answered.json() == {"action": "once", "values": {}}
    assert await _listed(client) == []
    # a poll cut off on the way gets the answer again
    again = await client.get(f"/v1/agent/ask/{ref}?wait=0", headers=mine)
    assert await again.json() == {"action": "once", "values": {}}
    assert (await _answer(client, item, "once")).status == 410


async def test_only_a_computers_own_token_posts_and_only_its_own_items_are_read(client, hub, state):
    body = BASH
    assert (await client.post("/v1/agent/ask", json=body)).status == 401
    assert (await client.post("/v1/agent/ask", json=body, headers=AUTH)).status == 401
    assert (await client.post("/v1/agent/ask", json=body, headers=connector(state))).status == 401
    mine, theirs = computer(hub, "Studio"), computer(hub, "Laptop")
    ref = (await (await client.post("/v1/agent/ask", json=body, headers=mine)).json())["ref"]
    assert (await client.get(f"/v1/agent/ask/{ref}?wait=0", headers=theirs)).status == 410
    # a computer posts and waits; it never answers
    [item] = await _listed(client)
    answer = {"id": item["id"], "ref": item["ref"], "action": "once", "values": {}}
    assert (await client.post("/v1/chamber/answer", json=answer, headers=mine)).status == 401


async def test_the_token_is_shown_once_and_kept_as_its_digest(make, hub, state):
    client = await make(agents=hub, sessions=console.Sessions(None))
    made = hub.computers.make("Studio")
    kept = (state / "computers.json").read_text()
    assert made["token"] not in kept and agents._digest(made["token"]) in kept
    assert stat.S_IMODE(os.stat(state / "computers.json").st_mode) == 0o600
    assert "token" not in hub.computers.listed()[0] and "digest" not in hub.computers.listed()[0]
    assert (await client.get("/v1/console/computers")).status == 401


@pytest.fixture
async def console_client(make, tmp_path, hub):
    password = tmp_path / "console_password"
    password.write_text(console.hash_password(PASSWORD))
    return await make(sessions=console.Sessions(password), agents=hub)


async def test_a_computer_is_connected_and_revoked_on_the_console(console_client, hub):
    client = console_client
    cookies = {console.COOKIE: await log_in(client)}
    made = await client.post(
        "/v1/console/computers", json={"name": "Studio"}, cookies=cookies, headers=CHANGE
    )
    assert made.status == 201
    made = await made.json()
    assert made["token"].startswith("bat_") and made["name"] == "Studio"
    listed = await (await client.get("/v1/console/computers", cookies=cookies)).json()
    assert [c["name"] for c in listed["computers"]] == ["Studio"]
    assert "token" not in listed["computers"][0]
    hello = await (await client.get("/v1/hello", headers=AUTH)).json()
    assert hello["connected"]["agents"] is True and hello["connected"]["openchamber"] is False

    mine = {"Authorization": f"Bearer {made['token']}"}
    assert (await client.post("/v1/agent/ask", json=BASH, headers=mine)).status == 201
    assert len(await _listed(client)) == 1
    forget = await client.post(
        f"/v1/console/computers/{made['id']}",
        json={"forget": True},
        cookies=cookies,
        headers=CHANGE,
    )
    assert forget.status == 200
    assert (await client.post("/v1/agent/ask", json=BASH, headers=mine)).status == 401
    # what it posted went with it
    assert (await client.get("/v1/chamber", headers=AUTH)).status == 503


async def test_nothing_connected_is_said(make):
    client = await make()
    assert (await client.get("/v1/chamber", headers=AUTH)).status == 503
    hello = await (await client.get("/v1/hello", headers=AUTH)).json()
    assert hello["connected"]["agents"] is False


async def test_a_question_is_answered_with_labels(client, hub):
    mine = computer(hub)
    ref = (await (await client.post("/v1/agent/ask", json=QUESTION, headers=mine)).json())["ref"]
    [item] = await _listed(client)
    one, several = item["fields"]
    assert (one["label"], one["type"], one["custom"]) == ("Which colour?", "choice", True)
    assert [o["label"] for o in one["options"]] == ["Red", "Blue"]
    assert (several["type"], several["custom"]) == ("multi", False)
    assert [a["id"] for a in item["actions"]] == ["send", "laptop"]
    # each question needs its answer; a choice of several, only its options
    assert (await _answer(client, item, "send", {"q0": "Red"})).status == 400
    bad = {"q0": "Red", "q1": ["S", "XL"]}
    assert (await _answer(client, item, "send", bad)).status == 400
    good = {"q0": "Teal, please", "q1": ["S", "L"]}
    assert (await _answer(client, item, "send", good)).status == 200
    polled = await client.get(f"/v1/agent/ask/{ref}?wait=0", headers=mine)
    assert await polled.json() == {
        "action": "send",
        "values": {"q0": "Teal, please", "q1": ["S", "L"]},
    }


async def test_on_the_computer_gives_no_decision(client, hub):
    mine = computer(hub)
    ref = (await (await client.post("/v1/agent/ask", json=BASH, headers=mine)).json())["ref"]
    [item] = await _listed(client)
    response = await _answer(client, item, "laptop")
    assert (await response.json())["done"] == "left for the computer"
    polled = await client.get(f"/v1/agent/ask/{ref}?wait=0", headers=mine)
    assert await polled.json() == {"action": "laptop", "values": {}}


async def test_the_connector_may_deny_but_never_allow(client, hub, state):
    computer(hub)
    await client.post("/v1/agent/ask", json=BASH, headers=computer(hub, "Other"))
    listed = await client.get("/v1/connector/chamber/items", headers=connector(state))
    [item] = (await listed.json())["items"]
    assert (await _answer(client, item, "once", headers=connector(state))).status == 403
    assert (await _answer(client, item, "reject", headers=connector(state))).status == 200


async def test_a_hook_that_stops_polling_leaves_the_watch(client, hub, clock):
    mine = computer(hub)
    ref = (await (await client.post("/v1/agent/ask", json=BASH, headers=mine)).json())["ref"]
    [item] = await _listed(client)
    clock.now += agents.HEARTBEAT_SECONDS - 1
    await hub.sweep()
    assert len(await _listed(client)) == 1
    clock.now += 2
    await hub.sweep()
    assert await _listed(client) == []
    assert (await client.get(f"/v1/agent/ask/{ref}?wait=0", headers=mine)).status == 410
    assert (await _answer(client, item, "once")).status == 410


async def test_what_no_hook_waits_for_is_forgotten_not_kept(client, hub, clock):
    # a hook killed without withdrawing: its ask leaves the watch, and then
    # memory, rather than staying (and being swept again) for ever
    mine = computer(hub)
    ref = (await (await client.post("/v1/agent/ask", json=BASH, headers=mine)).json())["ref"]
    clock.now += agents.HEARTBEAT_SECONDS + 1
    await hub.sweep()
    await hub.sweep()
    assert hub._asks == {}
    assert (await client.get(f"/v1/agent/ask/{ref}?wait=0", headers=mine)).status == 410


async def test_an_answered_ask_is_no_longer_one_of_the_computers_waiting(client, hub):
    mine = computer(hub)
    for _ in range(agents.PER_COMPUTER):
        assert (await client.post("/v1/agent/ask", json=BASH, headers=mine)).status == 201
    item = (await _listed(client))[0]
    assert (await _answer(client, item, "once")).status == 200
    # its answer waits for the hook's poll, but it takes no room
    assert (await client.post("/v1/agent/ask", json=BASH, headers=mine)).status == 201


async def test_an_answer_to_a_hook_gone_quiet_is_refused(client, hub, clock):
    mine = computer(hub)
    await client.post("/v1/agent/ask", json=BASH, headers=mine)
    [item] = await _listed(client)
    clock.now += agents.HEARTBEAT_SECONDS + 1  # before the sweep has seen it
    assert (await _answer(client, item, "once")).status == 410
    assert await _listed(client) == []


async def test_a_hook_that_ends_withdraws_it(client, hub):
    mine = computer(hub)
    ref = (await (await client.post("/v1/agent/ask", json=BASH, headers=mine)).json())["ref"]
    waiting = asyncio.create_task(client.get(f"/v1/agent/ask/{ref}?wait=10", headers=mine))
    await asyncio.sleep(0.05)
    assert (await client.delete(f"/v1/agent/ask/{ref}", headers=mine)).status == 204
    assert (await waiting).status == 410
    assert await _listed(client) == []


async def test_a_finished_turn_is_told_until_dismissed_or_the_session_asks_again(
    client, hub, clock
):
    mine = computer(hub)
    finished = {
        "harness": "codex",
        "kind": "finished",
        "session": {"id": "s-2", "cwd": "/home/user/code/api"},
        "message": "Tests pass.\x1b[2J",
    }
    await client.post("/v1/agent/ask", json=finished, headers=mine)
    [item] = await _listed(client)
    assert (item["harness"], item["title"], item["text"]) == (
        "Codex",
        "Done",
        "Tests pass.\\x1b[2J",
    )
    assert [a["id"] for a in item["actions"]] == ["dismiss"]
    clock.now += agents.HEARTBEAT_SECONDS * 10  # no hook polls for a notice
    await hub.sweep()
    assert len(await _listed(client)) == 1
    asked = BASH | {"harness": "codex", "session": {"id": "s-2", "cwd": "/home/user/code/api"}}
    await client.post("/v1/agent/ask", json=asked, headers=mine)
    assert [i["kind"] for i in await _listed(client)] == ["permission"]
    await client.post("/v1/agent/ask", json=finished, headers=mine)
    notice = next(i for i in await _listed(client) if i["kind"] == "finished")
    assert (await (await _answer(client, notice, "dismiss")).json())["done"] == "dismissed"


async def test_a_command_too_long_to_show_is_never_allowed_from_the_watch(client, hub):
    mine = computer(hub)
    long = BASH | {"input": {"command": "echo " + "x" * agents.MAX_COMMAND}}
    await client.post("/v1/agent/ask", json=long, headers=mine)
    [item] = await _listed(client)
    assert [a["id"] for a in item["actions"]] == ["reject", "laptop"]
    assert (await _answer(client, item, "once")).status == 400


async def test_a_command_cut_on_the_computer_is_never_allowed_from_the_watch(client, hub):
    mine = computer(hub)
    argv = ["rm", "-rf"] + [f"build/{n}" for n in range(48)]
    for body in (
        # as bitty-agent sends a 51-argument command: its last argument dropped
        BASH | {"harness": "codex", "input": {"cmd": [*argv, "…"]}},
        # one argument cut short
        BASH | {"input": {"command": "echo " + "x" * 600 + "…"}},
        # the hook says so, whatever the command looks like
        BASH | {"clipped": True},
    ):
        assert (await client.post("/v1/agent/ask", json=body, headers=mine)).status == 201
        [item] = await _listed(client)
        assert [a["id"] for a in item["actions"]] == ["reject", "laptop"]
        assert (await _answer(client, item, "once")).status == 400
        assert (await _answer(client, item, "reject")).status == 200


async def test_what_doesnt_fit_is_refused(client, hub):
    mine = computer(hub)
    for body in (
        BASH | {"harness": "Not An Id!"},
        BASH | {"harness": None},
        BASH | {"kind": "always"},
        QUESTION | {"questions": []},
        QUESTION | {"questions": [{"options": []}]},
    ):
        assert (await client.post("/v1/agent/ask", json=body, headers=mine)).status == 400
    assert (await client.get("/v1/agent/ask/x?wait=soon", headers=mine)).status == 400


async def test_any_agent_may_ask_by_its_own_name(client, hub):
    mine = computer(hub)
    posted = await client.post(
        "/v1/agent/ask", json=BASH | {"harness": "aider", "harness_name": "Aider"}, headers=mine
    )
    assert posted.status == 201
    unnamed = BASH | {"harness": "my-agent", "session": {"id": "s-9", "cwd": "/tmp"}}
    assert (await client.post("/v1/agent/ask", json=unnamed, headers=mine)).status == 201
    # Bitty's own names for the harnesses it knows stand, whatever a hook says
    known = BASH | {"harness_name": "Something else", "session": {"id": "s-3", "cwd": "/tmp"}}
    await client.post("/v1/agent/ask", json=known, headers=mine)
    assert sorted(i["harness"] for i in await _listed(client)) == [
        "Aider",
        "Claude Code",
        "my-agent",
    ]


async def test_an_agent_cant_pass_for_one_of_bittys_sources(client, hub):
    mine = computer(hub)
    for name in ("OpenChamber", "claude code", "Hermes", "Open\u200bChamber", "Open-Chamber"):
        posing = BASH | {"harness": "my-agent", "harness_name": name}
        assert (await client.post("/v1/agent/ask", json=posing, headers=mine)).status == 400
    # nor by its id, when it gives no name
    posing = BASH | {"harness": "openchamber"}
    assert (await client.post("/v1/agent/ask", json=posing, headers=mine)).status == 400
    # an id shown as the name is held to the same one short line
    long_id = BASH | {"harness": "a" * 32, "session": {"id": "s-long", "cwd": "/tmp"}}
    posted = await client.post("/v1/agent/ask", json=long_id, headers=mine)
    [shown] = await _listed(client)
    assert len(shown["harness"]) <= 24
    await client.delete(f"/v1/agent/ask/{(await posted.json())['ref']}", headers=mine)
    # one line, cut short: the computer named on the console still shows
    sneaky = BASH | {"harness": "my-agent", "harness_name": "Mine\non Work\ton Office" + "x" * 40}
    assert (await client.post("/v1/agent/ask", json=sneaky, headers=mine)).status == 201
    [item] = await _listed(client)
    assert "\n" not in item["harness"] and "\t" not in item["harness"]
    assert item["harness"].startswith("Mine on Work on Office") and len(item["harness"]) <= 24


async def test_another_agents_turn_in_the_same_session_leaves_a_notice_be(client, hub):
    mine = computer(hub)
    done = BASH | {"harness": "codex", "kind": "finished", "message": "Tests pass."}
    await client.post("/v1/agent/ask", json=done, headers=mine)
    # another agent on this computer, by chance with the same session id
    other = BASH | {"harness": "my-agent", "harness_name": "Mine"}
    await client.post("/v1/agent/ask", json=other, headers=mine)
    assert sorted(i["harness"] for i in await _listed(client)) == ["Codex", "Mine"]


async def test_one_computer_cant_take_every_number(client, hub):
    mine = computer(hub)
    for _ in range(agents.PER_COMPUTER):
        assert (await client.post("/v1/agent/ask", json=BASH, headers=mine)).status == 201
    assert (await client.post("/v1/agent/ask", json=BASH, headers=mine)).status == 503


async def test_openchambers_items_and_the_computers_share_one_numbering(make, hub, tmp_path):
    async def never_away():
        return False

    chamber = Chamber(OpenChamber(["http://127.0.0.1:9"], tmp_path / "token"), never_away)
    client = await make(agents=hub, chamber_hub=chamber)
    await chamber._add(
        "permission:1", {"kind": "permission", "title": "Allow bash?", "fields": [], "actions": []}
    )
    await client.post("/v1/agent/ask", json=BASH, headers=computer(hub))
    listed = await _listed(client)
    assert [i["harness"] for i in listed] == ["OpenChamber", "Claude Code"]
    assert len({i["id"] for i in listed}) == 2
    # the answer goes to the source that holds the item
    agent_item = listed[1]
    assert (await (await _answer(client, agent_item, "reject")).json())["done"] == "denied"
    assert [i["harness"] for i in await _listed(client)] == ["OpenChamber"]
