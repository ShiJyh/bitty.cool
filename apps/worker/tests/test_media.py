from bitty_worker import media
from bitty_worker.speakers import Turn, Word


def window(start, music=0.0, speech=0.0, playback=0.0):
    return media.Window(start, start + 10, music, speech, playback)


def test_music_is_a_song_long_and_not_talked_over():
    windows = [
        window(0, music=0.9),
        window(10, music=0.8),
        # talk over it: transcribed
        window(20, music=0.9, speech=0.7),
        window(30, music=0.9),
        window(40, music=0.7),
        window(60, speech=0.9),
        # a jingle too short for a line
        window(80, music=0.9),
    ]
    assert media.music_spans(windows) == [(0, 20), (30, 50)]


def test_words_heard_in_music_are_left_out():
    words = [Word(1.0, 1.4, " la"), Word(25.0, 25.5, " hello"), Word(31.0, 31.2, " la")]
    assert [w.text for w in media.outside(words, [(0, 20), (30, 50)])] == [" hello"]


def test_a_voice_sounds_played_back_by_the_stretches_it_speaks_in():
    windows = [window(0, playback=0.9), window(10, playback=0.1)]
    # 8 s in the first window, 2 s in the second
    assert round(media.playback([Turn(2, 12, "s")], windows), 2) == round((8 * 0.9 + 2 * 0.1) / 10, 2)
    assert media.playback([], windows) == 0.0


def test_music_is_cut_out_of_the_turns():
    turns = [Turn(0, 30, "a"), Turn(40, 45, "b"), Turn(12, 18, "c")]
    assert media.without(turns, [(10, 20)]) == [Turn(0, 10, "a"), Turn(20, 30, "a"), Turn(40, 45, "b")]
