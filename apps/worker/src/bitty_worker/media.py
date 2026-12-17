"""What in a piece isn't someone there with the wearer: music, and speech played
back (a TV, a video, a call on speaker). An AudioSet classifier hears each
stretch of the piece; music is left out of the transcript (Whisper writes
nonsense lyrics for it) and noted as music; how much a speaker's turns sound
like a TV or radio is a hint for the judge (judge.py), which decides who of
the piece's speakers is played back.
"""

from dataclasses import dataclass

from bitty_worker.speakers import Turn, Word

# the AudioSet classifier, and how long a stretch it hears at once
TAGGER = "MIT/ast-finetuned-audioset-10-10-0.4593"
WINDOW_SECONDS = 10.0
# music where the classifier is this sure of music and not this sure of speech
# (singing along, or talk over a song, is still transcribed)
MUSIC = 0.5
SPEECH_OVER_MUSIC = 0.4
# a gap of music this short between two stretches is the same song
MUSIC_GAP = 5.0
# music shorter than this isn't worth a line in the transcript
MIN_MUSIC_SECONDS = 15.0


@dataclass(frozen=True)
class Window:
    start: float
    end: float
    music: float
    speech: float
    playback: float  # the most of Television and Radio


def music_spans(windows: list[Window]) -> list[tuple[float, float]]:
    """The stretches that are music, joined across short gaps."""
    spans: list[list[float]] = []
    for w in windows:
        if w.music < MUSIC or w.speech >= SPEECH_OVER_MUSIC:
            continue
        if spans and w.start - spans[-1][1] <= MUSIC_GAP:
            spans[-1][1] = w.end
        else:
            spans.append([w.start, w.end])
    return [(a, b) for a, b in spans if b - a >= MIN_MUSIC_SECONDS]


def outside(words: list[Word], spans: list[tuple[float, float]]) -> list[Word]:
    """The words not heard in music."""
    return [w for w in words if not any(a <= (w.start + w.end) / 2 <= b for a, b in spans)]


def without(turns: list[Turn], spans: list[tuple[float, float]]) -> list[Turn]:
    """The turns with the music cut out of them: a song is no one's voice."""
    left = turns
    for a, b in spans:
        cut = []
        for t in left:
            if t.end <= a or t.start >= b:
                cut.append(t)
                continue
            if t.start < a:
                cut.append(Turn(t.start, a, t.speaker))
            if t.end > b:
                cut.append(Turn(b, t.end, t.speaker))
        left = cut
    return left


def playback(turns: list[Turn], windows: list[Window]) -> float:
    """How much a speaker's turns sound played back, 0 to 1: the windows'
    TV-or-radio score, weighted by how much of the turns each holds."""
    weight = total = 0.0
    for t in turns:
        for w in windows:
            overlap = min(t.end, w.end) - max(t.start, w.start)
            if overlap > 0:
                weight += overlap
                total += overlap * w.playback
    return total / weight if weight else 0.0
