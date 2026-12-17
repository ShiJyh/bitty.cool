"""The ears on a transcription server: what's sent, what's kept, and the
night's times and languages, against a stand-in OpenAI-compatible server."""

import json
import threading
from email.parser import BytesParser
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, HTTPServer

import numpy as np
import pytest
from faster_whisper import vad
from test_app import AUTH, TOKEN, Mouth

from bitty_worker import app as service
from bitty_worker import hear
from bitty_worker.hear import RemoteEars
from bitty_worker.speakers import Turn, utterances

SECOND = hear.RATE


@pytest.fixture
def server():
    """Answers each transcription with the next of `answers`; keeps the
    fields each was asked with."""
    state = {"answers": [], "asked": []}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            form = BytesParser(policy=HTTP).parsebytes(
                f"Content-Type: {self.headers['Content-Type']}\r\n\r\n".encode() + body
            )
            fields = {}
            for part in form.iter_parts():
                name = part.get_param("name", header="content-disposition")
                value = part.get_payload(decode=True)
                fields.setdefault(name, []).append(value if name == "file" else value.decode())
            state["asked"].append((self.path, self.headers.get("Authorization"), fields))
            if not state["answers"]:
                self.send_response(500)
                self.end_headers()
                return
            data = json.dumps(state["answers"].pop(0)).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    http = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{http.server_port}/v1"
    yield state
    http.shutdown()


@pytest.fixture
def speech(monkeypatch):
    """Silero's voice detector, standing in: speech from 1 to 2 s and from 3 to
    4 s of whatever it's given."""
    chunks = [{"start": SECOND, "end": 2 * SECOND}, {"start": 3 * SECOND, "end": 4 * SECOND}]
    monkeypatch.setattr(vad, "get_speech_timestamps", lambda samples: chunks)


def segment(text, no_speech_prob=0.05, avg_logprob=-0.2):
    return {"text": text, "no_speech_prob": no_speech_prob, "avg_logprob": avg_logprob}


def test_live_it_sends_only_the_speech_with_the_vocabulary_and_drops_noise(server, speech, tmp_path):
    key = tmp_path / "asr_key"
    key.write_text("sk-asr\n")
    server["answers"].append(
        {
            "text": "Turn off the kitchen. Thank you.",
            "segments": [
                segment(" Turn off"),
                segment(" the kitchen."),
                segment(" Thank you.", no_speech_prob=0.9),
                segment(" you", avg_logprob=-1.6),
            ],
        }
    )
    ears = RemoteEars(server["url"], "whisper-large-v3-turbo", key, vocabulary="Kitchen, Garage")
    assert ears.hear(np.ones(5 * SECOND, dtype="<i2").tobytes()) == ("Turn off the kitchen.", "en")
    path, auth, fields = server["asked"][0]
    assert path == "/v1/audio/transcriptions" and auth == "Bearer sk-asr"
    assert fields["model"] == ["whisper-large-v3-turbo"] and fields["language"] == ["en"]
    assert fields["prompt"] == ["Bitty, Kitchen, Garage."]
    assert fields["response_format"] == ["verbose_json"]
    assert fields["file"][0][:4] == b"fLaC"
    # too short to be speech: nothing asked
    assert ears.hear(b"\0\0" * 100).text == ""
    assert len(server["asked"]) == 1


def test_live_in_english_and_hindi_it_is_held_to_them_with_her_names(server, speech):
    server["answers"].append(
        {
            "text": "Bonjour",
            "language": "french",
            "segments": [segment(" Bonjour")],
            "language_probabilities": {"fr": 0.5, "hi": 0.3, "en": 0.2},
        }
    )
    server["answers"].append(
        {"text": "Bitty, light band karo", "segments": [segment(" Bitty, light band karo")]}
    )
    ears = RemoteEars(server["url"], "whisper-large-v3-turbo")
    heard = ears.hear(np.ones(5 * SECOND, dtype="<i2").tobytes(), ("en", "hi"), ("Bitty", "Nova"))
    assert heard == ("Bitty, light band karo", "hi")
    first, again = server["asked"][0][2], server["asked"][1][2]
    # asked first without a language, then in the likeliest of the user's
    assert "language" not in first and again["language"] == ["hi"]
    assert first["prompt"] == ["Bitty, Nova."]


def test_the_nights_words_keep_their_times_in_the_piece(server, speech):
    server["answers"].append(
        {
            "language": "en",
            "text": "Morning again.",
            # in the speech joined: 0-1 s is the piece's 1-2 s, 1-2 s its 3-4 s
            "words": [
                {"word": " Morning", "start": 0.2, "end": 0.6},
                {"word": " again.", "start": 1.1, "end": 1.5},
            ],
        }
    )
    words = RemoteEars(server["url"], "m").words(np.zeros(5 * SECOND, dtype=np.float32), ("en",))
    assert [(w.start, w.end, w.text) for w in words] == [
        (1.2, 1.6, " Morning"),
        (3.1, 3.5, " again."),
    ]
    _, _, fields = server["asked"][0]
    assert fields["timestamp_granularities[]"] == ["word", "segment"]
    assert "language" not in fields


def test_the_night_is_held_to_the_languages_spoken_around_the_user(server, speech):
    word = {"word": " Hola", "start": 0.0, "end": 0.4}
    server["answers"] += [
        {"language": "french", "text": "Hola", "words": [word]},
        {"language": "spanish", "text": "Hola", "words": [word]},
    ]
    ears = RemoteEars(server["url"], "m")
    assert ears.words(np.zeros(5 * SECOND, dtype=np.float32), ("es", "en"))
    # what it detected wasn't one of them: heard again in the first
    assert server["asked"][1][2]["language"] == ["es"]
    server["answers"].append({"language": "spanish", "text": "Hola", "words": [word]})
    ears.words(np.zeros(5 * SECOND, dtype=np.float32), ("en", "es"))
    assert len(server["asked"]) == 3


def test_a_server_that_fails_is_unavailable(server, speech):
    with pytest.raises(hear.Unavailable):
        RemoteEars(server["url"], "m").hear(np.ones(5 * SECOND, dtype="<i2").tobytes())


def test_the_environment_chooses_the_ears(monkeypatch):
    monkeypatch.setenv("BITTY_WORKER_ASR_URL", "http://192.0.2.5:8000/v1/")
    monkeypatch.setenv("BITTY_WORKER_ASR_MODEL", "whisper-large-v3-turbo")
    found = hear.ears()
    assert isinstance(found, RemoteEars) and found.url == "http://192.0.2.5:8000/v1"
    monkeypatch.delenv("BITTY_WORKER_ASR_MODEL")
    with pytest.raises(SystemExit):
        hear.ears()


async def test_while_the_server_fails_the_watch_hears_on_its_own(aiohttp_client, tmp_path, speech):
    token = tmp_path / "token"
    token.write_text(TOKEN)
    app = service.make_app(token, RemoteEars("http://127.0.0.1:9/v1", "m"), Mouth())
    client = await aiohttp_client(app)
    pcm = np.ones(5 * SECOND, dtype="<i2").tobytes()
    assert (await client.post("/v1/hear", data=pcm, headers=AUTH)).status == 503


async def test_a_servers_ears_hear_while_a_piece_is_on_the_gpu(aiohttp_client, tmp_path, server, speech):
    token = tmp_path / "token"
    token.write_text(TOKEN)
    app = service.make_app(token, RemoteEars(server["url"], "m"), Mouth())
    client = await aiohttp_client(app)
    app[service.STATE]["pieces"] = 1
    server["answers"].append({"text": "Lights off.", "segments": [segment(" Lights off.")]})
    pcm = np.ones(5 * SECOND, dtype="<i2").tobytes()
    response = await client.post("/v1/hear", data=pcm, headers=AUTH)
    assert response.status == 200 and (await response.json())["text"] == "Lights off."
    # speaking is still the GPU's
    assert (await client.post("/v1/say", json={"text": "Done."}, headers=AUTH)).status == 503


def test_trimmed_words_get_their_spaces_back_and_unspaced_languages_none(server, speech):
    server["answers"] += [
        {
            "language": "en",
            "text": "One two.",
            "words": [{"word": "One", "start": 0.1, "end": 0.3}, {"word": "two.", "start": 0.4, "end": 0.6}],
        },
        {
            "language": "ja",
            "text": "こんにちは世界",
            "words": [
                {"word": "こんにちは", "start": 0.1, "end": 0.5},
                {"word": "世界", "start": 0.5, "end": 0.8},
            ],
        },
    ]
    ears = RemoteEars(server["url"], "m")
    assert "".join(w.text for w in ears.words(np.zeros(5 * SECOND, dtype=np.float32), ("en",))) == "One two."
    assert (
        "".join(w.text for w in ears.words(np.zeros(5 * SECOND, dtype=np.float32), ("ja",)))
        == "こんにちは世界"
    )


def test_words_without_their_times_keep_the_piece_for_another_night(server, speech):
    server["answers"].append(
        {"language": "en", "text": "Morning again.", "segments": [segment("Morning again.")]}
    )
    with pytest.raises(hear.Unavailable):
        RemoteEars(server["url"], "m").words(np.zeros(5 * SECOND, dtype=np.float32), ("en",))


@pytest.mark.parametrize(
    "answer",
    [
        # timed words for the first segment only
        {
            "language": "en",
            "text": "Morning. Again.",
            "segments": [
                segment("Morning.") | {"words": [{"word": " Morning.", "start": 0.1, "end": 0.5}]},
                segment("Again."),
            ],
        },
        {"error": {"message": "model not found"}},
        {"detail": "something else"},
    ],
)
def test_an_answer_that_isnt_a_whole_timed_transcription_keeps_the_piece(server, speech, answer):
    server["answers"].append(answer)
    with pytest.raises(hear.Unavailable):
        RemoteEars(server["url"], "m").words(np.zeros(5 * SECOND, dtype=np.float32), ("en",))


def test_an_empty_transcription_is_silence(server, speech):
    server["answers"].append({"language": "en", "text": "", "segments": []})
    assert RemoteEars(server["url"], "m").words(np.zeros(5 * SECOND, dtype=np.float32), ("en",)) == []


def test_whispers_tokens_are_joined_into_words(server, speech):
    # whisper.cpp's server: Whisper's tokens with their times, a space before
    # each word and none before the rest of one, punctuation included
    tokens = [(" Bit", 0.1, 0.3), ("ty", 0.3, 0.5), (",", 0.5, 0.55), (" hi", 1.1, 1.4), (".", 1.4, 1.45)]
    server["answers"].append(
        {
            "language": "english",
            "text": " Bitty, hi.",
            "segments": [
                segment(" Bitty, hi.") | {"words": [{"word": w, "start": a, "end": b} for w, a, b in tokens]}
            ],
        }
    )
    words = RemoteEars(server["url"], "m").words(np.zeros(5 * SECOND, dtype=np.float32), ("en",))
    assert [(w.text, w.start, w.end) for w in words] == [(" Bitty,", 1.1, 1.55), (" hi.", 3.1, 3.45)]


def test_a_language_not_allowed_is_heard_again_in_the_likeliest_allowed(server, speech):
    word = {"word": " Hola", "start": 0.0, "end": 0.4}
    server["answers"] += [
        {
            "language": "french",
            "language_probabilities": {"fr": 0.5, "en": 0.1, "es": 0.4},
            "text": "Hola",
            "words": [word],
        },
        {"language": "spanish", "text": "Hola", "words": [word]},
    ]
    RemoteEars(server["url"], "m").words(np.zeros(5 * SECOND, dtype=np.float32), ("en", "es"))
    assert server["asked"][1][2]["language"] == ["es"]


def test_in_a_language_without_spaces_each_token_keeps_its_speaker(server, speech):
    # one says hello, the other answers three seconds later; a space before the
    # first is no reason to join the second onto it
    tokens = [(" こんにちは。", 0.1, 0.6), ("はい。", 1.1, 1.4)]
    server["answers"].append(
        {
            "language": "japanese",
            "text": " こんにちは。はい。",
            "segments": [
                segment("こんにちは。はい。")
                | {"words": [{"word": w, "start": a, "end": b} for w, a, b in tokens]}
            ],
        }
    )
    words = RemoteEars(server["url"], "m").words(np.zeros(5 * SECOND, dtype=np.float32), ("ja",))
    said = utterances(words, [Turn(1.0, 2.0, "a"), Turn(3.0, 4.0, "b")])
    assert [(u.speaker, u.text.strip()) for u in said] == [("a", "こんにちは。"), ("b", "はい。")]


def test_tokens_are_joined_within_a_segment_only(server, speech):
    # the next segment, another speaker, starts without a space
    first = segment(" there.") | {"words": [{"word": " there.", "start": 0.1, "end": 0.4}]}
    second = segment("-Yes.") | {"words": [{"word": "-Yes.", "start": 1.1, "end": 1.4}]}
    server["answers"].append({"language": "en", "text": " there.-Yes.", "segments": [first, second]})
    words = RemoteEars(server["url"], "m").words(np.zeros(5 * SECOND, dtype=np.float32), ("en",))
    said = utterances(words, [Turn(1.0, 2.0, "a"), Turn(3.0, 4.0, "b")])
    assert [(u.speaker, u.text.strip()) for u in said] == [("a", "there."), ("b", "-Yes.")]


def test_a_language_is_known_by_its_code_or_its_name():
    assert [hear._language(s) for s in ("en", "english", "lao", "lo", "Japanese", "klingon")] == [
        "en",
        "en",
        "lo",
        "lo",
        "ja",
        None,
    ]


def test_words_that_drifted_out_of_their_segment_are_put_back_in_it(server, speech):
    # whisper.cpp with its own voice detection: the second segment's times are
    # right (1.0-1.6 s of what was sent), its words' are early and squeezed
    late = segment(" Yes, early.") | {
        "start": 1.0,
        "end": 1.6,
        "words": [{"word": " Yes,", "start": 0.2, "end": 0.3}, {"word": " early.", "start": 0.4, "end": 0.5}],
    }
    fine = segment(" Morning.") | {
        "start": 0.0,
        "end": 0.5,
        "words": [{"word": " Morning.", "start": 0.1, "end": 0.4}],
    }
    server["answers"].append({"language": "en", "text": " Morning. Yes, early.", "segments": [fine, late]})
    words = RemoteEars(server["url"], "m").words(np.zeros(5 * SECOND, dtype=np.float32), ("en",))
    # in the speech sent, then back in the piece (1-2 s, 3-4 s)
    assert [(w.text, w.start, w.end) for w in words] == [
        (" Morning.", 1.1, 1.4),
        (" Yes,", 3.0, 3.2),
        (" early.", 3.4, 3.6),
    ]


def test_words_that_end_late_but_start_in_their_segment_are_as_given(server, speech):
    # cutting silence only makes words early: a late end is no sign of it
    seg = segment(" Morning, all.") | {
        "start": 0.0,
        "end": 1.0,
        "words": [
            {"word": " Morning,", "start": 0.1, "end": 0.3},
            {"word": " all.", "start": 1.2, "end": 1.6},
        ],
    }
    server["answers"].append({"language": "en", "text": " Morning, all.", "segments": [seg]})
    words = RemoteEars(server["url"], "m").words(np.zeros(5 * SECOND, dtype=np.float32), ("en",))
    assert [(w.start, w.end) for w in words] == [(1.1, 1.3), (3.2, 3.6)]
