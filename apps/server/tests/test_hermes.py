"""The watch's runs, passed to a stand-in Hermes with Hermes's own key."""

import asyncio

import pytest
from aiohttp import web
from conftest import AUTH, pair

from bitty_server.hermes import Hermes

HERMES_KEY = "hermes-api-server-key"
SESSION = {"X-Hermes-Session-Key": "bitty-watch-1234"}


@pytest.fixture
async def hermes(aiohttp_server):
    seen = {"runs": [], "approvals": [], "last_event_ids": []}

    def checked(request):
        assert request.headers["Authorization"] == f"Bearer {HERMES_KEY}"

    async def run(request: web.Request) -> web.Response:
        checked(request)
        seen["runs"].append((request.headers["X-Hermes-Session-Key"], await request.json()))
        return web.json_response({"run_id": "run_1", "status": "started"}, status=202)

    async def status(request: web.Request) -> web.Response:
        checked(request)
        if request.match_info["run"] == "gone":
            return web.json_response({"error": "no such run"}, status=404)
        return web.json_response({"run_id": "run_1", "status": "completed", "output": "Hi."})

    async def events(request: web.Request) -> web.StreamResponse:
        checked(request)
        seen["last_event_ids"].append(request.headers.get("Last-Event-ID"))
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await response.prepare(request)
        for n, event in enumerate(("message.delta", "run.completed"), 1):
            await response.write(f"id: {n}\nevent: {event}\ndata: {{}}\n\n".encode())
            await asyncio.sleep(0.01)
        return response

    async def approval(request: web.Request) -> web.Response:
        checked(request)
        seen["approvals"].append(await request.json())
        return web.json_response({"resolved": 1})

    fake = web.Application()
    fake.router.add_post("/v1/runs", run)
    fake.router.add_get("/v1/runs/{run}", status)
    fake.router.add_get("/v1/runs/{run}/events", events)
    fake.router.add_post("/v1/runs/{run}/approval", approval)
    server = await aiohttp_server(fake)
    seen["url"] = str(server.make_url("")).rstrip("/")
    return seen


@pytest.fixture
async def client(make, hermes, tmp_path):
    key = tmp_path / "hermes_key"
    key.write_text(HERMES_KEY + "\n")
    return await make(assistant=Hermes(hermes["url"], key))


async def test_a_run_goes_to_hermes_with_hermes_s_key_never_the_watch_s(client, hermes):
    assert (await client.post("/v1/runs", json={"input": "hi"}, headers=SESSION)).status == 401
    response = await client.post("/v1/runs", json={"input": "hi"}, headers=AUTH | SESSION)
    assert response.status == 202
    assert (await response.json())["run_id"] == "run_1"
    assert hermes["runs"] == [("bitty-watch-1234", {"input": "hi"})]


async def test_only_the_watchs_own_conversations(client, hermes):
    for session in ("cli-12345", "", "bitty-watch-"):
        headers = AUTH | {"X-Hermes-Session-Key": session}
        assert (await client.post("/v1/runs", json={"input": "hi"}, headers=headers)).status == 400
    assert hermes["runs"] == []


async def started(client) -> None:
    """The watch starts run_1, which makes it the watch's."""
    assert (
        await client.post("/v1/runs", json={"input": "hi"}, headers=AUTH | SESSION)
    ).status == 202


async def test_events_stream_through_and_pick_up_where_they_stopped(client, hermes):
    await started(client)
    response = await client.get("/v1/runs/run_1/events", headers=AUTH | {"Last-Event-ID": "1"})
    assert response.status == 200
    assert response.headers["Content-Type"].startswith("text/event-stream")
    text = await response.text()
    assert "event: message.delta" in text and "event: run.completed" in text
    assert hermes["last_event_ids"] == ["1"]


async def test_a_runs_state_and_hermes_s_own_not_found(client):
    await started(client)
    done = await client.get("/v1/runs/run_1", headers=AUTH)
    assert (await done.json())["output"] == "Hi."
    assert (await client.get("/v1/runs/gone", headers=AUTH)).status == 404
    assert (await client.get("/v1/runs/..%2Fadmin", headers=AUTH)).status == 404


async def test_a_run_is_only_the_watch_s_that_started_it(client, hermes, watches):
    other = "another-paired-watch-key"
    pair(watches, other, "Another watch")
    theirs = {"Authorization": f"Bearer {other}"}
    await started(client)
    assert (await client.get("/v1/runs/run_1", headers=theirs)).status == 404
    assert (await client.get("/v1/runs/run_1/events", headers=theirs)).status == 404
    answer = {"request_id": "p1", "execution_generation": 1, "choice": "once"}
    assert (await client.post("/v1/runs/run_1/approval", json=answer, headers=theirs)).status == 404
    assert hermes["approvals"] == [] and hermes["last_event_ids"] == []


async def test_the_watch_never_approves_always(client, hermes):
    await started(client)
    for choice in ("always", "yes", None):
        answer = {"request_id": "p1", "execution_generation": 1, "choice": choice}
        assert (
            await client.post("/v1/runs/run_1/approval", json=answer, headers=AUTH)
        ).status == 400
    answer = {"request_id": "p1", "execution_generation": 1, "choice": "once"}
    assert (await client.post("/v1/runs/run_1/approval", json=answer, headers=AUTH)).status == 200
    assert hermes["approvals"] == [answer]


async def test_without_hermes_runs_say_so(make):
    client = await make()
    response = await client.post("/v1/runs", json={"input": "hi"}, headers=AUTH | SESSION)
    assert response.status == 503


async def test_hermes_refusing_this_servers_key_is_not_the_watchs_fault(
    make, aiohttp_server, tmp_path
):
    async def refuse(request):
        return web.json_response({"error": "invalid key"}, status=401)

    fake = web.Application()
    fake.router.add_post("/v1/runs", refuse)
    server = await aiohttp_server(fake)
    key = tmp_path / "hermes_key"
    key.write_text("a-wrong-key")
    client = await make(assistant=Hermes(str(server.make_url("")), key))
    response = await client.post("/v1/runs", json={"input": "hi"}, headers=AUTH | SESSION)
    assert response.status == 502
