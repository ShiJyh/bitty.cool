"""What the watch heard, in Bitty's database: the console's voices and days,
Hermes's notes, the migrations, and the night against a stand-in worker.

These need a PostgreSQL to make throwaway databases in: BITTY_TEST_DATABASE,
a superuser's connection string (see the README); without it they're skipped.
"""

import asyncio
import base64
import os
import re
import threading
import time
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import psycopg
import pytest
from aiohttp import web
from conftest import connector
from psycopg import conninfo, sql

from bitty_server import app as server
from bitty_server import console, db
from bitty_server import night as nights
from bitty_server.judges import Judges
from bitty_server.night import Busy as NightBusy
from bitty_server.night import Night, night_languages
from bitty_server.settings import Settings
from bitty_server.voices import (
    MAX_PRINTS,
    SURE,
    SURE_BACKGROUND,
    VoiceStore,
    _likely,
    average,
    fewest,
)
from bitty_server.worker import Worker

PASSWORD = "a long console password"
CHANGE = {"X-Bitty-Console": "1"}
PIECE = 1796000000000  # 2026-11-30, 03:33 UTC
VOICES = "/v1/console/voices"
KINDS = "/v1/console/kinds"
# the kinds a new database starts with, by id
TV, NOISE, AGENT = 1, 2, 3


@pytest.fixture
def admin():
    found = os.environ.get("BITTY_TEST_DATABASE")
    if not found:
        pytest.skip("BITTY_TEST_DATABASE isn't set")
    return found


@pytest.fixture
def empty(admin):
    """A database with nothing in it."""
    name = f"bitty_test_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute(sql.SQL("create database {}").format(sql.Identifier(name)))
    yield conninfo.make_conninfo(admin, dbname=name)
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute(sql.SQL("drop database {} with (force)").format(sql.Identifier(name)))


@pytest.fixture
def dsn(empty):
    db.migrate(empty)
    return empty


def seed(dsn: str) -> None:
    """Two voices, and a piece in which each said a line."""
    with psycopg.connect(dsn) as conn:
        conn.execute(
            """insert into voices (id, prints, print_seconds, seconds) values
               ('voice-1', '{{1,0}}', '{600}', 600), ('voice-2', '{{0,1}}', '{60}', 60)"""
        )
        conn.execute("insert into pieces (piece, day) values (%s, '2026-11-30')", (PIECE,))
        conn.execute(
            """insert into lines (piece, day, start_at, end_at, voice, text) values
               (%s, '2026-11-30', '2026-11-30T09:00:00+01:00', '2026-11-30T09:00:03+01:00', 'voice-1', 'Morning!'),
               (%s, '2026-11-30', '2026-11-30T09:00:04+01:00', '2026-11-30T09:00:06+01:00', 'voice-2', 'Coffee?')""",
            (PIECE, PIECE),
        )


def lines(dsn: str) -> list[tuple]:
    """Each line as the console says it: who, and whether it's background."""
    with psycopg.connect(dsn) as conn:
        return conn.execute(
            f"select {db.SPEAKER}, {db.MEDIA} from {db.LINES} order by l.start_at, l.id"
        ).fetchall()


@pytest.fixture
def folder(state: Path) -> Path:
    found = state / "ambient"
    (found / "samples").mkdir(parents=True)
    (found / "samples" / "voice-2.ogg").write_bytes(b"OggS")
    return found


@pytest.fixture
async def client(make, tmp_path, folder, dsn):
    seed(dsn)
    password = tmp_path / "console_password"
    password.write_text(console.hash_password(PASSWORD))
    pool = db.pool(dsn)
    yield await make(sessions=console.Sessions(password), database=pool)
    pool.close()


async def logged_in(client) -> dict:
    response = await client.post("/v1/console/login", json={"password": PASSWORD})
    return {"cookies": {console.COOKIE: response.cookies[console.COOKIE].value}, "headers": CHANGE}


async def test_the_badge_counts_what_waits_as_the_voices_page_does(client, dsn):
    login = await logged_in(client)
    with psycopg.connect(dsn) as conn:
        conn.execute(
            """insert into voices (id, seconds, media_seconds, person, kind) values
               ('voice-3', 9, 0, false, null), ('voice-4', 120, 100, false, null),
               ('voice-5', 120, 100, true, null), ('voice-6', 120, 0, false, %s)""",
            (TV,),
        )
    await client.post(f"{VOICES}/voice-2/name", json={"name": "Maya"}, **login)
    voices = (await (await client.get(VOICES, cookies=login["cookies"])).json())["voices"]

    def to_name(v: dict) -> bool:  # the console's toName
        person = v["kind"] is None and (v["person"] or v["name"] or v["media_share"] < 0.5)
        return v["name"] is None and person and v["seconds"] >= 10

    counted = await (await client.get("/v1/console/waiting", cookies=login["cookies"])).json()
    # voice-1, and voice-5 marked a person though mostly played back
    assert counted == {"unnamed": 2, "proposals": 0}
    assert counted["unnamed"] == sum(map(to_name, voices))


async def test_voices_are_named_merged_and_forgotten(client, folder, dsn):
    login = await logged_in(client)
    with psycopg.connect(dsn) as conn:
        conn.execute(
            "update voices set sample = true, sample_text = 'Coffee? Black, please.' where id = 'voice-2'"
        )
    listed = (await (await client.get(VOICES, cookies=login["cookies"])).json())["voices"]
    assert [(v["id"], v["sample"], v["sample_text"], v["said"]) for v in listed] == [
        ("voice-1", False, None, ["Morning!"]),
        ("voice-2", True, "Coffee? Black, please.", ["Coffee?"]),
    ]
    sample = await client.get(f"{VOICES}/voice-2/sample", cookies=login["cookies"])
    assert await sample.read() == b"OggS"

    assert (
        await client.post(f"{VOICES}/voice-1/name", json={"name": "Sam"}, **login)
    ).status == 200
    assert (
        await client.post(f"{VOICES}/voice-2/name", json={"name": "Sam"}, **login)
    ).status == 409
    for reserved in ("unknown", "Voice-2", "music"):
        assert (
            await client.post(f"{VOICES}/voice-2/name", json={"name": reserved}, **login)
        ).status == 409
    await client.post(f"{VOICES}/voice-2/merge", json={"into": "voice-1"}, **login)
    assert [who for who, _ in lines(dsn)] == ["Sam", "Sam"]
    listed = (await (await client.get(VOICES, cookies=login["cookies"])).json())["voices"]
    # the merged voice's sample, and its words, are kept for the one left
    assert [(v["id"], v["seconds"], v["sample_text"]) for v in listed] == [
        ("voice-1", 660, "Coffee? Black, please.")
    ]
    assert (folder / "samples" / "voice-1.ogg").exists()

    await client.post(f"{VOICES}/voice-1/forget", **login)
    assert [who for who, _ in lines(dsn)] == ["unknown", "unknown"]


async def test_voices_that_sound_alike_are_suggested_merged_in_bulk_or_set_apart(client, dsn):
    login = await logged_in(client)
    with psycopg.connect(dsn) as conn:
        conn.execute("update voices set name = 'Sam' where id = 'voice-1'")
        # voice-3 sounds like Sam (0.95), voice-4 like no one; voice-5 is
        # like voice-4, but heard for less time
        conn.execute(
            """insert into voices (id, prints, print_seconds, seconds) values
               ('voice-3', '{{0.95,0.31,0}}', '{30}', 30), ('voice-4', '{{0,0,1}}', '{40}', 40),
               ('voice-5', '{{0,0.1,1}}', '{5}', 5)"""
        )
        conn.execute("update voices set prints = '{{1,0,0}}' where id = 'voice-1'")
        conn.execute("update voices set prints = '{{0,1,0}}', sample = true where id = 'voice-2'")

    async def likely() -> dict:
        listed = (await (await client.get(VOICES, cookies=login["cookies"])).json())["voices"]
        return {v["id"]: v["likely"] and (v["likely"]["id"], v["likely"]["sure"]) for v in listed}

    assert await likely() == {
        "voice-1": None,
        "voice-2": None,
        "voice-3": ("voice-1", True),
        "voice-4": None,
        # two unnamed voices: the smaller into the larger, never in bulk
        "voice-5": ("voice-4", False),
    }
    # not the same person: never suggested again
    assert (
        await client.post(f"{VOICES}/voice-5/apart", json={"from": "voice-4"}, **login)
    ).status == 200
    assert (await likely())["voice-5"] is None

    # the sure ones in one go; one gone meanwhile is passed over
    merged = await client.post(
        f"{VOICES}/merge",
        json={"sure": [["voice-3", "voice-1", "person"], ["voice-9", "voice-1", "person"]]},
        **login,
    )
    assert (await merged.json())["merged"] == 1
    assert "voice-3" not in await likely()
    bad = await client.post(f"{VOICES}/merge", json={"pairs": [["voice-3"]]}, **login)
    assert bad.status == 400

    # a muddled sample: a new one at the next night, the old one plays till then
    assert (await client.post(f"{VOICES}/voice-2/resample", **login)).status == 200
    listed = (await (await client.get(VOICES, cookies=login["cookies"])).json())["voices"]
    assert [(v["sample"], v["resampling"]) for v in listed if v["id"] == "voice-2"] == [
        (True, True)
    ]
    with psycopg.connect(dsn) as conn:
        assert conn.execute("select sample from voices where id = 'voice-2'").fetchone() == (False,)


async def test_the_users_word_on_voices_outlasts_merges_and_stale_suggestions(client, dsn, folder):
    login = await logged_in(client)
    with psycopg.connect(dsn) as conn:
        conn.execute("update voices set name = 'Sam', prints = '{{1,0,0}}' where id = 'voice-1'")
        conn.execute("update voices set prints = '{{0,1,0}}', person = true where id = 'voice-2'")
        conn.execute(
            """insert into voices (id, name, prints, print_seconds, seconds, kind) values
               ('voice-3', null, '{{0.95,0.31,0}}', '{30}', 30, null),
               ('voice-6', null, '{{0.95,-0.31,0}}', '{20}', 20, null),
               ('voice-7', 'News anchor', '{{0,0.96,0.28}}', '{900}', 900, %s)""",
            (TV,),
        )

    async def listed() -> dict:
        voices = (await (await client.get(VOICES, cookies=login["cookies"])).json())["voices"]
        return {v["id"]: v for v in voices}

    shown = await listed()
    # marked a person: never offered as the TV it sounds like; a named
    # background voice is background
    assert shown["voice-2"]["likely"] is None
    assert shown["voice-3"]["likely"]["id"] == "voice-1"
    sure = [["voice-3", "voice-1", "person"], ["voice-6", "voice-1", "person"]]
    assert all(
        shown[v]["likely"] == shown[v]["likely"] | {"id": into, "sure": True} for v, into, _ in sure
    )
    # Sam turned out to be a TV: the banner shown before merges nothing into it
    await client.post(f"{VOICES}/voice-1/kind", json={"kind": TV}, **login)
    stale = await client.post(f"{VOICES}/merge", json={"sure": sure}, **login)
    assert (await stale.json())["merged"] == 0
    await client.post(f"{VOICES}/voice-1/kind", json={"kind": None}, **login)
    # the user: voice-3 and voice-6 aren't the same person. Both shown as
    # surely Sam, one goes: then the other isn't Sam either
    await client.post(f"{VOICES}/voice-3/apart", json={"from": "voice-6"}, **login)
    both = await client.post(f"{VOICES}/merge", json={"sure": sure}, **login)
    assert (await both.json())["merged"] == 1
    assert (await listed())["voice-6"]["likely"] is None

    # a new sample asked for Sam stays asked for through a merge, with its own words
    (folder / "samples" / "voice-1.ogg").write_bytes(b"OggS")
    with psycopg.connect(dsn) as conn:
        conn.execute("update voices set sample = true, sample_text = 'Sam' where id = 'voice-1'")
        conn.execute("update voices set sample = true, sample_text = 'Two' where id = 'voice-2'")
    await client.post(f"{VOICES}/voice-1/resample", **login)
    await client.post(f"{VOICES}/voice-2/merge", json={"into": "voice-1"}, **login)
    sam = (await listed())["voice-1"]
    assert (sam["resampling"], sam["sample_text"]) == (True, "Sam")


def _at(similarity: float) -> list[float]:
    """A print that far (cosine) from [1, 0, 0], and none from [0, 0, 1]."""
    return [similarity, (1 - similarity**2) ** 0.5, 0.0]


def test_a_background_voice_is_sure_only_at_the_worker_s_own_closer_match():
    def sure(kind_of_other, similarity: float) -> bool:
        voice = {"id": "voice-2", "name": None, "kind": None, "person": False, "seconds": 30}
        other = {"id": "voice-1", "name": "Sam", "kind": kind_of_other, "person": False}
        other["seconds"] = 600
        found = _likely([(voice, [_at(similarity)]), (other, [[1.0, 0.0, 0.0]])], set())[0]
        return found["sure"]

    assert SURE_BACKGROUND > SURE
    # someone named: from the night's usual match
    assert sure(None, SURE + 0.005) and not sure(None, SURE - 0.005)
    # the TV: only from the closer match the night takes for a background voice
    assert not sure(TV, SURE + 0.005)
    assert not sure(TV, SURE_BACKGROUND - 0.005)
    assert sure(TV, SURE_BACKGROUND + 0.005)


def test_the_server_s_sure_matches_are_the_worker_s():
    # the worker is its own project: its constants read from its source
    source = Path(__file__).parents[2] / "worker" / "src" / "bitty_worker" / "speakers.py"
    said = source.read_text()
    found = dict(
        re.findall(r"^(SAME_VOICE|SAME_BACKGROUND|MAX_PRINTS) = ([0-9.]+)$", said, re.MULTILINE)
    )
    assert float(found["SAME_VOICE"]) == SURE
    assert float(found["SAME_BACKGROUND"]) == SURE_BACKGROUND
    assert int(found["MAX_PRINTS"]) == MAX_PRINTS


def test_voices_are_as_alike_as_their_most_alike_prints():
    # a TV merged from two presenters; an unnamed voice sounds like the second
    first, second, noise = [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]
    tv = {"id": "voice-1", "name": None, "kind": TV, "person": False, "seconds": 1200}
    heard = {"id": "voice-2", "name": None, "kind": None, "person": False, "seconds": 30}
    like_second = [0.0, 0.85, (1 - 0.85**2) ** 0.5]
    [_, found] = _likely([(tv, [first, second]), (heard, [like_second])], set())
    assert (found["id"], found["kind"], found["similarity"], found["sure"]) == (
        "voice-1",
        "background",
        0.85,
        True,
    )
    # the presenters' average, as one print kept it: not sure enough to merge in bulk
    one = average([{"print": first, "seconds": 600}, {"print": second, "seconds": 600}])
    [_, found] = _likely([(tv, [one]), (heard, [like_second])], set())
    assert (found["similarity"], found["sure"]) == (0.6, False)
    # a voice with several prints of its own: its most alike one counts
    [_, found] = _likely([(tv, [first, second]), (heard, [noise, like_second])], set())
    assert found["similarity"] == 0.85


def test_past_the_most_prints_the_two_most_alike_become_one():
    ways = [[1.0 if i == n else 0.0 for i in range(MAX_PRINTS + 1)] for n in range(MAX_PRINTS + 1)]
    # the first two ways are alike, though not the same
    ways[1] = [0.6, 0.8] + [0.0] * (MAX_PRINTS - 1)
    prints = [{"print": p, "seconds": 10.0 * (n + 1)} for n, p in enumerate(ways)]
    kept = fewest(prints)
    assert len(kept) == MAX_PRINTS and kept[1:] == prints[2:]
    assert kept[0]["seconds"] == 30.0
    assert kept[0]["print"] == pytest.approx(
        [(1.0 * 10 + 0.6 * 20) / 30, 0.8 * 20 / 30] + [0.0] * 7
    )
    assert fewest(prints[:3]) == prints[:3]


async def test_a_background_voice_less_alike_than_the_night_takes_isnt_merged_in_bulk(client, dsn):
    login = await logged_in(client)
    with psycopg.connect(dsn) as conn:
        conn.execute(
            "update voices set prints = '{{1,0,0}}', kind = %s where id = 'voice-1'", (TV,)
        )
        conn.execute("update voices set prints = '{{0,0,1}}' where id = 'voice-2'")
        conn.execute(
            "insert into voices (id, prints, print_seconds, seconds) values ('voice-3', %s, '{30}', 30)",
            ([_at(0.66)],),
        )
    listed = (await (await client.get(VOICES, cookies=login["cookies"])).json())["voices"]
    [found] = [v["likely"] for v in listed if v["id"] == "voice-3"]
    assert (found["id"], found["kind"], found["sure"]) == ("voice-1", "background", False)
    # the console asks anyway (an older page, say): not merged
    merged = await client.post(
        f"{VOICES}/merge", json={"sure": [["voice-3", "voice-1", "background"]]}, **login
    )
    assert (await merged.json())["merged"] == 0


def test_a_voice_marked_a_tv_while_the_sure_ones_merge_stays_apart(dsn, folder):
    seed(dsn)
    with psycopg.connect(dsn) as conn:
        conn.execute("update voices set name = 'Sam' where id = 'voice-1'")
    pool = db.pool(dsn)
    store = VoiceStore(pool, folder)
    # the batch read voice-2 as surely Sam; then, before its turn, the user
    # marked it a TV
    store.listed = lambda: [
        {"id": "voice-2", "likely": {"id": "voice-1", "kind": "person", "sure": True}}
    ]
    with psycopg.connect(dsn) as conn:
        conn.execute("update voices set kind = %s where id = 'voice-2'", (TV,))
    assert store.merge_sure([("voice-2", "voice-1", "person")]) == 0
    with psycopg.connect(dsn) as conn:
        assert conn.execute("select kind from voices where id = 'voice-1'").fetchone() == (None,)
    pool.close()


def test_a_merge_in_bulk_judges_each_against_the_voices_as_the_last_left_them(dsn, folder):
    seed(dsn)

    def way(*at: tuple[int, float]) -> list[float]:
        found = [0.0] * 12
        for i, x in at:
            found[i] = x
        return found

    # the TV (voice-1) heard eight ways; its last two (p, q) are alike, and
    # q, heard far longer, is unlike voice-4
    c = 0.885
    tv = [way((i, 1.0)) for i in range(6)] + [way((6, 1.0)), way((6, c), (7, (1 - c**2) ** 0.5))]
    with psycopg.connect(dsn) as conn:
        conn.execute(
            "update voices set prints = %s, print_seconds = %s, seconds = 1610, kind = %s"
            " where id = 'voice-1'",
            (tv, [100.0] * 6 + [10.0, 1000.0], TV),
        )
        conn.execute("update voices set prints = %s where id = 'voice-2'", ([way((10, 1.0))],))
        conn.execute(
            """insert into voices (id, prints, print_seconds, seconds) values
               ('voice-3', %s, '{30}', 30), ('voice-4', %s, '{40}', 40)""",
            (
                [way((0, 0.85), (8, (1 - 0.85**2) ** 0.5))],
                [way((6, 0.72), (7, -((1 - 0.72**2) ** 0.5)))],
            ),
        )
    pool = db.pool(dsn)
    store = VoiceStore(pool, folder)

    def likely() -> dict:
        return {v["id"]: v["likely"] for v in store.listed() if v["id"] in ("voice-3", "voice-4")}

    shown = likely()
    assert {v: (found["similarity"], found["sure"]) for v, found in shown.items()} == {
        "voice-3": (0.85, True),
        "voice-4": (0.72, True),
    }
    # voice-3 in makes nine prints: p and q become one, much like q
    sure = [(v, "voice-1", "background") for v in ("voice-3", "voice-4")]
    assert store.merge_sure(sure) == 1
    # voice-4 is now 0.32 alike the TV: not even likely, and still its own
    with psycopg.connect(dsn) as conn:
        found = dict(conn.execute("select id, prints from voices").fetchall())
    tv = np.array(found["voice-1"]) / np.linalg.norm(found["voice-1"], axis=1, keepdims=True)
    four = np.array(found["voice-4"][0]) / np.linalg.norm(found["voice-4"][0])
    assert round(float((tv @ four).max()), 2) == 0.32
    assert len(found["voice-1"]) == MAX_PRINTS and likely()["voice-4"] is None
    pool.close()


def test_a_merge_in_bulk_isnt_made_once_another_voice_competes(dsn, folder):
    seed(dsn)
    # voice-3 is surely Sam (0.9), clear of voice-2 (0)
    with psycopg.connect(dsn) as conn:
        conn.execute("update voices set name = 'Sam', prints = '{{1,0,0}}' where id = 'voice-1'")
        conn.execute("update voices set prints = '{{0,0,1}}' where id = 'voice-2'")
        conn.execute(
            "insert into voices (id, prints, print_seconds, seconds) values"
            " ('voice-3', '{{0.9,0.436,0}}', '{30}', 30)"
        )
    pool = db.pool(dsn)
    store = VoiceStore(pool, folder)
    shown = store.listed()
    [three] = [v["likely"] for v in shown if v["id"] == "voice-3"]
    assert (three["id"], three["similarity"], three["sure"]) == ("voice-1", 0.9, True)
    # then, before the merge, voice-2 is named Maya and a night teaches it a
    # print 0.88 alike voice-3: within CLEAR of Sam, so it can't tell the two
    with psycopg.connect(dsn) as conn:
        conn.execute(
            "update voices set name = 'Maya', prints = '{{0.792,0.3837,0.475}}' where id = 'voice-2'"
        )
    store.listed = lambda: shown
    assert store.merge_sure([("voice-3", "voice-1", "person")]) == 0
    with psycopg.connect(dsn) as conn:
        assert conn.execute("select 1 from voices where id = 'voice-3'").fetchone() == (1,)
    pool.close()


async def test_hermes_names_a_voice_on_the_users_word(client, dsn, state):
    named = await client.post(
        "/v1/connector/voices/name",
        json={"voice": "voice-1", "name": "Sam"},
        headers=connector(state),
    )
    assert named.status == 200
    assert lines(dsn)[0] == ("Sam", False)


async def test_the_users_word_on_a_voice_beats_the_nights_and_a_name_makes_a_person(client, dsn):
    login = await logged_in(client)
    with psycopg.connect(dsn) as conn:
        # the night took voice-2's line for played back
        conn.execute("update lines set media = true where voice = 'voice-2'")
    assert lines(dsn) == [("voice-1", False), ("voice-2", True)]
    days = (await (await client.get("/v1/console/days", cookies=login["cookies"])).json())["days"]
    assert (days[0]["utterances"], days[0]["background"], days[0]["speakers"]) == (
        1,
        1,
        ["voice-1"],
    )
    await client.post(f"{VOICES}/voice-2/kind", json={"kind": "person"}, **login)
    assert lines(dsn)[1] == ("voice-2", False)
    # no mark: the night's judgment again
    await client.post(f"{VOICES}/voice-2/kind", json={"kind": None}, **login)
    assert lines(dsn)[1] == ("voice-2", True)
    await client.post(f"{VOICES}/voice-1/kind", json={"kind": TV}, **login)
    # unnamed, it's called by its kind
    assert lines(dsn)[0] == ("TV or video", True)
    await client.post(f"{VOICES}/voice-2/name", json={"name": "Maya"}, **login)
    assert lines(dsn)[1] == ("Maya", False)
    assert (await client.post(f"{VOICES}/voice-2/kind", json={}, **login)).status == 400


async def test_a_merge_keeps_a_name_or_a_mark_of_either(client, dsn):
    login = await logged_in(client)
    await client.post(f"{VOICES}/voice-2/name", json={"name": "Maya"}, **login)
    await client.post(f"{VOICES}/voice-1/kind", json={"kind": TV}, **login)
    await client.post(f"{VOICES}/voice-2/merge", json={"into": "voice-1"}, **login)
    # the name came along, and so did the mark: background, though named
    assert lines(dsn) == [("Maya", True), ("Maya", True)]


async def test_a_voice_wrongly_marked_a_tv_named_as_someone_never_makes_them_a_tv(client, dsn):
    login = await logged_in(client)
    await client.post(f"{VOICES}/voice-1/name", json={"name": "Sam"}, **login)
    await client.post(f"{VOICES}/voice-2/kind", json={"kind": TV}, **login)
    # under Background, "Sam" typed for voice-2: the console merges it into Sam
    await client.post(f"{VOICES}/voice-2/merge", json={"into": "voice-1"}, **login)
    assert lines(dsn) == [("Sam", False), ("Sam", False)]


async def test_a_song_is_no_ones_line_whatever_a_voice_is_called(client, dsn):
    login = await logged_in(client)
    with psycopg.connect(dsn) as conn:
        conn.execute(
            """insert into lines (piece, day, start_at, end_at, music, text, media) values
               (%s, '2026-11-30', '2026-11-30T09:01:00+01:00', '2026-11-30T09:02:00+01:00', true, '(music)', true)""",
            (PIECE,),
        )
    await client.post(f"{VOICES}/voice-2/kind", json={"kind": "person"}, **login)
    assert lines(dsn)[-1] == ("music", True)
    listed = (await (await client.get(VOICES, cookies=login["cookies"])).json())["voices"]
    assert all("(music)" not in v["said"] for v in listed)


async def test_the_days_and_hermes_s_notes_on_them(client, state):
    login = await logged_in(client)
    days = (await (await client.get("/v1/console/days", cookies=login["cookies"])).json())["days"]
    assert days == [
        {
            "day": "2026-11-30",
            "utterances": 2,
            "background": 0,
            "speakers": ["voice-1", "voice-2"],
            "note": False,
            "recordings": 0,
            "transcribed": 0,
        }
    ]
    # Hermes reads the day, and writes its note on it
    read = await (
        await client.get("/v1/connector/days/2026-11-30", headers=connector(state))
    ).json()
    assert [(u["speaker"], u["text"]) for u in read["said"]] == [
        ("voice-1", "Morning!"),
        ("voice-2", "Coffee?"),
    ]
    note = {"text": "## The day\n- Coffee first."}
    assert (
        await client.put("/v1/connector/days/2026-11-30/note", json=note, headers=connector(state))
    ).status == 200
    day = await (await client.get("/v1/console/days/2026-11-30", cookies=login["cookies"])).json()
    assert day["note"] == note["text"]
    days = (await (await client.get("/v1/console/days", cookies=login["cookies"])).json())["days"]
    assert days[0]["note"] is True
    assert (await client.get("/v1/console/days/2026-11-29", cookies=login["cookies"])).status == 404
    status = await (await client.get("/v1/console/listening", cookies=login["cookies"])).json()
    assert status["days"] == 1


async def test_the_console_plays_a_days_recordings_and_has_them_transcribed_again(client, folder):
    login = await logged_in(client)
    get = {"cookies": login["cookies"]}
    kept = folder / "kept" / "watch-a" / f"{PIECE}.ogg"
    kept.parent.mkdir(parents=True)
    kept.write_bytes(b"OggS kept audio")
    # today's, before its night: a day with recordings only
    today = int((datetime.now().astimezone() - timedelta(minutes=5)).timestamp() * 1000)
    waiting = folder / "incoming" / "watch-a" / f"{today}.ogg"
    waiting.parent.mkdir(parents=True)
    waiting.write_bytes(b"OggS new")
    days = (await (await client.get("/v1/console/days", **get)).json())["days"]
    assert [(d["day"], d["utterances"], d["recordings"], d["transcribed"]) for d in days] == [
        (date.today().isoformat(), 0, 1, 0),
        ("2026-11-30", 2, 1, 1),
    ]
    day = await (await client.get("/v1/console/days/2026-11-30", **get)).json()
    assert [(r["watch"], r["piece"], r["transcribed"]) for r in day["recordings"]] == [
        ("watch-a", PIECE, True)
    ]
    # each line says which recording it's in, to be played from there
    assert {line["piece"] for line in day["said"]} == {PIECE}
    fresh = await (await client.get(f"/v1/console/days/{date.today().isoformat()}", **get)).json()
    assert fresh["said"] == [] and fresh["recordings"][0]["transcribed"] is False
    played = await client.get(f"/v1/console/recordings/watch-a/{PIECE}.ogg", **get)
    assert (
        played.headers["Content-Type"] == "audio/ogg" and await played.read() == b"OggS kept audio"
    )
    # it seeks
    part = await client.get(
        f"/v1/console/recordings/watch-a/{PIECE}.ogg", headers={"Range": "bytes=5-"}, **get
    )
    assert part.status == 206 and await part.read() == b"kept audio"
    for gone in (
        f"watch-a/{PIECE + 1}.ogg",
        f"watch-b/{PIECE}.ogg",
        f"../{PIECE}.ogg",
        f"watch-a/{PIECE}.wav",
    ):
        assert (await client.get(f"/v1/console/recordings/{gone}", **get)).status == 404
    # only the console's, and a change needs its header
    assert (await client.get(f"/v1/console/recordings/watch-a/{PIECE}.ogg")).status == 401
    again = "/v1/console/days/again"
    assert (
        await client.post(again, json={"days": ["2026-11-30"]}, cookies=login["cookies"])
    ).status == 401
    for wrong in ({"days": []}, {"days": ["30/11/2026"]}, {"all": "yes"}):
        assert (await client.post(again, json=wrong, **login)).status == 400
    answer = await client.post(again, json={"days": ["2026-11-30"]}, **login)
    assert (await answer.json()) == {"queued": 1}
    assert (folder / "redo" / "watch-a" / f"{PIECE}.ogg").exists()
    # still played while it waits to be transcribed again
    assert (await client.get(f"/v1/console/recordings/watch-a/{PIECE}.ogg", **get)).status == 200
    # Hermes reads the lines only
    read = await (
        await client.get("/v1/connector/days/2026-11-30", headers=connector(folder.parent))
    ).json()
    assert "recordings" not in read


async def test_a_database_not_answering_is_a_503_and_listening_still_shows(make, tmp_path, folder):
    password = tmp_path / "console_password"
    password.write_text(console.hash_password(PASSWORD))
    gone = db.pool("host=127.0.0.1 port=9 dbname=bitty user=bitty connect_timeout=2", timeout=3)
    client = await make(sessions=console.Sessions(password), database=gone)
    login = await logged_in(client)
    assert (await client.get(VOICES, cookies=login["cookies"])).status == 503
    status = await client.get("/v1/console/listening", cookies=login["cookies"])
    assert status.status == 200 and (await status.json())["days"] is None
    gone.close()


def test_a_database_from_before_the_migrations_moves_forward_once(empty):
    with psycopg.connect(empty, autocommit=True) as conn:
        conn.execute(db.MIGRATIONS[0])
        conn.execute("insert into voices (id) values ('voice-1')")
    assert db.migrate(empty) == len(db.MIGRATIONS)
    assert db.migrate(empty) == len(db.MIGRATIONS)
    with psycopg.connect(empty) as conn:
        assert conn.execute("select id, sample_text from voices").fetchall() == [("voice-1", None)]


def test_a_voice_marked_a_tv_before_kinds_is_a_tv_after_and_a_person_stays_one(empty):
    with psycopg.connect(empty, autocommit=True) as conn:
        for step in db.MIGRATIONS[:3]:
            conn.execute(step)
        conn.execute("create table schema_version (version integer not null)")
        conn.execute("insert into schema_version values (3)")
        conn.execute(
            """insert into voices (id, background) values
               ('voice-1', true), ('voice-2', false), ('voice-3', null)"""
        )
    db.migrate(empty)
    with psycopg.connect(empty) as conn:
        assert conn.execute(
            """select v.id, k.name, v.person from voices v
               left join voice_kinds k on k.id = v.kind order by v.id"""
        ).fetchall() == [
            ("voice-1", "TV or video", False),
            ("voice-2", None, True),
            ("voice-3", None, False),
        ]


def test_a_voice_s_one_print_becomes_its_first(empty):
    with psycopg.connect(empty, autocommit=True) as conn:
        for step in db.MIGRATIONS[:5]:
            conn.execute(step)
        conn.execute("create table schema_version (version integer not null)")
        conn.execute("insert into schema_version values (5)")
        conn.execute(
            """insert into voices (id, print, seconds) values
               ('voice-1', '{0.6,0.8}', 90), ('voice-2', null, 3), ('voice-3', '{}', 0)"""
        )
    assert db.migrate(empty) == len(db.MIGRATIONS)
    with psycopg.connect(empty) as conn:
        assert conn.execute(
            "select id, prints, print_seconds, seconds from voices order by id"
        ).fetchall() == [
            ("voice-1", [[0.6, 0.8]], [90.0], 90.0),
            ("voice-2", None, None, 3.0),
            ("voice-3", None, None, 0.0),
        ]
        # a print never without the seconds it learned from
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("update voices set print_seconds = '{1,2}' where id = 'voice-1'")


async def test_a_merge_keeps_the_prints_of_both(client, dsn):
    login = await logged_in(client)
    # voice-1 heard five ways, voice-2 four: one too many
    ways = [[1.0 if i == n else 0.0 for i in range(9)] for n in range(9)]
    ways[8] = [0.0] * 7 + [0.6, 0.8]
    with psycopg.connect(dsn) as conn:
        conn.execute(
            "update voices set prints = %s, print_seconds = %s where id = 'voice-1'",
            (ways[:5], [100.0] * 5),
        )
        conn.execute(
            "update voices set prints = %s, print_seconds = %s where id = 'voice-2'",
            (ways[5:], [10.0, 10.0, 10.0, 30.0]),
        )
    await client.post(f"{VOICES}/voice-2/merge", json={"into": "voice-1"}, **login)
    with psycopg.connect(dsn) as conn:
        prints, learned, seconds = conn.execute(
            "select prints, print_seconds, seconds from voices where id = 'voice-1'"
        ).fetchone()
    assert len(prints) == MAX_PRINTS and seconds == 660.0
    assert sum(learned) == 560.0
    # the two most alike are one, weighted by their seconds; the rest as they were
    assert prints[:7] == ways[:7] and learned[:7] == [100.0] * 5 + [10.0, 10.0]
    assert learned[7] == 40.0
    assert prints[7] == pytest.approx([0.0] * 7 + [(10 + 0.6 * 30) / 40, 0.8 * 30 / 40])


async def test_kinds_of_sound_are_the_users_to_add_rename_and_remove(client, dsn):
    login = await logged_in(client)

    async def kinds() -> list:
        return (await (await client.get(VOICES, cookies=login["cookies"])).json())["kinds"]

    assert [(k["name"], k["voices"]) for k in await kinds()] == [
        ("TV or video", 0),
        ("Background noise", 0),
        ("AI agent", 0),
    ]
    added = await client.post(KINDS, json={"name": " Radio "}, **login)
    radio = (await added.json())["id"]
    # the same name twice, or one transcripts use for themselves, isn't taken
    assert (await client.post(KINDS, json={"name": "radio"}, **login)).status == 409
    assert (await client.post(KINDS, json={"name": "Music"}, **login)).status == 409
    assert (await client.post(KINDS, json={}, **login)).status == 400

    # an unnamed voice of a kind is called by it, and its lines are background
    await client.post(f"{VOICES}/voice-1/kind", json={"kind": AGENT}, **login)
    await client.post(f"{VOICES}/voice-2/kind", json={"kind": radio}, **login)
    assert lines(dsn) == [("AI agent", True), ("Radio", True)]
    await client.post(f"{KINDS}/{AGENT}", json={"name": "Bitty herself"}, **login)
    assert lines(dsn)[0] == ("Bitty herself", True)
    assert (await client.post(f"{VOICES}/voice-1/kind", json={"kind": 99}, **login)).status == 409
    assert (await client.post(f"{VOICES}/voice-1/kind", json={"kind": True}, **login)).status == 400

    # a kind removed: its voices are unmarked again, the night's word stands
    removed = await client.post(f"{KINDS}/{radio}", json={"remove": True}, **login)
    assert (await removed.json())["voices"] == 1
    assert lines(dsn)[1] == ("voice-2", False)
    assert (await client.post(f"{KINDS}/{radio}", json={"remove": True}, **login)).status == 409
    assert [k["name"] for k in await kinds()] == [
        "TV or video",
        "Background noise",
        "Bitty herself",
    ]


def test_day_notes_kept_as_files_move_in(dsn, tmp_path, monkeypatch, capsys):
    notes = tmp_path / "days"
    notes.mkdir()
    (notes / "2026-11-29.md").write_text("A quiet day.")
    (notes / "not-a-day.md").write_text("ignored")
    url = tmp_path / "database_url"
    url.write_text(dsn)
    monkeypatch.setenv("BITTY_DATABASE_URL_FILE", str(url))
    from bitty_server.config import Config

    server._import_notes(Config.from_env(), notes)
    server._import_notes(Config.from_env(), notes)
    assert "kept 0" in capsys.readouterr().out.splitlines()[-1]
    with psycopg.connect(dsn) as conn:
        assert conn.execute("select day::text, text from day_notes").fetchall() == [
            ("2026-11-29", "A quiet day.")
        ]


# -- the night ----------------------------------------------------------------------


@pytest.fixture
async def worker(aiohttp_server):
    """A stand-in worker: each piece is a line by a known voice and a new
    one, with a sample of the new one; it can be told to fail, to answer
    with other voices (`voices`), and to let something happen while it
    has the piece (`during`)."""
    seen = {
        "pieces": [],
        "fail": None,
        "heard_samples": 0,
        "voices": None,
        "samples": {},
        "during": None,
    }

    async def night(request):
        return web.json_response({"state": "ready", "error": None})

    async def piece(request):
        form = {part.name: await part.read() async for part in await request.multipart()}
        if seen["fail"] == "unreadable" or form["audio"] == b"junk":
            return web.Response(status=422, text="not audio")
        if seen["fail"] == "down":
            return web.Response(status=500, text="CUDA error")
        import json

        meta = json.loads(form["meta"])
        seen["pieces"].append(meta)
        if seen["during"]:
            await asyncio.to_thread(seen["during"])
        if seen["voices"]:
            return web.json_response(
                {
                    "lines": [],
                    "voices": seen["voices"],
                    "next": meta["voices"]["next"],
                    "samples": seen["samples"],
                }
            )
        return web.json_response(
            {
                "lines": [
                    {"start": 1.0, "end": 2.5, "voice": "voice-1", "text": "Morning again."},
                    {
                        "start": 3.0,
                        "end": 4.0,
                        "voice": "voice-3",
                        "text": "Hello there.",
                        "media": True,
                    },
                    {
                        "start": 5.0,
                        "end": 9.0,
                        "voice": None,
                        "text": "(music)",
                        "media": True,
                        "music": True,
                    },
                ],
                "voices": [
                    {
                        "id": "voice-1",
                        "prints": [
                            {"print": [0.9, 0.1], "seconds": 620.0},
                            {"print": [0.1, 0.9], "seconds": 80.0},
                        ],
                        "print": [0.8, 0.2],
                        "seconds": 700.0,
                        "media_seconds": 2.0,
                        "new": False,
                    },
                    # as a worker that learns one print answers
                    {
                        "id": "voice-3",
                        "print": [0.5, 0.5],
                        "seconds": 20.0,
                        "media_seconds": 1.0,
                        "new": True,
                    },
                ],
                "next": 4,
                "samples": {
                    "voice-3": {
                        "audio": base64.b64encode(b"OggS-3").decode(),
                        "text": "Hello there.",
                    }
                },
            }
        )

    async def hear(request):
        seen["heard_samples"] += 1
        return web.json_response({"text": "What the sample says.", "seconds": 5, "took": 0.1})

    fake = web.Application()
    fake.router.add_get("/v1/night", night)
    fake.router.add_post("/v1/night/prepare", night)
    fake.router.add_post("/v1/night/piece", piece)
    fake.router.add_post("/v1/hear", hear)
    found = await aiohttp_server(fake)
    seen["url"] = str(found.make_url(""))
    return seen


def test_the_night_listens_for_the_second_language_too(tmp_path):
    settings = Settings(tmp_path / "settings.json")
    assert night_languages(settings.read()) == ["en"]
    settings.change_watch({"second_language": "hi"})
    assert night_languages(settings.read()) == ["en", "hi"]
    settings.change_night({"languages": ["en", "hi", "es"]})
    assert night_languages(settings.read()) == ["en", "hi", "es"]


@pytest.fixture
def night(dsn, state, tmp_path, worker):
    seed(dsn)
    with psycopg.connect(dsn) as conn:
        conn.execute("update voices set name = 'Sam' where id = 'voice-1'")
        # a sample kept before samples came with their words
        conn.execute("update voices set sample = true where id = 'voice-2'")
    (state / "ambient" / "samples").mkdir(parents=True)
    (state / "ambient" / "samples" / "voice-2.ogg").write_bytes(b"OggS-2")
    token = tmp_path / "worker_token"
    token.write_text("w" * 32)
    pool = db.pool(dsn)
    told = []
    settings = Settings(state / "settings.json")
    found = Night(
        pool,
        state / "ambient",
        Worker(worker["url"], token),
        settings,
        told.append,
        Judges(settings, state / "judge_keys.json", "http://192.0.2.5:8080/v1", "small"),
    )
    found.told = told
    yield found
    pool.close()


def recorded(state: Path, watch: str, piece: int, audio: bytes = b"OggS piece") -> Path:
    path = state / "ambient" / "incoming" / watch / f"{piece}.ogg"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(audio)
    return path


async def test_the_night_keeps_each_piece_and_only_then_deletes_its_audio(
    night, state, dsn, worker
):
    first = recorded(state, "watch-a", PIECE + 600_000)
    second = recorded(state, "watch-b", PIECE + 600_000)  # another watch, the same millisecond
    result = await night.run()
    assert result["done"] == 2 and not first.exists() and not second.exists()
    # kept, for the console, across restarts
    assert night.status()["last"]["done"] == 2
    # it was given the voices as they stood, names included, never lines
    sent = worker["pieces"][0]["voices"]["voices"]
    assert [(v["id"], v["name"]) for v in sent] == [("voice-1", "Sam"), ("voice-2", None)]
    # each with its prints, and their average for a worker that matches by one
    assert sent[1]["prints"] == [{"print": [0.0, 1.0], "seconds": 60.0}]
    assert sent[1]["print"] == [0.0, 1.0]
    assert worker["pieces"][0]["languages"] == ["en"]
    # and the judges to ask, which the worker keeps none of
    assert worker["pieces"][0]["judges"] == [
        {"url": "http://192.0.2.5:8080/v1", "model": "small", "key": None}
    ]
    with psycopg.connect(dsn) as conn:
        # the name the user gave stands; the prints learned
        assert conn.execute(
            "select name, seconds, prints, print_seconds from voices where id = 'voice-1'"
        ).fetchone() == ("Sam", 700.0, [[0.9, 0.1], [0.1, 0.9]], [620.0, 80.0])
        # a worker's one print is the voice's only one, learned from all it was heard
        assert conn.execute(
            "select prints, print_seconds from voices where id = 'voice-3'"
        ).fetchone() == ([[0.5, 0.5]], [20.0])
        assert conn.execute(
            "select sample, sample_text from voices where id = 'voice-3'"
        ).fetchone() == (
            True,
            "Hello there.",
        )
        assert conn.execute("select value from counters where name = 'next_voice'").fetchone() == (
            4,
        )
        pieces = conn.execute(
            "select piece, watch from pieces where watch is not null order by piece"
        ).fetchall()
        assert pieces == [(PIECE + 600_000, "watch-a"), (PIECE + 600_001, "watch-b")]
        began = conn.execute(
            "select start_at from lines where piece = %s order by start_at limit 1",
            (PIECE + 600_000,),
        ).fetchone()[0]
    assert began == datetime.fromtimestamp((PIECE + 600_000) / 1000).astimezone() + timedelta(
        seconds=1
    )
    assert (state / "ambient" / "samples" / "voice-3.ogg").read_bytes() == b"OggS-3"
    # each piece's three lines, before the two seeded later that day, as they're called now
    assert lines(dsn)[:6] == [("Sam", False)] * 2 + [("voice-3", True)] * 2 + [("music", True)] * 2
    # the sample kept before samples had words is heard for them
    assert worker["heard_samples"] == 1
    with psycopg.connect(dsn) as conn:
        assert conn.execute("select sample_text from voices where id = 'voice-2'").fetchone() == (
            "What the sample says.",
        )


async def test_transcribed_recordings_are_kept_to_be_played_and_transcribed_again(
    night, state, dsn, worker
):
    today = int((datetime.now().astimezone() - timedelta(minutes=30)).timestamp() * 1000)
    recorded(state, "watch-a", today)
    await night.run()
    kept = state / "ambient" / "kept" / "watch-a" / f"{today}.ogg"
    assert kept.read_bytes() == b"OggS piece"
    with psycopg.connect(dsn) as conn:
        first = conn.execute("select id from lines where piece = %s", (today,)).fetchall()
        heard = conn.execute(
            "select id, seconds, media_seconds, prints, print_seconds from voices order by id"
        ).fetchall()
    assert len(first) == 3

    assert await night.redo({date.today()}) == 1 and not kept.exists()
    assert await night.redo({date.today()}) == 1
    assert night.status()["again"] == 1
    night.running = True
    with pytest.raises(NightBusy):
        await night.redo(None)
    night.running = False
    result = await night.run()
    assert result["done"] == 1 and len(worker["pieces"]) == 2
    with psycopg.connect(dsn) as conn:
        again = conn.execute("select id from lines where piece = %s", (today,)).fetchall()
        # the voices learned from it the first time: nothing's counted twice
        assert (
            conn.execute(
                "select id, seconds, media_seconds, prints, print_seconds from voices order by id"
            ).fetchall()
            == heard
        )
    # the lines were replaced, not added to
    assert len(again) == 3 and set(again).isdisjoint(first)
    assert kept.exists() and night.status()["again"] == 0

    # queued for the oldest day still kept: heard tonight before it's let go
    night.settings.keep(audio=1)
    old = int((datetime.now().astimezone() - timedelta(days=1, hours=1)).timestamp() * 1000)
    queued = state / "ambient" / "redo" / "watch-a" / f"{old}.ogg"
    queued.write_bytes(b"OggS old piece")
    await night.run()
    assert len(worker["pieces"]) == 3 and not queued.exists()

    # queued, and its day's transcript forgotten meanwhile: not brought back
    night.settings.keep(days=1)
    older = int((datetime.now().astimezone() - timedelta(days=2)).timestamp() * 1000)
    queued = state / "ambient" / "redo" / "watch-a" / f"{older}.ogg"
    queued.write_bytes(b"OggS older piece")
    await night.run()
    assert len(worker["pieces"]) == 3 and not queued.exists()

    # queued, and the worker down: the night tried, and it's let go on time
    night.settings.keep(days=30, audio=0)
    queued = state / "ambient" / "redo" / "watch-a" / f"{today}.ogg"
    queued.write_bytes(b"OggS piece")
    worker["fail"] = "down"
    await night.run()
    assert not queued.exists()

    # none kept: deleted once transcribed, and what was kept goes at the next night
    night.settings.keep(audio=0)
    recorded(state, "watch-a", today + 60_000)
    await night.run()
    assert not (state / "ambient" / "kept" / "watch-a" / f"{today + 60_000}.ogg").exists()
    assert not kept.exists()


async def test_a_voice_forgotten_while_the_worker_has_the_piece_gets_no_sample_back(
    night, state, dsn, worker
):
    # voice-2 asked for a new sample; the worker hears it and cuts one, while
    # the user forgets voice-2
    worker["voices"] = [
        {
            "id": "voice-2",
            "prints": [{"print": [0.0, 1.0], "seconds": 70.0}],
            "print": [0.0, 1.0],
            "seconds": 70.0,
            "media_seconds": 0.0,
            "new": False,
            "heard": [{"print": [0.0, 1.0], "seconds": 10.0}],
        }
    ]
    worker["samples"] = {"voice-2": {"audio": base64.b64encode(b"OggS-2b").decode(), "text": "Hi."}}
    store = VoiceStore(night.database, night.ambient)
    worker["during"] = lambda: store.forget("voice-2")
    recorded(state, "watch-a", PIECE + 600_000)
    assert (await night.run())["done"] == 1
    assert not (state / "ambient" / "samples" / "voice-2.ogg").exists()
    with psycopg.connect(dsn) as conn:
        assert conn.execute("select 1 from voices where id = 'voice-2'").fetchone() is None


def test_a_merge_waiting_on_a_night_keeping_a_piece_waits_its_turn(night, dsn, monkeypatch):
    # the night keeps a piece in which voice-3 spoke, while the user merges
    # voice-3 into Sam (voice-1): each on a connection of its own
    with psycopg.connect(dsn) as conn:
        conn.execute(
            "insert into voices (id, prints, print_seconds, seconds) values"
            " ('voice-3', '{{0.6,0.8}}', '{30}', 30)"
        )
    sent = night._voices()
    piece = PIECE + 600_000
    answer = {
        "lines": [{"start": 1.0, "end": 2.0, "voice": "voice-3", "text": "Hello."}],
        "voices": [
            {
                "id": "voice-3",
                "prints": [{"print": [0.6, 0.8], "seconds": 40.0}],
                "print": [0.6, 0.8],
                "seconds": 40.0,
                "media_seconds": 0.0,
                "new": False,
                "heard": [{"print": [0.6, 0.8], "seconds": 10.0}],
            }
        ],
        "next": 4,
        "samples": {},
    }
    # the night stops once it has locked the voices it needs...
    # each wait is only a bound so a broken run fails instead of hanging: the
    # steps take milliseconds on a local database; 10 s for one to happen, and
    # 20 s for a thread to finish (above PostgreSQL's 1 s deadlock_timeout,
    # after which it would raise DeadlockDetected, so a deadlock still shows)
    locked, go = threading.Event(), threading.Event()
    real = nights.prints_of

    def pausing(*args):
        if not locked.is_set():
            locked.set()
            assert go.wait(10)
        return real(*args)

    monkeypatch.setattr(nights, "prints_of", pausing)
    done = {}

    def run(name, work):
        try:
            done[name] = work()
        except Exception as e:  # noqa: BLE001 - what failed is what's checked
            done[name] = e

    store = VoiceStore(night.database, night.ambient)
    keeping = threading.Thread(
        target=run, args=("night", lambda: night._keep(piece, "watch-a", answer, False, sent))
    )
    keeping.start()
    assert locked.wait(10)
    merging = threading.Thread(
        target=run, args=("merge", lambda: store.merge("voice-3", "voice-1"))
    )
    merging.start()
    # ...till the merge waits on a lock, then goes on
    with psycopg.connect(dsn, autocommit=True) as conn:
        for _ in range(200):
            waiting = conn.execute(
                """select count(*) from pg_stat_activity
                   where datname = current_database() and wait_event_type = 'Lock'"""
            ).fetchone()[0]
            if waiting:
                break
            time.sleep(0.05)
    go.set()
    keeping.join(20)
    merging.join(20)
    # neither was taken for a deadlock: the merge came after, and took the line
    assert done == {"night": piece, "merge": 1}
    with psycopg.connect(dsn) as conn:
        assert conn.execute("select voice from lines where piece = %s", (piece,)).fetchall() == [
            ("voice-1",)
        ]
        assert conn.execute("select seconds from voices where id = 'voice-1'").fetchone() == (
            640.0,
        )


async def test_a_merge_while_the_worker_has_the_piece_keeps_both_voices_prints(
    night, state, dsn, worker
):
    # the worker hears Sam (voice-1, sent as [1, 0] from 600 s) for 100 s,
    # close to that print, and learns it into it
    heard = [0.8, 0.6]
    learned = [(600 + 0.8 * 100) / 700, 0.6 * 100 / 700]
    worker["voices"] = [
        {
            "id": "voice-1",
            "prints": [{"print": learned, "seconds": 700.0}],
            "print": learned,
            "seconds": 700.0,
            "media_seconds": 0.0,
            "new": False,
            "heard": [{"print": heard, "seconds": 100.0}],
        }
    ]
    # meanwhile the user merges voice-2 ([0, 1], 60 s) into Sam
    store = VoiceStore(night.database, night.ambient)
    worker["during"] = lambda: store.merge("voice-2", "voice-1")
    recorded(state, "watch-a", PIECE + 600_000)
    assert (await night.run())["done"] == 1
    with psycopg.connect(dsn) as conn:
        prints, seconds_each, seconds = conn.execute(
            "select prints, print_seconds, seconds from voices where id = 'voice-1'"
        ).fetchone()
    # the merge's print stands beside the one the piece taught
    assert seconds == 760.0 and seconds_each == [700.0, 60.0]
    assert prints[0] == pytest.approx(learned) and prints[1] == [0.0, 1.0]

    # a worker from before `heard`: its seconds count, the merged prints stay
    worker["voices"][0]["seconds"] = 860.0
    del worker["voices"][0]["heard"]
    worker["during"] = lambda: store.merge("voice-3", "voice-1")
    with psycopg.connect(dsn) as conn:
        conn.execute(
            "insert into voices (id, prints, print_seconds, seconds) values ('voice-3', '{{0,-1}}', '{5}', 5)"
        )
    recorded(state, "watch-a", PIECE + 1_200_000)
    assert (await night.run())["done"] == 1
    with psycopg.connect(dsn) as conn:
        assert conn.execute(
            "select print_seconds, seconds from voices where id = 'voice-1'"
        ).fetchone() == ([700.0, 60.0, 5.0], 865.0)


async def test_a_piece_sent_again_is_kept_as_the_database_has_it(night, state, dsn):
    # two watches began the same millisecond: the second is kept a millisecond on
    recorded(state, "watch-a", PIECE + 600_000)
    recorded(state, "watch-b", PIECE + 600_000)
    night.settings.keep(audio=30)
    await night.run()
    kept = state / "ambient" / "kept" / "watch-b"
    assert [p.name for p in kept.iterdir()] == [f"{PIECE + 600_001}.ogg"]
    # watch-b sends it again: its audio stays where its lines point, once
    recorded(state, "watch-b", PIECE + 600_000, b"OggS again")
    await night.run()
    assert [(p.name, p.read_bytes()) for p in kept.iterdir()] == [
        (f"{PIECE + 600_001}.ogg", b"OggS again")
    ]


async def test_a_worker_that_fails_leaves_the_audio_for_tomorrow_and_says_so(night, state, worker):
    piece = recorded(state, "watch-a", PIECE + 600_000)
    worker["fail"] = "down"
    result = await night.run()
    assert "failed" in result and piece.exists()
    assert night.told and "stopped" in night.told[0]


async def test_unreadable_audio_is_set_aside_after_three_nights(night, state):
    piece = recorded(state, "watch-a", PIECE + 600_000, b"junk")
    for _ in range(2):
        await night.run()
        assert piece.exists()
    result = await night.run()
    assert result["set_aside"] == 1 and not piece.exists()
    assert (state / "ambient" / "failed" / "watch-a" / piece.name).exists()


async def test_days_older_than_kept_are_forgotten_with_their_notes(night, dsn):
    with psycopg.connect(dsn) as conn:
        conn.execute("insert into day_notes (day, text) values ('2026-11-30', 'Coffee with Sam.')")
        conn.execute("insert into day_notes (day, text) values (current_date, 'Today.')")
    age = (date.today() - date(2026, 11, 30)).days
    night.settings.keep(max(1, age - 1))
    result = await night.run()
    assert result["forgotten"] == 1
    assert lines(dsn) == []
    with psycopg.connect(dsn) as conn:
        assert [r[0] for r in conn.execute("select text from day_notes")] == ["Today."]


async def test_pieces_from_before_pairing_are_taken_over(dsn, state, tmp_path, worker):
    folder = state / "ambient"
    (folder / "incoming").mkdir(parents=True)
    (folder / "failed").mkdir()
    (folder / "tries").mkdir()
    (folder / "incoming" / f"{PIECE}.ogg").write_bytes(b"OggS old")
    (folder / "failed" / f"{PIECE + 1}.ogg").write_bytes(b"OggS bad")
    (folder / "tries" / str(PIECE)).write_text("2")
    token = tmp_path / "worker_token"
    token.write_text("w" * 32)
    pool = db.pool(dsn)
    found = Night(
        pool, folder, Worker(worker["url"], token), Settings(state / "settings.json"), print
    )
    before = "watch-from-before-pairing"
    assert (folder / "incoming" / before / f"{PIECE}.ogg").exists()
    assert (folder / "failed" / before / f"{PIECE + 1}.ogg").exists()
    assert (folder / "tries" / f"{before}-{PIECE}").read_text() == "2"
    assert found.status()["waiting"] == 1
    pool.close()
