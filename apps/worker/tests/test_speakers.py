import json

import numpy as np
import pytest

from bitty_worker.speakers import (
    MAX_PRINTS,
    NEW_VOICE_SECONDS,
    SAME_BACKGROUND,
    SAME_PRINT,
    SAME_VOICE,
    Turn,
    Voices,
    Word,
    alone,
    average,
    learn,
    sample_window,
    utterances,
)


def test_words_go_to_the_speaker_whose_turn_holds_them():
    words = [Word(0.0, 0.4, " Did"), Word(0.4, 0.8, " you"), Word(0.8, 1.2, " eat?"), Word(2.0, 2.5, " Yes.")]
    turns = [Turn(0.0, 1.3, "speaker_0"), Turn(1.9, 2.6, "speaker_1")]
    said = utterances(words, turns)
    assert [(u.speaker, u.text) for u in said] == [("speaker_0", "Did you eat?"), ("speaker_1", "Yes.")]


def test_a_long_pause_starts_a_new_utterance_and_stray_words_go_to_the_nearest_turn():
    words = [Word(0.0, 0.5, " One."), Word(4.0, 4.5, " Two."), Word(9.0, 9.4, " Three.")]
    said = utterances(words, [Turn(0.0, 5.0, "speaker_0")])
    assert [(u.speaker, u.text) for u in said] == [
        ("speaker_0", "One."),
        ("speaker_0", "Two."),
        ("speaker_0", "Three."),
    ]
    assert utterances(words[:1], [])[0].speaker == "unknown"


def test_a_voice_is_known_again_across_pieces_and_nights():
    wearer, other = np.array([1.0, 0.0, 0.1]), np.array([0.0, 1.0, 0.0])
    voices = Voices({})
    first = voices.match({"speaker_0": (wearer, 300.0), "speaker_1": (other, 20.0)})
    assert first["speaker_0"] != first["speaker_1"]

    again = Voices(voices.stored())
    assert again.match({"speaker_2": (wearer + np.array([0.05, 0.02, 0.0]), 10.0)}) == {
        "speaker_2": first["speaker_0"]
    }


def test_two_speakers_in_one_piece_are_never_the_same_voice():
    voices = Voices({})
    known = voices.match({"speaker_0": (np.array([1.0, 0.0]), 60.0)})["speaker_0"]
    both = voices.match(
        {"speaker_0": (np.array([1.0, 0.05]), 30.0), "speaker_1": (np.array([0.98, 0.1]), 30.0)}
    )
    assert sorted(both.values()) == sorted({known, "voice-2"})
    # the closer one keeps the known voice
    assert both["speaker_0"] == known


def test_no_one_is_named_on_a_guess():
    voices = Voices({})
    heard = voices.match({"speaker_0": (np.array([1.0, 0.0]), 3000.0)})["speaker_0"]
    assert Voices(voices.stored()).name(heard) is None


def test_words_said_over_a_longer_turn_are_the_shorter_turns():
    # the TV talks on; someone answers over it
    turns = [Turn(0.0, 60.0, "tv"), Turn(10.0, 12.0, "person")]
    said = utterances([Word(5.0, 5.4, " News."), Word(10.5, 11.0, " Coffee?")], turns)
    assert [(u.speaker, u.text) for u in said] == [("tv", "News."), ("person", "Coffee?")]


def test_what_others_talk_over_is_cut_from_a_speakers_turns():
    turns = [Turn(0.0, 10.0, "A"), Turn(2.0, 3.0, "B"), Turn(2.5, 4.0, "C"), Turn(9.0, 12.0, "B")]
    assert alone(turns, "A") == [(0.0, 2.0), (4.0, 9.0)]
    assert alone(turns, "C") == []


def test_a_voice_marked_background_takes_a_closer_match():
    tv = np.array([1.0, 0.0])
    tv_voice = {"id": "voice-1", "name": None, "print": list(tv), "seconds": 600.0, "background": True}
    stored = {"voices": [tv_voice]}
    # as alike as two prints of one person, not as alike as the TV again
    near = np.array([0.66, np.sqrt(1 - 0.66**2)])
    assert Voices(json.loads(json.dumps(stored))).match({"s": (near, 30.0)})["s"] != "voice-1"
    closer = np.array([0.9, np.sqrt(1 - 0.81)])
    assert Voices(json.loads(json.dumps(stored))).match({"s": (closer, 30.0)})["s"] == "voice-1"
    # a voice the user didn't mark takes the usual match
    stored["voices"][0]["background"] = None
    assert Voices(stored).match({"s": (near, 30.0)})["s"] == "voice-1"


def test_a_background_voice_is_matched_from_same_background_on():
    # Bitty's server merges into a background voice in bulk from the same
    # (voices.SURE_BACKGROUND): a boundary on both sides
    tv = {"id": "voice-1", "name": None, "print": [1.0, 0.0], "seconds": 600.0, "background": True}
    stored = {"voices": [tv]}

    def at(similarity):
        return np.array([similarity, np.sqrt(1 - similarity**2)])

    below, above = SAME_BACKGROUND - 0.005, SAME_BACKGROUND + 0.005
    assert Voices(json.loads(json.dumps(stored))).match({"s": (at(below), 30.0)})["s"] != "voice-1"
    assert Voices(json.loads(json.dumps(stored))).match({"s": (at(above), 30.0)})["s"] == "voice-1"


def test_a_match_that_cant_tell_two_voices_apart_teaches_neither():
    one, other = [1.0, 0.0, 0.0], [0.95, 0.31, 0.0]
    voices = Voices(
        {
            "voices": [
                {"id": "voice-1", "name": None, "print": one, "seconds": 100.0},
                {"id": "voice-2", "name": None, "print": other, "seconds": 100.0},
            ]
        }
    )
    heard = voices.match({"s": (np.array([0.99, 0.15, 0.0]), 20.0)})["s"]
    assert heard == "voice-1"
    assert voices.known[0]["prints"] == [{"print": one, "seconds": 100.0}]
    assert voices.known[0]["seconds"] == 120.0
    # one clearly closest learns
    clear = Voices({"voices": [{"id": "voice-1", "name": None, "print": one, "seconds": 100.0}]})
    clear.match({"s": (np.array([0.99, 0.15, 0.0]), 20.0)})
    assert clear.known[0]["prints"][0]["print"] != one


def test_someone_heard_briefly_like_no_one_known_gets_no_voice():
    voices = Voices({})
    assert voices.match({"s": (np.array([1.0, 0.0]), NEW_VOICE_SECONDS - 1)}) == {}
    assert voices.known == []
    known = voices.match({"s": (np.array([1.0, 0.0]), NEW_VOICE_SECONDS)})["s"]
    # once known, a brief speaker who sounds like them is them
    assert voices.match({"s": (np.array([1.0, 0.02]), 2.0)}) == {"s": known}


def test_a_voice_gets_one_sample():
    voices = Voices({})
    voice = voices.match({"speaker_0": (np.array([1.0, 0.0]), 30.0)})["speaker_0"]
    assert not voices.has_sample(voice)
    voices.sampled(voice)
    assert Voices(voices.stored()).has_sample(voice)


def test_an_id_is_never_given_twice():
    voices = Voices({})
    first = voices.match({"a": (np.array([1.0, 0.0, 0.0]), 10.0), "b": (np.array([0.0, 1.0, 0.0]), 10.0)})
    # the console forgets one (the store keeps "next")
    stored = voices.stored()
    stored["voices"] = [v for v in stored["voices"] if v["id"] != first["b"]]
    new = Voices(stored).match({"c": (np.array([0.0, 0.0, 1.0]), 10.0)})["c"]
    assert new not in first.values()
    # a store without the counter: still past every id it has
    older = {"voices": [{"id": "voice-7", "name": None, "print": [1.0, 0.0, 0.0], "seconds": 1.0}]}
    assert Voices(older).match({"d": (np.array([0.0, 1.0, 0.0]), 10.0)})["d"] == "voice-8"


def test_voice_prints_from_the_model_can_be_sent_as_json():
    # TitaNet gives float32 prints, and seconds may be numpy's too
    voices = Voices({})
    voices.match({"speaker_0": (np.array([0.6, 0.8], dtype=np.float32), np.float32(12.5))})
    voices.match({"speaker_0": (np.array([0.6, 0.8], dtype=np.float32), np.float32(2.5))})
    stored = json.loads(json.dumps(voices.stored()))["voices"]
    assert stored[0]["seconds"] == 15.0


def test_a_sample_is_cut_where_no_one_else_talks():
    turns = [
        # A's longest turn has B talking over its middle
        Turn(0.0, 12.0, "A"),
        Turn(4.0, 8.0, "B"),
        Turn(20.0, 26.0, "A"),
    ]
    assert sample_window(turns, "A", 5.0) == (20.5, 25.5)
    # alone, the longest turn's middle
    assert sample_window([Turn(0.0, 12.0, "A")], "A", 5.0) == (3.5, 8.5)
    # a turn shorter than a sample: all of it
    assert sample_window([Turn(1.0, 3.0, "A")], "A", 5.0) == (1.0, 3.0)
    # a fragment alone loses to five seconds barely talked over
    fragment = [Turn(0.0, 0.2, "A"), Turn(10.0, 15.0, "A"), Turn(14.9, 16.0, "B")]
    assert sample_window(fragment, "A", 5.0) == (10.0, 15.0)
    # a clean stretch is found wherever it ends, not only on a half-second grid
    edge = [Turn(0.0, 9.0, "A"), Turn(5.4, 9.0, "B")]
    assert sample_window(edge, "A", 5.0) == pytest.approx((0.4, 5.4))
    # two talking over the same 1.6 s count once: less than 2.4 s of one
    crowd = [
        Turn(0.0, 5.0, "A"),
        Turn(1.0, 2.6, "B"),
        Turn(1.0, 2.6, "C"),
        Turn(10.0, 15.0, "A"),
        Turn(11.0, 13.4, "B"),
    ]
    assert sample_window(crowd, "A", 5.0) == (0.0, 5.0)


# -- several prints a voice (synthetic prints only) ---------------------------------


def _apart(count: int, size: int = 192, seed: int = 7) -> list[np.ndarray]:
    """`count` unit prints as unlike one another as prints get (cosine 0),
    in TitaNet's 192 dimensions."""
    found, _ = np.linalg.qr(np.random.default_rng(seed).normal(size=(size, count)))
    return [found[:, i] for i in range(count)]


def _heard(of: np.ndarray, similarity: float, noise: np.ndarray) -> np.ndarray:
    """A print `similarity` alike `of` (cosine), the rest `noise`, which
    is unlike everyone."""
    return similarity * of + np.sqrt(1 - similarity**2) * noise


def _one(p, seconds: float) -> dict:
    return {"print": [float(x) for x in p], "seconds": seconds}


def _unit(v) -> np.ndarray:
    return np.asarray(v) / np.linalg.norm(v)


def test_a_speaker_is_as_alike_a_voice_as_its_nearest_print():
    near, far, other, noise = _apart(4, 8)
    stored = {
        "voices": [
            {"id": "voice-1", "name": None, "prints": [_one(far, 300.0), _one(near, 60.0)], "seconds": 360.0},
            {"id": "voice-2", "name": None, "prints": [_one(other, 100.0)], "seconds": 100.0},
        ]
    }
    # alike only the second print of voice-1, and nothing like its average
    heard = _heard(near, 0.8, noise)
    assert float(np.dot(_unit(average(stored["voices"][0]["prints"])), _unit(heard))) < SAME_VOICE
    assert Voices(json.loads(json.dumps(stored))).match({"s": (heard, 30.0)}) == {"s": "voice-1"}


def test_a_tv_merged_from_two_presenters_knows_each_where_their_average_wouldnt():
    # the user merged two presenters' voices into the TV; the household's
    # wearer is another voice
    first, second, wearer, *noise = _apart(3 + 20)
    tv = {"id": "voice-1", "name": None, "seconds": 1200.0, "background": True}
    tv["prints"] = [_one(first, 600.0), _one(second, 600.0)]
    person = {"id": "voice-2", "name": "Sam", "prints": [_one(wearer, 900.0)], "seconds": 900.0}
    # each piece hears a presenter as a print of one piece does, 0.85 alike
    # their print (more than NeMo takes for two recordings of one person)
    pieces = [_heard((first, second)[n % 2], 0.85, noise[n]) for n in range(20)]

    # what Bitty kept before: one print, the average of the two
    old = {"voices": [tv | {"prints": None, "print": average(tv["prints"])}, person], "next": 3}
    assert all(
        float(np.dot(_unit(old["voices"][0]["print"]), p)) < SAME_VOICE < SAME_BACKGROUND for p in pieces
    )
    voices = Voices(json.loads(json.dumps(old)))
    # so the nights made a voice of each presenter again, for the user to merge again
    assert {voices.match({"s": (p, 60.0)})["s"] for p in pieces} == {"voice-3", "voice-4"}

    # two prints: every piece is the TV, and its prints stay two
    voices = Voices(json.loads(json.dumps({"voices": [tv, person], "next": 3})))
    assert [voices.match({"s": (p, 60.0)})["s"] for p in pieces] == ["voice-1"] * 20
    assert [len(v["prints"]) for v in voices.known] == [2, 1]
    assert [p["seconds"] for p in voices.known[0]["prints"]] == [1200.0, 1200.0]


def test_a_voice_heard_another_way_gets_a_print_of_its_own():
    once, other_way, noise = _apart(3, 8)
    prints = [_one(once, 100.0)]
    # close: the print learns, as one print always did
    close = _heard(once, 0.9, noise)
    learned = learn(prints, close, 20.0)
    expected = (np.asarray(once) * 100.0 + close * 20.0) / 120.0
    assert len(learned) == 1 and learned[0]["seconds"] == 120.0
    assert np.allclose(learned[0]["print"], expected)
    # still the voice, but not that close: a print of its own, the first untouched
    assert SAME_VOICE < 0.7 < SAME_PRINT
    apart = _heard(once, 0.7, other_way)
    learned = learn(prints, apart, 20.0)
    assert learned == [_one(once, 100.0), _one(apart, 20.0)]
    # and the nearest print is the one that learns
    two = learn(learn(prints, apart, 20.0), _heard(apart, 0.95, noise), 10.0)
    assert two[0] == _one(once, 100.0) and two[1]["seconds"] == 30.0


def test_past_the_most_prints_the_two_most_alike_become_one():
    ways = _apart(MAX_PRINTS + 2, 16)
    # the last two ways are alike, though less than SAME_PRINT
    prints = [_one(p, 10.0 * (n + 1)) for n, p in enumerate(ways[: MAX_PRINTS - 1])]
    twin = _heard(ways[MAX_PRINTS - 2], 0.6, ways[MAX_PRINTS])
    prints.append(_one(twin, 30.0))
    assert len(prints) == MAX_PRINTS
    learned = learn(prints, ways[MAX_PRINTS + 1], 5.0)
    assert len(learned) == MAX_PRINTS and learned[-1] == _one(ways[MAX_PRINTS + 1], 5.0)
    # the twins are one now, weighted by their seconds; the rest as they were
    s = 10.0 * (MAX_PRINTS - 1)
    merged = (np.asarray(ways[MAX_PRINTS - 2]) * s + twin * 30.0) / (s + 30.0)
    assert learned[MAX_PRINTS - 2]["seconds"] == s + 30.0
    assert np.allclose(learned[MAX_PRINTS - 2]["print"], merged)
    assert learned[: MAX_PRINTS - 2] == prints[: MAX_PRINTS - 2]
    assert sum(p["seconds"] for p in learned) == sum(p["seconds"] for p in prints) + 5.0


def test_a_server_that_keeps_one_print_gets_the_print_it_always_did():
    # it sends `print`, learned from all the voice's seconds, and keeps `print` back
    before = np.array([0.6, 0.8, 0.0])
    # heard close to it (the print learns) or less (a print of its own): the same
    for similarity in (0.9, 0.7):
        heard = _heard(before, similarity, np.array([0.0, 0.0, 1.0]))
        stored = {"voices": [{"id": "voice-1", "name": None, "print": list(before), "seconds": 90.0}]}
        voices = Voices(json.loads(json.dumps(stored)))
        assert voices.match({"s": (heard, 30.0)}) == {"s": "voice-1"}
        [voice] = voices.stored()["voices"]
        assert np.allclose(voice["print"], (before * 90.0 + heard * 30.0) / 120.0)
        assert voice["seconds"] == 120.0


def test_what_each_voice_learned_from_is_kept_for_the_server():
    one, other = [1.0, 0.0, 0.0], [0.95, 0.31, 0.0]
    stored = {
        "voices": [
            {"id": "voice-1", "name": None, "prints": [_one(one, 100.0)], "seconds": 100.0},
            {"id": "voice-2", "name": None, "prints": [_one(other, 100.0)], "seconds": 100.0},
        ]
    }
    voices = Voices(stored)
    # can't tell voice-1 from voice-2: its seconds, and no print
    voices.match({"s": (np.array([0.99, 0.15, 0.0]), 20.0)})
    clear = np.array([0.0, 0.0, 2.0])
    new = voices.match({"s": (clear, 30.0)})["s"]
    assert voices.heard == {
        "voice-1": [{"print": None, "seconds": 20.0}],
        new: [{"print": [0.0, 0.0, 1.0], "seconds": 30.0}],
    }
