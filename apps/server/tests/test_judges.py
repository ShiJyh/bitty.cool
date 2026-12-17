"""The night's judges: the environment's default, the console's list, their
keys, and the check through the worker."""

from pathlib import Path

import pytest
from aiohttp import web
from test_console import CHANGE, PASSWORD, log_in

from bitty_server import console
from bitty_server.judges import Judges, Refused
from bitty_server.settings import Settings
from bitty_server.worker import Worker

LOCAL = {"url": "http://192.0.2.5:8080/v1", "model": "small"}
HOSTED = {"url": "https://judge.example.com/v1", "model": "hosted-model"}


@pytest.fixture
def key_file(tmp_path: Path) -> Path:
    found = tmp_path / "judge_key"
    found.write_text("sk-from-the-environment\n")
    return found


def judges(state: Path, key_file: Path | None = None, url=LOCAL["url"] + "/") -> Judges:
    return Judges(
        Settings(state / "settings.json"), state / "judge_keys.json", url, "small", key_file
    )


def test_the_environment_gives_the_default_until_the_console_sets_a_list(state, key_file):
    found = judges(state, key_file)
    assert found.listed() == {"judges": [LOCAL | {"key": True}], "from": "environment"}
    assert found.for_worker() == [LOCAL | {"key": "sk-from-the-environment"}]
    # an empty list set on the console is the console's: no judge
    found.change([])
    assert found.listed() == {"judges": [], "from": "console"}
    assert judges(state, url=None).listed() == {"judges": [], "from": "console"}
    assert Judges(Settings(state / "other.json"), state / "keys.json").listed() == {
        "judges": [],
        "from": "environment",
    }


def test_a_typed_key_is_kept_apart_never_shown_and_dropped_with_its_judge(state, key_file):
    found = judges(state, key_file)
    listed = found.change([HOSTED | {"key": " sk-typed "}, LOCAL])
    # in order; the local one still has the environment's key
    assert listed["judges"] == [HOSTED | {"key": True}, LOCAL | {"key": True}]
    assert "sk-typed" not in (state / "settings.json").read_text()
    assert (state / "judge_keys.json").stat().st_mode & 0o777 == 0o600
    assert found.for_worker()[0]["key"] == "sk-typed"
    # left out, a key stays; "" drops it
    found.change([LOCAL, HOSTED])
    assert found.for_worker()[1]["key"] == "sk-typed"
    found.change([HOSTED | {"key": ""}])
    assert found.listed()["judges"] == [HOSTED | {"key": False}]
    # forgetting the environment's judge's key forgets it for good
    found.change([LOCAL | {"key": ""}])
    assert found.for_worker() == [LOCAL | {"key": None}]
    found.change([LOCAL])
    assert found.listed()["judges"] == [LOCAL | {"key": False}]
    # a judge taken off the list takes its key with it
    found.change([HOSTED | {"key": "sk-again"}])
    found.change([LOCAL])
    found.change([HOSTED])
    assert found.for_worker() == [HOSTED | {"key": None}]


@pytest.mark.parametrize(
    "given",
    [
        "http://192.0.2.5:8080/v1",
        [{"url": "file:///etc/passwd", "model": "small"}],
        [{"url": "http://192.0.2.5 /v1", "model": "small"}],
        [{"url": LOCAL["url"], "model": " "}],
        [{"url": LOCAL["url"], "model": "small", "key": 7}],
        [LOCAL] * 6,
    ],
)
def test_judges_that_cant_be_taken_are_refused(state, given):
    with pytest.raises(Refused):
        judges(state).change(given)


@pytest.fixture
async def worker(aiohttp_server, tmp_path):
    """A stand-in worker that checks judges: the local one answers."""
    seen = []

    async def check(request):
        asked = (await request.json())["judges"]
        seen.append(asked)
        return web.json_response(
            {"judges": [{"answers": j["url"] == LOCAL["url"], "model": True} for j in asked]}
        )

    app = web.Application()
    app.router.add_post("/v1/judges/check", check)
    server = await aiohttp_server(app)
    token = tmp_path / "worker_token"
    token.write_text("w" * 32)
    return Worker(str(server.make_url("")), token), seen


async def test_the_console_sets_the_judges_and_sees_whether_each_answers(
    make, tmp_path, state, worker, key_file
):
    password = tmp_path / "console_password"
    password.write_text(console.hash_password(PASSWORD))
    client = await make(
        sessions=console.Sessions(password), worker=worker[0], judges=judges(state, key_file)
    )
    assert (await client.get("/v1/console/judges")).status == 401
    logged = {"cookies": {console.COOKIE: await log_in(client)}}
    given = {"judges": [LOCAL, HOSTED | {"key": "sk-typed"}]}
    # a change needs the console's header
    assert (await client.post("/v1/console/judges", json=given, **logged)).status == 401
    changed = await client.post("/v1/console/judges", json=given, headers=CHANGE, **logged)
    assert (await changed.json())["judges"] == [LOCAL | {"key": True}, HOSTED | {"key": True}]
    assert "sk-" not in await (await client.get("/v1/console/judges", **logged)).text()
    bad = {"judges": [{"url": "ftp://x", "model": "m"}]}
    refused = await client.post("/v1/console/judges", json=bad, headers=CHANGE, **logged)
    assert refused.status == 400
    checked = await (await client.get("/v1/console/judges/check", **logged)).json()
    assert [j["answers"] for j in checked["judges"]] == [True, False]
    # the worker is asked with the keys: it's what calls the judges
    assert [j["key"] for j in worker[1][-1]] == ["sk-from-the-environment", "sk-typed"]


async def test_without_a_worker_the_judges_cant_be_checked(make, tmp_path, state):
    password = tmp_path / "console_password"
    password.write_text(console.hash_password(PASSWORD))
    client = await make(sessions=console.Sessions(password), judges=judges(state))
    logged = {"cookies": {console.COOKIE: await log_in(client)}}
    assert (await client.get("/v1/console/judges/check", **logged)).status == 503
