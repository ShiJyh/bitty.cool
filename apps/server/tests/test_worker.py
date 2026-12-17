"""The watch's ears and voice on the worker, through this server, against a stand-in."""

from pathlib import Path

import pytest
from aiohttp import web
from conftest import AUTH as WATCH

from bitty_server import app as server
from bitty_server.worker import Worker

SPEECH_TOKEN = "n" * 32


@pytest.fixture
async def worker(aiohttp_server):
    heard = []

    def authorized(request):
        if request.headers.get("Authorization") != f"Bearer {SPEECH_TOKEN}":
            raise web.HTTPUnauthorized()

    async def hear(request):
        authorized(request)
        heard.append(await request.read())
        stand_in.asked.append(dict(request.query))
        return web.json_response({"text": "turn off the lights", "seconds": 1.0, "took": 0.2})

    async def say(request):
        authorized(request)
        given = await request.json()
        if given.get("voice") == "nobody":
            raise web.HTTPBadRequest(text="no voice 'nobody'")
        return web.Response(
            body=b"\x01\x00" * 240, content_type="audio/L16", headers={"X-Sample-Rate": "24000"}
        )

    async def voices(request):
        authorized(request)
        return web.json_response([{"id": "af_heart", "name": "Heart", "about": "American, warm"}])

    app = web.Application()
    app.router.add_post("/v1/hear", hear)
    app.router.add_post("/v1/say", say)
    app.router.add_get("/v1/voices", voices)
    stand_in = await aiohttp_server(app)
    stand_in.heard = heard
    stand_in.asked = []
    return stand_in


def _client(make, worker: Worker):
    return make(worker=worker)


@pytest.fixture
async def client(make, tmp_path: Path, worker):
    token = tmp_path / "worker_token"
    token.write_text(SPEECH_TOKEN + "\n")
    return await _client(make, Worker(str(worker.make_url("")), token))


async def test_only_the_watch_reaches_the_worker(client):
    assert (await client.get("/v1/voice/voices")).status == 401
    voices = await client.get("/v1/voice/voices", headers=WATCH)
    assert (await voices.json())[0]["id"] == "af_heart"


async def test_speech_streams_through_and_its_text_comes_back(client, worker):
    async def speech():
        for _ in range(3):
            yield b"\0\0" * 16_000

    heard = await client.post("/v1/voice/hear", data=speech(), headers=WATCH)
    assert heard.status == 200 and (await heard.json())["text"] == "turn off the lights"
    assert [len(h) for h in worker.heard] == [3 * 32_000]
    # in the user's languages, with her names spelled as they are
    assert worker.asked == [{"languages": "en", "names": "Bitty"}]
    client.server.app[server.SETTINGS].change_watch(
        {"second_language": "hi", "wake_words": ["Bitty", "Nova"]}
    )
    await client.post("/v1/voice/hear", data=b"\0\0" * 16_000, headers=WATCH)
    assert worker.asked[-1] == {"languages": "en,hi", "names": "Bitty,Nova"}


async def test_a_reply_comes_back_as_pcm_and_refusals_pass_on(client):
    said = await client.post(
        "/v1/voice/say", json={"text": "Done.", "voice": "af_heart"}, headers=WATCH
    )
    assert said.status == 200 and said.headers["X-Sample-Rate"] == "24000"
    assert len(await said.read()) == 480
    refused = await client.post(
        "/v1/voice/say", json={"text": "Done.", "voice": "nobody"}, headers=WATCH
    )
    assert refused.status == 400


async def test_the_console_learns_whether_it_answers_and_its_voices(client, tmp_path: Path):
    status = await client.server.app[server.WORKER].status()
    assert status == {
        "set_up": True,
        "reachable": True,
        "voices": [{"id": "af_heart", "name": "Heart", "about": "American, warm"}],
    }
    down = await Worker("http://127.0.0.1:9", tmp_path / "worker_token").status()
    assert down == {"set_up": True, "reachable": False, "voices": []}
    assert (await Worker(None, None).status())["set_up"] is False


async def test_without_the_worker_the_watch_is_told_to_do_it_itself(make, tmp_path: Path):
    token = tmp_path / "worker_token"
    token.write_text(SPEECH_TOKEN)
    unset = await _client(make, Worker(None, None))
    assert (await unset.post("/v1/voice/say", json={"text": "Hi"}, headers=WATCH)).status == 503
    down = await _client(make, Worker("http://127.0.0.1:9", token))
    assert (await down.post("/v1/voice/hear", data=b"\0\0" * 100, headers=WATCH)).status == 503
