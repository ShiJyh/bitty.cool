"""Commands without a model: the machines', Bitty's proposals and how they
run (by Hermes's plugin, through the connector), and Home Assistant's."""

import asyncio
from pathlib import Path

import aiohttp
import pytest
from aiohttp import web
from conftest import AUTH, connector

from bitty_server import app as server
from bitty_server import commands, home
from bitty_server.commands import Commands, Machine
from bitty_server.home import Home

MACHINES = [
    Machine("desktop", "desktop.example", "00:00:5e:00:53:01", ("the big pc",)),
    Machine("nas", "nas.example"),
]
PROPOSAL = {
    "phrases": ["printer status", "how far is the print"],
    "command": "printer-status --spoken",
    "description": "Says how far the print is and how long is left.",
}


@pytest.fixture
def store(state: Path) -> Path:
    return state / "commands.json"


@pytest.fixture
async def client(make, store):
    return await make(commands_=Commands(MACHINES, store))


async def plugin(client, state, reply: dict, ran: list) -> None:
    """Hermes's plugin: takes the next command and gives back `reply`."""
    asked = await client.get("/v1/connector/commands/next?wait=5", headers=connector(state))
    job = await asked.json()
    ran.append(job["command"])
    done = await client.post(
        f"/v1/connector/commands/{job['id']}/done", json=reply, headers=connector(state)
    )
    assert done.status == 200


async def test_commands_take_the_watch_key(client):
    assert (await client.get("/v1/commands")).status == 401
    for route in ("run", "approve", "remove"):
        response = await client.post(f"/v1/commands/{route}", json={"id": "wake desktop"})
        assert response.status == 401


async def test_the_watch_learns_what_it_can_say(client):
    listed = (await (await client.get("/v1/commands", headers=AUTH)).json())["commands"]
    by_id = {c["id"]: c["phrases"] for c in listed}
    # only a machine with a MAC can be woken
    assert set(by_id) == {"status desktop", "wake desktop", "status nas"}
    assert commands.said("Wake up the big PC!") in by_id["wake desktop"]
    assert commands.said("Is NAS up?") in by_id["status nas"]


def test_phrases_compare_as_the_watch_compares_them():
    assert commands.said("Wake PC 2.") == commands.said("wake pc2")
    # Commands.said on the watch gives the same for these (CommandsTest)
    assert commands.said("Hey Bitty, wake desktop please") == "wakedesktop"
    assert commands.said("please wake Desktop") == "wakedesktop"


async def test_waking_sends_the_magic_packet(client, monkeypatch):
    sent = []
    monkeypatch.setattr(commands, "wake", lambda mac, to: sent.append((mac, to)))
    response = await client.post("/v1/commands/run", json={"id": "wake desktop"}, headers=AUTH)
    assert (await response.json()) == {"reply": "Waking desktop."}
    assert sent == [("00:00:5e:00:53:01", "255.255.255.255")]


def test_a_machine_may_be_woken_through_its_own_networks_broadcast(tmp_path):
    machines = tmp_path / "machines.json"
    machines.write_text(
        '{"machines": [{"name": "desktop", "address": "192.0.2.5", '
        '"mac": "00:00:5e:00:53:01", "broadcast": "192.0.2.255"}, '
        '{"name": "nas", "address": "192.0.2.6"}]}'
    )
    desktop, nas = commands.load(machines)
    assert (desktop.broadcast, nas.broadcast) == ("192.0.2.255", "255.255.255.255")


async def test_status_says_whether_the_machine_answers(client, monkeypatch):
    async def down(address):
        return address != "nas.example"

    monkeypatch.setattr(commands, "up", down)
    response = await client.post("/v1/commands/run", json={"id": "status nas"}, headers=AUTH)
    assert (await response.json()) == {"reply": "nas isn't answering."}


async def test_a_command_there_isnt_is_not_found(client):
    for command in ("wake nas", "wake laptop", "reboot desktop", "custom printerstatus"):
        response = await client.post("/v1/commands/run", json={"id": command}, headers=AUTH)
        assert response.status == 404


async def test_a_proposal_runs_nothing_until_the_user_approves_it_then_runs_in_the_plugin(
    client, state
):
    response = await client.post(
        "/v1/connector/commands/propose", json=PROPOSAL, headers=connector(state)
    )
    assert response.status == 201
    command = (await response.json())["id"]
    listed = await (await client.get("/v1/commands", headers=AUTH)).json()
    assert command not in {c["id"] for c in listed["commands"]}
    assert [p["id"] for p in listed["proposals"]] == [command]
    run = {"json": {"id": command}, "headers": AUTH}
    assert (await client.post("/v1/commands/run", **run)).status == 404
    # the connector can't approve its own proposal
    approve = {"json": {"id": command}}
    assert (
        await client.post("/v1/connector/commands/approve", headers=connector(state), **approve)
    ).status == 404
    assert (await client.post("/v1/commands/approve", **run)).status == 200

    ran = []
    asked = asyncio.ensure_future(plugin(client, state, {"exit": 0, "out": "  45% done.  \n"}, ran))
    await asyncio.sleep(0.05)
    reply = await (await client.post("/v1/commands/run", **run)).json()
    await asked
    assert reply == {"reply": "45% done."}
    assert ran == [PROPOSAL["command"]]
    assert (await client.post("/v1/commands/remove", **run)).status == 200
    assert (await client.post("/v1/commands/run", **run)).status == 404


async def test_without_the_plugin_an_approved_command_says_so(client, store):
    first = Commands(MACHINES, store)
    command = first.propose(**PROPOSAL)["id"]
    first.approve(command)
    reply = await (await client.post("/v1/commands/run", json={"id": command}, headers=AUTH)).json()
    assert "isn't connected" in reply["reply"]


def test_what_bitty_says_of_a_command():
    assert commands.said_of({"exit": 0, "out": "  Printer is idle.  "}) == "Printer is idle."
    assert commands.said_of({"exit": 0, "out": ""}) == "Done."
    assert commands.said_of({"exit": 3, "err": "warming up\nnope\n"}) == "That didn't work: nope"
    assert commands.said_of({"exit": 3}) == "That didn't work: exit 3"
    assert "longer than" in commands.said_of({"timed_out": True})
    assert len(commands.said_of({"exit": 0, "out": "x" * 50_000})) == commands.MAX_REPLY


async def test_an_old_approval_doesnt_approve_a_new_proposal(client, state):
    propose = {"headers": connector(state)}
    first = (
        await (await client.post("/v1/connector/commands/propose", json=PROPOSAL, **propose)).json()
    )["id"]
    assert (
        await client.post("/v1/commands/remove", json={"id": first}, headers=AUTH)
    ).status == 200
    other = PROPOSAL | {"command": "something else entirely"}
    second = (
        await (await client.post("/v1/connector/commands/propose", json=other, **propose)).json()
    )["id"]
    assert second != first
    assert (
        await client.post("/v1/commands/approve", json={"id": first}, headers=AUTH)
    ).status == 404


async def test_a_command_turned_down_isnt_proposed_again(client, state):
    propose = {"json": PROPOSAL, "headers": connector(state)}
    first = (await (await client.post("/v1/connector/commands/propose", **propose)).json())["id"]
    await client.post("/v1/commands/remove", json={"id": first}, headers=AUTH)
    again = await client.post("/v1/connector/commands/propose", **propose)
    assert again.status == 409
    assert "turned" in await again.text()


async def test_a_proposal_cant_take_a_phrase_in_use_or_come_without_its_parts(client, state):
    propose = {"headers": connector(state)}
    assert (
        await client.post("/v1/connector/commands/propose", json=PROPOSAL, **propose)
    ).status == 201
    for phrases in (["Printer status!"], ["wake desktop"], ["please wake Desktop"]):
        clash = PROPOSAL | {"phrases": phrases}
        assert (
            await client.post("/v1/connector/commands/propose", json=clash, **propose)
        ).status == 409
    for bad in ({"phrases": []}, {"command": ""}, {"description": None}, {"phrases": ["?!"]}):
        assert (
            await client.post("/v1/connector/commands/propose", json=PROPOSAL | bad, **propose)
        ).status == 409


async def test_a_damaged_store_leaves_the_machines_and_runs_none_of_bittys(client, store, state):
    store.parent.mkdir(parents=True, exist_ok=True)
    store.write_text(
        '{"commands": [{"id": "custom x", "phrases": ["x"], "command": "rm -r /",'
        ' "description": "x", "state": "approve"}]}'
    )
    listed = await (await client.get("/v1/commands", headers=AUTH)).json()
    assert {c["id"] for c in listed["commands"]} == {"status desktop", "wake desktop", "status nas"}
    assert (
        await client.post("/v1/commands/run", json={"id": "custom x"}, headers=AUTH)
    ).status == 404
    response = await client.post(
        "/v1/connector/commands/propose", json=PROPOSAL, headers=connector(state)
    )
    assert response.status == 503
    store.write_text("{not json")
    assert (await client.get("/v1/commands", headers=AUTH)).status == 200
    assert store.read_text() == "{not json"


async def test_a_proposal_kept_is_answered_as_kept_whatever_telling_the_watch_did(
    client, state, monkeypatch
):
    async def stuck(*args):
        await asyncio.Event().wait()

    async def broken(*args):
        raise TimeoutError("the push service didn't answer")

    for telling in (stuck, broken):
        monkeypatch.setattr(client.server.app[server.PUSH], "send", telling)
        proposal = PROPOSAL | {
            "phrases": [f"printer {telling.__name__}"],
            "command": f"echo {telling.__name__}",
        }
        sent = client.post(
            "/v1/connector/commands/propose", json=proposal, headers=connector(state)
        )
        assert (await asyncio.wait_for(sent, 5)).status == 201


async def home_assistant(aiohttp_server, answers):
    """A stand-in Home Assistant whose assistant gives `answers` in turn."""
    asked = []

    async def process(request: web.Request) -> web.Response:
        asked.append((request.headers["Authorization"], await request.json()))
        return web.json_response(answers.pop(0))

    fake = web.Application()
    fake.router.add_post("/api/conversation/process", process)
    return await aiohttp_server(fake), asked


def said_back(kind, speech, code=None):
    answer = {"response_type": kind, "speech": {"plain": {"speech": speech}}}
    if code:
        answer["data"] = {"code": code}
    return {"response": answer}


async def test_home_commands_go_to_home_assistants_own_assistant(
    make, aiohttp_server, store, tmp_path
):
    ha, asked = await home_assistant(
        aiohttp_server,
        [
            said_back("action_done", "Turned off the light"),
            said_back("error", "Sorry, I couldn't understand that", "no_intent_match"),
            said_back("error", "Failed to turn off the light", "failed_to_handle"),
        ],
    )
    token = tmp_path / "ha_token"
    token.write_text("a-home-assistant-token\n")
    client = await make(
        commands_=Commands(MACHINES, store), home=Home(str(ha.make_url("/")), token)
    )
    listed = await (await client.get("/v1/commands", headers=AUTH)).json()
    assert "turnoff" in listed["home"]
    said = {"json": {"text": "Turn off the bedroom light"}, "headers": AUTH}
    assert (await (await client.post("/v1/commands/home", **said)).json()) == {
        "reply": "Turned off the light"
    }
    assert asked[0] == (
        "Bearer a-home-assistant-token",
        {
            "text": "Turn off the bedroom light",
            "language": "en",
            "agent_id": "conversation.home_assistant",
        },
    )
    # not understood: the watch asks Hermes
    assert (await client.post("/v1/commands/home", **said)).status == 404
    # tried and failed: said, never handed to Hermes to try again
    assert (await (await client.post("/v1/commands/home", **said)).json()) == {
        "reply": "Failed to turn off the light"
    }


async def test_a_home_command_with_no_answer_isnt_tried_again(
    aiohttp_server, tmp_path, monkeypatch
):
    async def slow(request: web.Request) -> web.Response:
        await asyncio.sleep(1)
        return web.json_response(said_back("action_done", "Turned off the light"))

    fake = web.Application()
    fake.router.add_post("/api/conversation/process", slow)
    ha = await aiohttp_server(fake)
    token = tmp_path / "ha_token"
    token.write_text("a-home-assistant-token")
    monkeypatch.setattr(home, "ASK_SECONDS", 0.2)
    async with aiohttp.ClientSession() as session:
        reply = await Home(str(ha.make_url("/")), token).ask(session, "turn off the bedroom light")
    # it may have acted: Bitty says she can't tell, and Hermes isn't asked
    assert reply == home.UNSURE


async def test_without_home_assistant_there_are_no_home_commands(client):
    listed = await (await client.get("/v1/commands", headers=AUTH)).json()
    assert listed["home"] == []
    response = await client.post(
        "/v1/commands/home", json={"text": "turn on the fan"}, headers=AUTH
    )
    assert response.status == 404


async def test_only_what_starts_like_a_home_command_goes_to_home_assistant(
    make, aiohttp_server, store, tmp_path
):
    asked = []

    async def process(request: web.Request) -> web.Response:
        asked.append((await request.json())["text"])
        return web.json_response(said_back("action_done", "Done"))

    fake = web.Application()
    fake.router.add_post("/api/conversation/process", process)
    ha = await aiohttp_server(fake)
    token = tmp_path / "ha_token"
    token.write_text("a-home-assistant-token")
    client = await make(
        commands_=Commands(MACHINES, store), home=Home(str(ha.make_url("/")), token)
    )
    for text in (
        "unlock the front door",
        "open the garage",
        "set the garage door to 100 percent",
        "turn off the alarm",
        "what time is it",
    ):
        assert (
            await client.post("/v1/commands/home", json={"text": text}, headers=AUTH)
        ).status == 404
    assert (
        await client.post("/v1/commands/home", json={"text": "Turn on the fan"}, headers=AUTH)
    ).status == 200
    assert asked == ["Turn on the fan"]
