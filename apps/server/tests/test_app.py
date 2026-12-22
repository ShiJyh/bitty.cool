"""Who gets in where, pairing, what a watch is told, messages to the watches,
and what they record."""

import asyncio
from types import SimpleNamespace

import pytest
from conftest import AUTH, KEY, connector

from bitty_server import app as server
from bitty_server.watches import Watches, digest

CHANGE = {"X-Bitty-Console": "1"}


async def test_everything_but_health_takes_a_paired_watchs_key(make):
    client = await make()
    assert (await client.get("/health")).status == 200
    assert (await client.get("/v1/hello")).status == 401
    wrong = {"Authorization": "Bearer not-the-key-of-any-watch"}
    assert (await client.get("/v1/hello", headers=wrong)).status == 401
    assert (await client.get("/v1/hello", headers=AUTH)).status == 200


async def test_the_connector_and_a_watch_each_get_only_their_own_routes(make, state):
    client = await make()
    note = {"json": {"text": "Hi"}}
    assert (await client.post("/v1/connector/notify", headers=AUTH, **note)).status == 401
    assert (await client.post("/v1/connector/notify", **note)).status == 401
    # the connector's token is no watch's key
    assert (await client.get("/v1/hello", headers=connector(state))).status == 401
    # past the guard: push just isn't set up here
    assert (
        await client.post("/v1/connector/notify", headers=connector(state), **note)
    ).status == 503


async def test_pairing_is_closed_until_the_console_opens_it_and_the_code_is_typed(
    aiohttp_client, state
):
    watches = Watches(state / "watches.json")
    client = await aiohttp_client(server.make_app(state_dir=state, watches=watches))
    key = "a-new-watch-makes-its-own-key"
    ask = {"name": "Galaxy Watch", "key_sha256": digest(key)}
    assert (await client.post("/v1/pair", json=ask)).status == 403
    watches.open()
    asked = await (await client.post("/v1/pair", json=ask)).json()
    code = asked["code"]
    assert len(code) == 6 and code.isdigit()
    # asking again shows the same code
    assert (await (await client.post("/v1/pair", json=ask)).json())["code"] == code
    polling = {"Authorization": f"Bearer {key}"}
    assert (await (await client.get("/v1/pair/status", headers=polling)).json()) == {
        "paired": False
    }
    assert (await client.get("/v1/hello", headers=polling)).status == 401
    # the console sees who asks, and types the code
    [waiting] = watches.window()["pending"]
    assert waiting["name"] == "Galaxy Watch" and waiting["address"]
    with pytest.raises(ValueError):
        watches.approve("000000" if code != "000000" else "111111")
    watches.approve(code)
    assert (await (await client.get("/v1/pair/status", headers=polling)).json()) == {"paired": True}
    assert (await client.get("/v1/hello", headers=polling)).status == 200
    # the key never came back; only its digest is kept
    assert key not in (state / "watches.json").read_text()
    # the watch it was opened for is in: pairing closes behind it
    another = {"name": "Not mine", "key_sha256": digest("someone-elses-watch-key")}
    assert (await client.post("/v1/pair", json=another)).status == 403


async def test_an_adb_pass_pairs_once_without_a_code(make, watches):
    client = await make()
    token = watches.adb_pass()
    ask = {
        "name": "Dev watch",
        "key_sha256": digest("a-key-made-on-a-dev-watch"),
        "adb_pass": token,
    }
    assert (await (await client.post("/v1/pair", json=ask)).json()) == {"paired": True}
    again = ask | {"key_sha256": digest("another-key-on-another-watch")}
    assert (await client.post("/v1/pair", json=again)).status == 400


async def test_a_forgotten_watch_is_out_at_once(make, watches):
    client = await make()
    assert (await client.get("/v1/hello", headers=AUTH)).status == 200
    [watch] = watches.listed()
    assert watches.forget(watch["id"])
    assert (await client.get("/v1/hello", headers=AUTH)).status == 401


def test_pending_requests_are_capped_and_go_when_pairing_closes(state):
    watches = Watches(state / "watches.json")
    watches.open()
    for n in range(3):
        watches.request("w", digest(f"key-number-{n:02d}-of-many"), "192.0.2.1")
    # one address can't take every place
    with pytest.raises(Exception, match="too many watches from here"):
        watches.request("w", digest("one-key-too-many-here"), "192.0.2.1")
    for n in range(3, 10):
        watches.request("w", digest(f"key-number-{n:02d}-of-many"), f"192.0.2.{n}")
    with pytest.raises(Exception, match="too many"):
        watches.request("w", digest("one-key-too-many-here"), "192.0.2.99")
    watches.close()
    assert watches.window() == {"open_until": None, "pending": []}


async def test_the_console_pairs_a_watch_by_its_code(aiohttp_client, state, tmp_path):
    from bitty_server import console

    password = tmp_path / "console_password"
    password.write_text(console.hash_password("a long console password"))
    watches = Watches(state / "watches.json")
    client = await aiohttp_client(
        server.make_app(state_dir=state, watches=watches, sessions=console.Sessions(password))
    )
    login = await client.post("/v1/console/login", json={"password": "a long console password"})
    cookies = {console.COOKIE: login.cookies[console.COOKIE].value}
    opened = await client.post(
        "/v1/console/watches/pairing", json={"open": True}, cookies=cookies, headers=CHANGE
    )
    assert (await opened.json())["open_until"]
    code = (
        await (await client.post("/v1/pair", json={"name": "W", "key_sha256": digest(KEY)})).json()
    )["code"]
    approved = await client.post(
        "/v1/console/watches/pairing", json={"approve": code}, cookies=cookies, headers=CHANGE
    )
    watch = (await approved.json())["paired"]["id"]
    listed = await (await client.get("/v1/console/watches", cookies=cookies)).json()
    assert [w["id"] for w in listed["watches"]] == [watch]
    assert "key" not in listed["watches"][0]
    forget = await client.post(
        f"/v1/console/watches/{watch}", json={"forget": True}, cookies=cookies, headers=CHANGE
    )
    assert forget.status == 200
    assert (await client.get("/v1/hello", headers=AUTH)).status == 401


async def test_hello_says_whats_connected(make):
    client = await make()
    told = await (await client.get("/v1/hello", headers=AUTH)).json()
    assert told["protocols"] == server.PROTOCOLS
    assert told["connected"]["hermes"] is False and told["connected"]["openchamber"] is False
    # no key to sign pushes with here (the server makes one when it starts)
    assert told["push"] is None


async def test_a_watch_sends_what_it_recorded_into_its_own_folder(make, state, watches):
    client = await make(database=object())
    [watch] = watches.listed()
    piece = b"OggS" + b"\0" * 5000
    route = "/v1/ambient/1796000000000.ogg"
    assert (await client.put(route, data=piece)).status == 401
    assert (
        await client.put(route, data=piece, headers=AUTH | {"X-Bitty-Battery": "87"})
    ).status == 201
    folder = state / "ambient"
    assert (folder / "incoming" / watch["id"] / "1796000000000.ogg").read_bytes() == piece
    assert (folder / "battery.log").read_text().split()[1:] == ["1796000000000.ogg", "87"]
    # sent again (the watch didn't hear back): kept once
    assert (await client.put(route, data=piece, headers=AUTH)).status == 200
    # with what listening did, kept beside the battery; anything else isn't
    # as a watch sends it, with what came of each call by her name
    counts = (
        "heard=600 voice=40 kept=45 spotted=10 fired=1 worker=1"
        " toher=1 named=0 noname=0 unheard=0 notthem=0"
    )
    for listening in (counts, "heard=600; rm -rf /", "said=hello there"):
        await client.put(
            "/v1/ambient/1796000600000.ogg",
            data=piece,
            headers=AUTH | {"X-Bitty-Battery": "80", "X-Bitty-Listening": listening},
        )
        (folder / "incoming" / watch["id"] / "1796000600000.ogg").unlink()
    lines = (folder / "battery.log").read_text().splitlines()
    assert [line.split()[3:] for line in lines[1:]] == [counts.split(), [], []]
    for bad in ("../evil.ogg", "1796000000000.wav", "17960000.ogg"):
        response = await client.put(f"/v1/ambient/{bad}", data=piece, headers=AUTH)
        assert response.status in (400, 404)


async def test_a_piece_too_big_is_refused_and_not_kept(make, state, monkeypatch):
    monkeypatch.setattr(server, "MAX_PIECE", 1000)
    client = await make(database=object())
    response = await client.put("/v1/ambient/1796000000000.ogg", data=b"x" * 5000, headers=AUTH)
    assert response.status == 413
    assert list((state / "ambient" / "incoming").glob("*/*")) == []


async def test_a_piece_sent_twice_at_once_is_kept_once_and_whole(make, state, watches):
    client = await make(database=object())
    [watch] = watches.listed()
    first, second = b"OggS" + b"a" * 300_000, b"OggS" + b"b" * 300_000
    route = "/v1/ambient/1796000000000.ogg"
    answers = await asyncio.gather(
        client.put(route, data=first, headers=AUTH), client.put(route, data=second, headers=AUTH)
    )
    assert sorted(a.status for a in answers) == [200, 201]
    folder = state / "ambient" / "incoming" / watch["id"]
    assert (folder / "1796000000000.ogg").read_bytes() in (first, second)
    # nothing half-written left beside it
    assert [p.name for p in folder.iterdir()] == ["1796000000000.ogg"]


async def test_a_token_too_short_to_be_ours_lets_no_one_in(state):
    (state).mkdir(parents=True)
    (state / "connector_token").write_text("\n")
    with pytest.raises(RuntimeError, match="no token"):
        server.make_app(state_dir=state)


async def test_bodies_read_whole_are_bounded(make):
    client = await make()
    big = {"name": "w", "key_sha256": "0" * 64, "pad": "x" * (2 * 1024 * 1024)}
    assert (await client.post("/v1/pair", json=big)).status == 413


async def test_without_the_database_pieces_are_refused(make):
    client = await make()
    response = await client.put("/v1/ambient/1796000000000.ogg", data=b"OggS", headers=AUTH)
    assert response.status == 503


def test_a_trusted_proxy_alone_may_say_who_is_behind_it():
    from bitty_server import console

    sessions = console.Sessions(None, ["172.18.0.0/16"], "X-Forwarded-For")
    behind = SimpleNamespace(
        remote="172.18.0.2", headers={"X-Forwarded-For": "203.0.113.9, 198.51.100.7"}
    )
    # the address the proxy itself added: the last
    assert console.address(behind, sessions) == "198.51.100.7"
    outside = SimpleNamespace(remote="203.0.113.50", headers={"X-Forwarded-For": "198.51.100.1"})
    assert console.address(outside, sessions) == "203.0.113.50"


async def test_failed_logins_count_by_ipv6_network_and_lock_no_one_else_out(tmp_path):
    from bitty_server import console

    password = tmp_path / "password"
    console.set_password(password, "a long console password")
    sessions = console.Sessions(password)
    for n in range(console.PER_ADDRESS):
        assert await sessions.login(f"2001:db8:1:2::{n + 1}", "nope") is None
    # another address of the same /64 is the same host
    with pytest.raises(console.TooMany):
        await sessions.login("2001:db8:1:2::ffff", "a long console password")
    # anyone else still gets in
    assert await sessions.login("2001:db8:1:3::1", "a long console password")
    assert await sessions.login("192.0.2.7", "a long console password")
    assert password.stat().st_mode & 0o777 == 0o600


def test_the_doctor_knows_a_misspelt_time_zone():
    from bitty_server import doctor

    assert doctor._zone("Europe/Berlin")[0] == doctor.OK
    for wrong in ("", "Europe/Berln", "../etc/passwd"):
        assert doctor._zone(wrong)[0] == doctor.BAD


async def test_a_restart_logs_no_one_out_and_a_new_password_logs_everyone_out(tmp_path):
    from bitty_server import console

    password, kept = tmp_path / "password", tmp_path / "state" / "console_sessions.json"
    console.set_password(password, "a long console password")
    first = console.Sessions(password, store=kept)
    token = await first.login("192.0.2.7", "a long console password")
    # only digests are kept, readable by the server alone
    assert token not in kept.read_text() and kept.stat().st_mode & 0o777 == 0o600
    again = console.Sessions(password, store=kept)
    assert again.valid(token) and not again.valid("not-a-session")
    again.logout(token)
    assert not console.Sessions(password, store=kept).valid(token)
    token = await again.login("192.0.2.7", "a long console password")
    console.set_password(password, "another long console password")
    # a login with the new password, before the restart, doesn't carry the
    # old password's session over to it
    assert not again.valid(token)
    newer = await again.login("192.0.2.8", "another long console password")
    assert again.valid(newer) and not again.valid(token)
    restarted = console.Sessions(password, store=kept)
    assert not restarted.valid(token) and restarted.valid(newer)


async def test_a_login_checked_against_a_password_changed_meanwhile_makes_no_session(
    tmp_path, monkeypatch
):
    from bitty_server import console

    password, kept = tmp_path / "password", tmp_path / "state" / "console_sessions.json"
    console.set_password(password, "a long console password")
    sessions = console.Sessions(password, store=kept)
    checked = console._matches

    def changed_while_hashing(given: str, stored: str) -> bool:
        right = checked(given, stored)
        console.set_password(password, "another long console password")
        return right

    monkeypatch.setattr(console, "_matches", changed_while_hashing)
    # right for the old password, which is no longer the password
    assert await sessions.login("192.0.2.7", "a long console password") is None
    assert sessions.tokens == {}
    assert console.Sessions(password, store=kept).tokens == {}


def test_none_for_the_assistant_is_none_whatever_else_is_set_up(monkeypatch):
    from bitty_server.assistant import Nobody
    from bitty_server.config import Config

    monkeypatch.delenv("BITTY_OPENCLAW_URL", raising=False)
    monkeypatch.setenv("BITTY_HERMES_URL", "http://192.0.2.5:8642")
    # what install.sh writes when the user picks none: Hermes's address,
    # answered before, stays in .env
    monkeypatch.setenv("BITTY_ASSISTANT", "none")
    config = Config.from_env()
    assert config.which_assistant is None
    assert isinstance(server.assistant_of(config), Nobody)
    # unset or empty, as in a configuration from before BITTY_ASSISTANT: the one set up
    monkeypatch.setenv("BITTY_ASSISTANT", "")
    assert Config.from_env().which_assistant == "hermes"
    monkeypatch.delenv("BITTY_ASSISTANT")
    assert Config.from_env().which_assistant == "hermes"
    monkeypatch.setenv("BITTY_ASSISTANT", "nobody")
    with pytest.raises(ValueError, match="none"):
        _ = Config.from_env().which_assistant


async def test_background_poll_metrics_receipt_and_revocation(make, state, watches):
    client = await make()
    route = "/v1/watch/notifications"
    console_route = "/v1/console/watch-metrics"
    [watch] = watches.listed()
    assert (await client.get(route)).status == 401
    assert (await client.get(console_route, headers=AUTH)).status == 401
    first = await (await client.get(
        route, headers=AUTH, params={"battery_pct": "88", "charging": "0", "poll_ok": "1"},
    )).json()
    assert first["events"] == []
    assert (await client.post("/v1/connector/notify", headers=connector(state),
                              json={"text": "test notification"})).status == 200
    sent = await (await client.get(route, headers=AUTH | {"Last-Event-ID": first["cursor"]})).json()
    assert sent["events"][0]["text"] == "test notification"
    retry = await (await client.get(route, headers=AUTH | {"Last-Event-ID": first["cursor"]})).json()
    assert retry["events"] == sent["events"]
    assert (await (await client.get(
        route, headers=AUTH | {"Last-Event-ID": sent["cursor"]},
    )).json())["events"] == []
    # The existing console auth path is an owner session/dashboard token.
    console_auth = {"Authorization": f"Bearer {(state / 'dashboard_token').read_text().strip()}"}
    response = await client.get(console_route, headers=console_auth)
    assert response.status == 200
    summary = (await response.json())["watches"][watch["id"]]
    assert summary["battery_pct"] == 88
    assert summary["pending"] == 0
    assert (await client.post(f"/v1/console/watches/{watch['id']}",
                              headers=console_auth | CHANGE, json={"forget": True})).status == 200
    assert (await client.get(route, headers=AUTH)).status == 401
    assert (await (await client.get(console_route, headers=console_auth)).json())["watches"] == {}
