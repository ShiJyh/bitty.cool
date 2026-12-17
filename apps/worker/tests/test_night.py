import io
import json

import numpy as np
import pytest
import soundfile

from bitty_worker import media, night
from bitty_worker.judge import Heard
from bitty_worker.speakers import Turn, Voices, Word, average


class Judge:
    """Says what it was told to, and remembers what it was asked."""

    def __init__(self, played_back):
        self.said, self.asked = played_back, []

    def played_back(self, voices: dict[str, Heard]) -> set[str]:
        self.asked.append(voices)
        return self.said & set(voices)


class Models:
    """Models that hear a song, then two people."""

    languages = None

    def tags(self, audio):
        song = [media.Window(s, s + 10, music=0.9, speech=0.1, playback=0.2) for s in (0, 10)]
        return song + [media.Window(20, 40, music=0.0, speech=0.9, playback=0.0)]

    def words(self, audio, languages):
        self.languages = languages
        return [
            Word(5.0, 5.5, " la"),
            Word(6.0, 6.5, " la"),
            Word(21.0, 21.5, " Coffee?"),
            Word(23.0, 23.5, " Later,"),
            Word(23.5, 24.0, " thanks."),
            Word(31.0, 31.5, " Okay."),
        ]

    def turns(self, audio):
        return [Turn(0.0, 20.0, "speaker_0"), Turn(20.5, 22.0, "speaker_1"), Turn(22.5, 32.0, "speaker_2")]

    def voice_print(self, audio):
        # one voice per length of what's heard
        return np.random.default_rng(len(audio)).normal(size=8)


def _audio(seconds=40):
    return np.zeros(night.RATE * seconds, dtype=np.float32)


def test_a_song_is_a_line_of_its_own_and_makes_no_voice():
    voices = Voices({})
    piece = night.transcribe(Models(), voices, _audio(), ("en",))
    assert [(line["voice"] is None, line["text"]) for line in piece.lines] == [
        (True, "(music)"),
        (True, "Coffee?"),  # too short a turn to tell who it is
        (False, "Later, thanks."),
        (False, "Okay."),
    ]
    assert piece.lines[0]["music"] and piece.lines[0]["media"]
    assert piece.lines[0]["start"] == 0 and piece.lines[0]["end"] == 20
    # only the one who spoke long enough outside the song is a voice
    assert len(voices.known) == 1
    assert list(piece.seconds.values()) == [9.5]


def test_a_new_voices_sample_comes_with_the_words_it_holds():
    voices = Voices({})
    piece = night.transcribe(Models(), voices, _audio(), ("en",))
    [(voice, sample)] = piece.samples.items()
    # the five seconds in the middle of its longest turn: 24.75 to 29.75 s
    assert sample["text"] == ""
    assert soundfile.info(io.BytesIO(sample["audio"])).duration == pytest.approx(5.0, abs=0.1)
    assert voices.has_sample(voice)
    # once it has one, no other
    assert night.transcribe(Models(), voices, _audio(), ("en",)).samples == {}


def test_the_sample_text_is_what_is_said_in_it():
    class Talkative(Models):
        def words(self, audio, languages):
            return [
                Word(23.0, 23.5, " Before"),
                Word(26.0, 26.5, " in"),
                Word(27.0, 27.5, " it."),
                Word(31.0, 31.5, " After"),
            ]

    piece = night.transcribe(Talkative(), Voices({}), _audio(), ("en",))
    assert [s["text"] for s in piece.samples.values()] == ["in it."]


def test_the_answer_gives_only_what_the_piece_changed_of_the_voices():
    known = {
        "voices": [
            {"id": "voice-1", "name": "Sam", "print": [1.0] * 8, "seconds": 5.0, "sample": True},
            {"id": "voice-2", "name": None, "print": [-1.0] * 8, "seconds": 5.0, "sample": True},
        ],
        "next": 3,
    }
    models = Models()
    answer = night.answer(models, None, json.loads(json.dumps(known)), _audio(), ("en", "es"))
    assert models.languages == ("en", "es")
    # the one voice heard; names and marks aren't the piece's to send back
    [changed] = answer["voices"]
    assert set(changed) == {"id", "prints", "print", "seconds", "media_seconds", "new", "heard"}
    # and for a server that keeps one print, their average
    assert changed["print"] == average(changed["prints"])
    assert answer["next"] >= 3
    assert {line["voice"] for line in answer["lines"] if line["voice"]} == {changed["id"]}
    json.dumps(answer | {"samples": {}})


def test_the_judge_asks_only_after_voices_the_user_left_to_it():
    voices = Voices(
        {
            "voices": [
                {"id": "voice-1", "name": "Sam", "print": [1.0], "seconds": 1.0, "background": False},
                {"id": "voice-2", "name": "TV", "print": [1.0], "seconds": 1.0, "background": True},
                {"id": "voice-3", "name": None, "print": [1.0], "seconds": 1.0},
                {"id": "voice-4", "name": "Maya", "print": [1.0], "seconds": 1.0},
            ]
        }
    )
    line = lambda voice, text: {"start": 0, "end": 0, "voice": voice, "text": text}
    piece = night.Piece(
        [
            line("voice-1", "coffee?"),
            line("voice-2", "breaking news"),
            line("voice-3", "subscribe!"),
            line("voice-4", "see you"),
        ],
        {"voice-1": 0.0, "voice-2": 0.9, "voice-3": 0.6, "voice-4": 0.9},
        {},
        {},
    )
    # the judge would call everyone played back; only voice-3, unnamed and
    # unmarked (and sounding played back, though it said little), is its to say
    judge = Judge({"voice-1", "voice-2", "voice-3", "voice-4"})
    assert night.played_back(piece, voices, judge) == {"voice-3"}
    assert list(judge.asked[0]) == ["voice-3"]
    assert judge.asked[0]["voice-3"].said == ["subscribe!"]
    assert night.played_back(piece, voices, None) == set()


def test_malformed_audio_is_unreadable():
    with pytest.raises(night.Unreadable):
        night.decode(b"not an ogg at all" * 100)
    ogg = io.BytesIO()
    soundfile.write(ogg, np.zeros(night.RATE, dtype=np.float32), night.RATE, format="OGG", subtype="OPUS")
    assert len(night.decode(ogg.getvalue())) == pytest.approx(night.RATE, abs=night.RATE // 10)


def test_the_nights_models_load_once_and_free_when_asked():
    loaded = []

    class Loaded:
        def free(self):
            loaded.append("freed")

    def load():
        loaded.append("loaded")
        return Loaded()

    held = night.Night(load)
    assert held.state == "unloaded"
    assert held.ready() is held.ready()
    assert held.state == "ready"
    held.free()
    assert loaded == ["loaded", "freed"] and held.state == "unloaded"

    def broken():
        raise OSError("no space left on device")

    failed = night.Night(broken)
    with pytest.raises(OSError):
        failed.ready()
    assert failed.state == "failed" and "no space" in failed.error


def test_a_voice_heard_for_the_first_time_comes_back_new():
    answer = night.answer(Models(), None, {"voices": [], "next": 1}, _audio(), ("en",))
    [voice] = answer["voices"]
    assert voice["new"] is True and voice["id"] == "voice-1"
    assert answer["next"] == 2
    assert set(answer["samples"]) == {"voice-1"}


def test_a_print_is_made_from_what_no_one_else_talks_over():
    heard = []

    class Crowded(Models):
        def turns(self, audio):
            # speaker_2 talks 20-32 s; speaker_3 over its 22-28 s
            return [Turn(20.0, 32.0, "speaker_2"), Turn(22.0, 28.0, "speaker_3")]

        def words(self, audio, languages):
            return [Word(21.0, 21.5, " Hi."), Word(29.0, 29.5, " Bye."), Word(25.0, 25.5, " News.")]

        def voice_print(self, audio):
            heard.append(len(audio) / night.RATE)
            return super().voice_print(audio)

    night.transcribe(Crowded(), Voices({}), _audio(), ("en",))
    # 20-22 and 28-32 s: six seconds of speaker_2 alone; all six of speaker_3's
    assert sorted(heard) == [6.0, 6.0]


def test_words_heard_already_are_used_as_given():
    class Deaf(Models):
        def words(self, audio, languages):
            raise AssertionError("the ears were asked again")

    words = [Word(23.0, 23.5, " Given,"), Word(23.5, 24.0, " thanks.")]
    piece = night.transcribe(Deaf(), Voices({}), _audio(), ("en",), words)
    assert [line["text"] for line in piece.lines if not line.get("music")] == ["Given, thanks."]


def test_models_still_loading_are_not_waited_on_to_be_freed():
    held = night.Night(lambda: None)
    held.lock.acquire()
    try:
        held.free()  # returns at once, rather than hold the GPU's thread
    finally:
        held.lock.release()
