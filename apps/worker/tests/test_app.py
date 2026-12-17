"""The service's routes, with stand-ins for the models (no GPU needed)."""

import asyncio
import base64
import io
import json
import threading
from pathlib import Path

import aiohttp
import numpy as np
import pytest
import soundfile

from bitty_worker import app as service
from bitty_worker import hear, night, speak
from bitty_worker.judge import Endpoint

TOKEN = "t" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}
JUDGE = {"url": "http://192.0.2.5:8080/v1", "model": "small", "key": "sk-test"}


class Ears:
    def __init__(self):
        self.heard = []
        self.asked = []

    def hear(self, pcm: bytes, languages=("en",), names=()) -> str:
        self.heard.append(len(pcm))
        self.asked.append((languages, names))
        return hear.Heard("turn off the lights", languages[-1])

    def hear_samples(self, samples, languages=("en",), names=()) -> str:
        self.heard.append(len(samples))
        return hear.Heard("a sample", languages[0])


class Mouth:
    def voices(self):
        return [{"id": "test:one", "name": "One", "about": "a test voice"}]

    def voice_ids(self):
        return {"test:one"}

    def say(self, text, voice):
        return np.zeros(speak.RATE // 10, dtype="<i2").tobytes()


@pytest.fixture
def ears():
    return Ears()


@pytest.fixture
async def client(aiohttp_client, tmp_path: Path, ears):
    token = tmp_path / "token"
    token.write_text(TOKEN + "\n")
    return await aiohttp_client(service.make_app(token, ears, Mouth(), load_night=Loaded))


class Loaded:
    """The night's models, as far as the routes care."""

    def free(self):
        pass


async def test_only_the_token_gets_in(client):
    assert (await client.get("/health")).status == 200
    assert (await client.get("/v1/voices")).status == 401
    assert (await client.get("/v1/voices", headers={"Authorization": "Bearer nope"})).status == 401
    assert (await client.get("/v1/voices", headers=AUTH)).status == 200


async def test_what_streams_in_is_heard_as_a_whole(client, ears):
    second = np.zeros(hear.RATE, dtype="<i2").tobytes()

    async def speech():
        for _ in range(3):
            yield second

    response = await client.post("/v1/hear", data=speech(), headers=AUTH)
    assert response.status == 200
    body = await response.json()
    assert body["text"] == "turn off the lights" and body["seconds"] == 3.0
    assert ears.heard == [3 * len(second)]


async def test_speech_is_heard_in_the_users_languages_with_her_names(client, ears):
    second = b"\0\0" * hear.RATE
    route = "/v1/hear?languages=en,hi&names=Bitty,hey%20Nova"
    assert (await client.post(route, data=second, headers=AUTH)).status == 200
    assert ears.asked[-1] == (("en", "hi"), ("Bitty", "hey Nova"))
    heard = await client.post(route, data=second, headers=AUTH)
    assert (await heard.json())["language"] == "hi"
    assert (await client.post("/v1/hear", data=second, headers=AUTH)).status == 200
    assert ears.asked[-1] == (("en",), ())
    for wrong in ("languages=EN", "languages=en;hi", "names=Bitty!", "names=" + ",".join(["a b"] * 6)):
        assert (await client.post(f"/v1/hear?{wrong}", data=second, headers=AUTH)).status == 400
    # her name in any alphabet
    assert (await client.post("/v1/hear?names=Zoë,नोवा", data=second, headers=AUTH)).status == 200
    assert ears.asked[-1] == (("en",), ("Zoë", "नोवा"))


async def test_too_much_to_hear_is_refused(client):
    response = await client.post("/v1/hear", data=b"\0" * (service.MAX_HEAR_BYTES + 2), headers=AUTH)
    assert response.status == 413


async def test_a_reply_is_spoken_as_pcm_in_a_known_voice(client):
    response = await client.post("/v1/say", json={"text": "Done.", "voice": "test:one"}, headers=AUTH)
    assert response.status == 200
    assert response.headers["X-Sample-Rate"] == str(speak.RATE)
    assert len(await response.read()) == speak.RATE // 10 * 2
    unknown = await client.post("/v1/say", json={"text": "Done.", "voice": "nobody"}, headers=AUTH)
    assert unknown.status == 400
    assert (await client.post("/v1/say", json={"text": " "}, headers=AUTH)).status == 400


def test_whisper_hears_english_with_the_deployment_s_vocabulary_and_drops_noise():
    class Segment:
        def __init__(self, text, no_speech_prob=0.05, avg_logprob=-0.2):
            self.text, self.no_speech_prob, self.avg_logprob = text, no_speech_prob, avg_logprob

    class Model:
        def transcribe(
            self, samples, language, beam_size, initial_prompt, condition_on_previous_text, vad_filter
        ):
            assert samples.dtype == np.float32 and language == "en" and vad_filter
            assert initial_prompt == "Bitty, Kitchen, Garage."
            return iter(
                [
                    Segment(" Turn off"),
                    Segment(" the kitchen."),
                    Segment(" Thank you.", no_speech_prob=0.9),  # made up from silence
                    Segment(" you", avg_logprob=-1.6),
                ]
            ), None

    ears = hear.Ears(Model(), vocabulary="Kitchen, Garage")
    assert ears.hear(np.ones(hear.RATE, dtype="<i2").tobytes()) == ("Turn off the kitchen.", "en")
    assert ears.hear(b"\0\0" * 100).text == ""  # too short to be speech


def test_whisper_hears_a_long_question_whole_and_its_language_in_the_same_pass():
    class Info:
        def __init__(self, language):
            self.language, self.all_language_probs = language, [("fr", 0.6), ("hi", 0.3), ("en", 0.1)]

    class Model:
        def __init__(self, detected):
            self.detected, self.asked = detected, []

        def transcribe(self, samples, language, **_kw):
            self.asked.append((len(samples), language))
            segment = type("Segment", (), {"text": " ok", "no_speech_prob": 0.0, "avg_logprob": 0.0})
            return iter([segment]), Info(language or self.detected)

    long = np.ones(34 * hear.RATE, dtype="<i2").tobytes()
    heard = Model("hi")
    assert hear.Ears(heard).hear(long, ("en", "hi")) == ("ok", "hi")
    # once, all 34 s of it
    assert heard.asked == [(34 * hear.RATE, None)]
    # heard as a language not theirs: again, in the likeliest of theirs
    wrong = Model("fr")
    assert hear.Ears(wrong).hear(long, ("en", "hi")).language == "hi"
    assert [language for _, language in wrong.asked] == [None, "hi"]


def test_kokoro_speaks_pcm_in_the_voice_asked_for():
    asked = []

    def pipeline(text, voice):
        asked.append(voice)
        yield None, None, np.full(speak.RATE // 2, 0.5, dtype=np.float32)

    mouth = speak.Mouth({"a": pipeline, "b": pipeline})
    pcm = mouth.say("Done.", "bf_emma")
    assert len(pcm) == speak.RATE // 2 * 2 and np.frombuffer(pcm, "<i2")[0] == 16383
    mouth.say("Done.", None)
    assert asked == ["bf_emma", speak.VOICES[0][0]]


def _ogg(seconds=1.0) -> bytes:
    out = io.BytesIO()
    soundfile.write(
        out, np.zeros(int(night.RATE * seconds), dtype=np.float32), night.RATE, format="OGG", subtype="OPUS"
    )
    return out.getvalue()


async def test_a_samples_ogg_is_heard_too(client, ears):
    response = await client.post("/v1/hear", data=_ogg(), headers=AUTH | {"Content-Type": "audio/ogg"})
    assert response.status == 200
    assert (await response.json())["text"] == "a sample"
    junk = await client.post("/v1/hear", data=b"junk" * 100, headers=AUTH | {"Content-Type": "audio/ogg"})
    assert junk.status == 422


async def test_the_nights_models_are_prepared_ahead(client):
    assert (await (await client.get("/v1/night", headers=AUTH)).json())["state"] == "unloaded"
    assert (await client.post("/v1/night/prepare", headers=AUTH)).status == 202
    for _ in range(50):
        state = (await (await client.get("/v1/night", headers=AUTH)).json())["state"]
        if state == "ready":
            break
        await asyncio.sleep(0.02)
    assert state == "ready"


async def test_a_piece_comes_back_as_lines_and_voices_with_samples_in_base64(client, monkeypatch):
    asked = {}

    def listen(models, known, audio, languages, words):
        asked.update(known=known, languages=languages, seconds=len(audio) / night.RATE, words=words)
        asked["thread"] = threading.current_thread().name
        return "listened"

    def judged(listened, judge):
        assert listened == "listened"
        # the judge waits on the network, never on the GPU's thread
        assert not threading.current_thread().name.startswith("gpu")
        asked["judge"] = judge
        return {
            "lines": [],
            "voices": [],
            "next": 2,
            "samples": {"voice-1": {"audio": b"OggS", "text": "hi"}},
        }

    monkeypatch.setattr(night, "listen", listen)
    monkeypatch.setattr(night, "judged", judged)
    form = aiohttp.FormData()
    form.add_field(
        "meta",
        json.dumps({"languages": ["en"], "voices": {"voices": [], "next": 1}, "judges": [JUDGE]}),
        content_type="application/json",
    )
    form.add_field("audio", _ogg(2.0), content_type="audio/ogg", filename="piece.ogg")
    response = await client.post("/v1/night/piece", data=form, headers=AUTH)
    assert response.status == 200
    body = await response.json()
    assert body["samples"]["voice-1"] == {"audio": base64.b64encode(b"OggS").decode(), "text": "hi"}
    assert asked["languages"] == ("en",) and asked["seconds"] == pytest.approx(2.0, abs=0.1)
    assert asked["thread"].startswith("gpu") and asked["words"] is None
    # the judges come with the piece; the worker keeps none of its own
    assert asked["judge"].endpoints == [Endpoint("http://192.0.2.5:8080/v1", "small", "sk-test")]

    junk = aiohttp.FormData()
    junk.add_field("meta", json.dumps({"languages": ["en"], "voices": {}}), content_type="application/json")
    junk.add_field("audio", b"junk" * 100, content_type="audio/ogg", filename="piece.ogg")
    assert (await client.post("/v1/night/piece", data=junk, headers=AUTH)).status == 422

    wrong = aiohttp.FormData()
    wrong.add_field("meta", json.dumps({"languages": ["EN!"], "voices": {}}), content_type="application/json")
    wrong.add_field("audio", _ogg(), content_type="audio/ogg", filename="piece.ogg")
    assert (await client.post("/v1/night/piece", data=wrong, headers=AUTH)).status == 400


async def test_the_judges_are_checked_for_the_console(client):
    down = {"url": "http://127.0.0.1:9/v1", "model": "small", "key": None}
    response = await client.post("/v1/judges/check", json={"judges": [down]}, headers=AUTH)
    [found] = (await response.json())["judges"]
    assert found["answers"] is False
    bad = await client.post("/v1/judges/check", json={"judges": [{"url": "x"}]}, headers=AUTH)
    assert bad.status == 400


async def test_while_the_night_works_live_requests_are_turned_away_at_once(client):
    client.server.app[service.STATE]["pieces"] = 1
    assert (await client.post("/v1/say", json={"text": "Done."}, headers=AUTH)).status == 503
    assert (await client.post("/v1/hear", data=b"\0\0" * 100, headers=AUTH)).status == 503


async def test_while_the_nights_models_load_she_still_hears_and_speaks(aiohttp_client, tmp_path, ears):
    token = tmp_path / "token"
    token.write_text(TOKEN)
    loading, loaded = threading.Event(), threading.Event()

    def load():
        loading.set()
        loaded.wait(10)
        return Loaded()

    client = await aiohttp_client(service.make_app(token, ears, Mouth(), load_night=load))
    assert (await client.post("/v1/night/prepare", headers=AUTH)).status == 202
    assert await asyncio.to_thread(loading.wait, 5)
    try:
        assert (await client.post("/v1/hear", data=b"\0\0" * hear.RATE, headers=AUTH)).status == 200
        assert (await client.post("/v1/say", json={"text": "Done."}, headers=AUTH)).status == 200
        assert (await (await client.get("/v1/night", headers=AUTH)).json())["state"] == "loading"
    finally:
        loaded.set()


async def test_a_piece_queued_while_the_question_streams_in_turns_it_away(client, ears):
    second = np.zeros(hear.RATE, dtype="<i2").tobytes()
    app = client.server.app

    async def speech():
        yield second
        # the night's piece comes meanwhile
        app[service.STATE]["pieces"] += 1
        yield second

    try:
        assert (await client.post("/v1/hear", data=speech(), headers=AUTH)).status == 503
    finally:
        app[service.STATE]["pieces"] -= 1
    assert ears.heard == []


async def test_idle_models_are_not_freed_from_under_a_piece(client):
    freed = []
    app = client.server.app
    app[service.NIGHT].free = lambda: freed.append(True)
    app[service.STATE]["pieces"] = 1
    service._free(app)
    assert freed == []
    app[service.STATE]["pieces"] = 0
    service._free(app)
    assert freed == [True]


async def test_a_servers_words_for_a_piece_are_awaited_off_the_gpu(aiohttp_client, tmp_path, monkeypatch):
    token = tmp_path / "token"
    token.write_text(TOKEN)
    asked = {}

    class Remote(Ears):
        on_gpu = False

        def words(self, audio, languages):
            asked["words_on"] = threading.current_thread().name
            return ["a word"]

    def listen(models, known, audio, languages, words):
        asked["words"] = words
        return "listened"

    monkeypatch.setattr(night, "listen", listen)
    nothing = {"lines": [], "voices": [], "next": 1, "samples": {}}
    monkeypatch.setattr(night, "judged", lambda listened, judge: nothing)
    client = await aiohttp_client(service.make_app(token, Remote(), Mouth(), load_night=Loaded))
    form = aiohttp.FormData()
    form.add_field("meta", json.dumps({"languages": ["en"], "voices": {}}), content_type="application/json")
    form.add_field("audio", _ogg(2.0), content_type="audio/ogg", filename="piece.ogg")
    assert (await client.post("/v1/night/piece", data=form, headers=AUTH)).status == 200
    assert asked["words"] == ["a word"] and not asked["words_on"].startswith("gpu")
