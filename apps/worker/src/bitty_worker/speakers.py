"""Who said what: the words Whisper heard put with the speaker turns Sortformer
found in the same piece, and each piece's speakers matched to the voices
Bitty knows from earlier nights (by TitaNet voice prints)."""

from dataclasses import dataclass

import numpy as np

# Cosine similarity above which two voice prints are taken for the same
# person (Bitty's server suggests merges from the same, voices.SURE in
# apps/server/src/bitty_server/voices.py). NeMo's
# own verification takes 0.7; this is looser, as a print here is the average
# of many nights rather than one recording. A voice keeps several prints
# (see MAX_PRINTS): a speaker is as alike as its nearest one.
SAME_VOICE = 0.62
# A voice the user marked background takes a closer match: a person taken
# for the TV would have their lines hidden, while a TV taken for someone new
# is only judged again. Bitty's server merges into a background voice in
# bulk only from the same (voices.SURE_BACKGROUND).
SAME_BACKGROUND = 0.70
# A match this close to the voice after it can't tell the two apart (the
# same person heard as two voices not merged yet, most often): it's still
# taken, but the print doesn't learn from it, so a wrong guess can't spread.
CLEAR = 0.1
# A speaker heard less than this, close to no voice known, gets no voice of
# their own: a print from a few seconds is too unsure to be matched to later.
NEW_VOICE_SECONDS = 5.0
# How many prints a voice keeps at most, each the average of one way it's
# heard: a person near and across the room, in another room, tired or
# laughing, on a call; a TV the user merged from several presenters. One
# average of all those matches none of them well, so the nights made new
# voices of the same person. Eight holds a household voice's few settings and
# a TV's handful of presenters; more would let a voice reach further from
# itself (a stranger gets a try at each print, so more chances of a chance
# match) and grow what the night sends with every piece. Bitty's server
# keeps no more (voices.MAX_PRINTS).
MAX_PRINTS = 8
# A speaker at least this alike to their voice's nearest print teaches that
# print (a weighted average, as one print always learned); less alike,
# though still the voice, they're heard another way, and get a print of
# their own, so the two ways don't pull one print to a middle that matches
# neither. A little closer than NeMo's own verification takes two single
# recordings of one person (0.7), and closer than SAME_BACKGROUND, so even a
# background voice's print learns only from more than its own match.
SAME_PRINT = 0.75
# Words further apart than this start a new utterance, even from one speaker.
PAUSE = 1.5


@dataclass(frozen=True)
class Word:
    start: float
    end: float
    text: str


@dataclass(frozen=True)
class Turn:
    start: float
    end: float
    speaker: str


@dataclass
class Utterance:
    start: float
    end: float
    speaker: str
    text: str


def utterances(words: list[Word], turns: list[Turn]) -> list[Utterance]:
    """The words in order, each given to the speaker whose turn holds its
    middle (or the nearest turn), joined into utterances while the speaker
    stays the same and doesn't pause."""
    said: list[Utterance] = []
    for word in words:
        speaker = _speaker_at((word.start + word.end) / 2, turns)
        last = said[-1] if said else None
        if last and last.speaker == speaker and word.start - last.end <= PAUSE:
            last.end = word.end
            last.text += word.text
        else:
            said.append(Utterance(word.start, word.end, speaker, word.text))
    for utterance in said:
        utterance.text = utterance.text.strip()
    return [u for u in said if u.text]


# Sortformer's turns come in 80 ms frames: overlaps closer than this are the same
FRAME = 0.08


def sample_window(turns: list[Turn], speaker: str, seconds: float) -> tuple[float, float]:
    """Where `speaker`'s sample is cut, `seconds` long or their longest turn:
    the most of them heard alone (Sortformer's turns overlap where people
    speak at once, and a sample with two voices can't be named; a fragment
    alone says too little), then the least talked over, then nearest a
    turn's middle (its ends are cut close to words). Overlap changes only at
    a turn's edges, so only starts there need trying. The speaker has at
    least one turn."""
    others = _union([(t.start, t.end) for t in turns if t.speaker != speaker])
    best = None
    for turn in (t for t in turns if t.speaker == speaker):
        length = min(seconds, turn.end - turn.start)
        middle = (turn.start + turn.end) / 2
        first, last = turn.start, turn.end - length
        starts = {first, last, min(max(middle - length / 2, first), last)}
        for o_start, o_end in others:
            for edge in (o_start, o_end, o_start - length, o_end - length):
                starts.add(min(max(edge, first), last))
        for start in starts:
            end = start + length
            overlap = sum(max(0.0, min(end, b) - max(start, a)) for a, b in others)
            alone = length - overlap
            key = (-round(alone / FRAME), round(overlap / FRAME), abs(start + length / 2 - middle))
            if best is None or key < best[0]:
                best = (key, (start, end))
    return best[1]


def _union(spans: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """The time covered by `spans`, as spans that don't overlap: two people
    talking over a third at once are one stretch of them not heard alone."""
    covered: list[tuple[float, float]] = []
    for start, end in sorted(spans):
        if covered and start <= covered[-1][1]:
            covered[-1] = (covered[-1][0], max(covered[-1][1], end))
        else:
            covered.append((start, end))
    return covered


def alone(turns: list[Turn], speaker: str) -> list[tuple[float, float]]:
    """`speaker`'s turns with what others talk over cut out."""
    others = _union([(t.start, t.end) for t in turns if t.speaker != speaker])
    spans = []
    for turn in (t for t in turns if t.speaker == speaker):
        start = turn.start
        for a, b in others:
            if b <= start or a >= turn.end:
                continue
            if a > start:
                spans.append((start, a))
            start = max(start, b)
        if start < turn.end:
            spans.append((start, turn.end))
    return spans


def _speaker_at(moment: float, turns: list[Turn]) -> str:
    if not turns:
        return "unknown"
    holding = [t for t in turns if t.start <= moment <= t.end]
    if holding:
        # talked over (a TV going on, someone answering it), the word is
        # most likely the shorter turn's: the one that broke in
        return min(holding, key=lambda t: t.end - t.start).speaker
    return min(turns, key=lambda t: min(abs(t.start - moment), abs(t.end - moment))).speaker


class Voices:
    """The voices heard so far, each with its voice prints (up to
    MAX_PRINTS, each the average of one way it was heard, with the seconds
    it learned from: `{"print", "seconds"}`), how long it has been heard,
    and a name once the user has given it one. No one is named on a guess:
    the voice heard most may be a guest's or a TV's as easily as the
    wearer's. Bitty's server keeps them, and sends them with each piece
    (`{"voices": [...], "next": n}`); a server that keeps one print a voice
    sends it as `print`, and it's taken as the voice's only print."""

    def __init__(self, stored: dict):
        self.known: list[dict] = stored.get("voices", [])
        for voice in self.known:
            voice["prints"] = prints_of(voice)
            voice.pop("print", None)
        # ids are never given twice, even after a voice is merged or forgotten
        used = [int(v["id"].split("-")[1]) for v in self.known if v["id"].startswith("voice-")]
        self.next = max([stored.get("next", 1), *(n + 1 for n in used)])
        # what each voice learned from, in order, by id: `{"print", "seconds"}`,
        # `print` None where the match was unsure. Bitty's server learns the
        # same into a voice the user changed while the piece was here
        # (merged into, say), instead of writing back prints made from the
        # voice as it was sent.
        self.heard: dict[str, list[dict]] = {}

    def match(self, heard: dict[str, tuple[np.ndarray, float]]) -> dict[str, str]:
        """The voice id of each speaker in one piece (`heard`: their voice
        print and seconds heard). A speaker is as alike a voice as its
        nearest print. Two speakers in a piece are never the same
        voice: the closest pairs are matched first, and a speaker close to
        no voice not already taken is someone new (if heard long enough to
        be; else they're left out). Each voice's prints learn from what was
        heard of it (`learn`), unless the match couldn't tell it from another voice."""
        # Scoring: every speaker against every voice that has prints, by its
        # nearest print, before anything is assigned or learned, so the
        # order of the speakers and of the voices changes nothing.
        prints = {speaker: _unit(np.asarray(p, dtype=float)) for speaker, (p, _) in heard.items()}
        known = [_units(v["prints"]) for v in self.known]
        similar = {
            speaker: {index: float(np.max(k @ p)) for index, k in enumerate(known) if k is not None}
            for speaker, p in prints.items()
        }
        pairs = sorted(
            (
                (similarity, speaker, index)
                for speaker, found in similar.items()
                for index, similarity in found.items()
            ),
            reverse=True,
        )
        # Assignment: greedy from the most alike pair down, each speaker to one
        # voice and each voice to one speaker (Sortformer split them, so two
        # speakers of a piece are two people). A pair under SAME_VOICE, or
        # under SAME_BACKGROUND for a voice the user marked background,
        # never matches; a speaker whose best voice is taken may take its
        # next best, if that's still alike enough.
        matched: dict[str, int] = {}
        for similarity, speaker, index in pairs:
            if similarity < SAME_VOICE:
                break
            if similarity < SAME_BACKGROUND and self.known[index].get("background") is True:
                continue
            if speaker not in matched and index not in matched.values():
                matched[speaker] = index
        # Ambiguity: a match within CLEAR of the speaker's next most alike
        # voice (taken or not, background or not) stands, so the lines get a
        # voice, but teaches nothing: a wrong guess must not pull a print
        # toward someone else. Judged on the scores, before any learning.
        unsure = set()
        for speaker, index in matched.items():
            runner_up = max((s for i, s in similar[speaker].items() if i != index), default=-1.0)
            if similar[speaker][index] - runner_up < CLEAR:
                unsure.add(speaker)
        # Identity: a speaker left unmatched is someone new only if heard
        # NEW_VOICE_SECONDS or more. Its id is `next`, which only grows and
        # starts past every id known, so none is ever given twice, even
        # after a merge or a forget. A new voice is never unsure.
        for speaker in sorted(heard):
            if speaker not in matched and heard[speaker][1] >= NEW_VOICE_SECONDS:
                self.known.append({"id": f"voice-{self.next}", "name": None, "prints": [], "seconds": 0.0})
                self.next += 1
                matched[speaker] = len(self.known) - 1
        # Learning, last, once a voice per piece: every match adds its
        # seconds; only a sure one (or a new voice's first) changes prints.
        for speaker, index in matched.items():
            voice, seconds = self.known[index], float(heard[speaker][1])
            # plain floats: the model's float32 can't be written as JSON
            voice["seconds"] = float(voice["seconds"] + seconds)
            learned = None
            if speaker not in unsure:
                voice["prints"] = learn(voice["prints"], prints[speaker], seconds)
                learned = [float(x) for x in prints[speaker]]
            self.heard.setdefault(voice["id"], []).append({"print": learned, "seconds": seconds})
        return {speaker: self.known[index]["id"] for speaker, index in matched.items()}

    def has_sample(self, voice_id: str) -> bool:
        return any(v["id"] == voice_id and v.get("sample") for v in self.known)

    def sampled(self, voice_id: str) -> None:
        for voice in self.known:
            if voice["id"] == voice_id:
                voice["sample"] = True

    def name(self, voice_id: str) -> str | None:
        return next((v.get("name") for v in self.known if v["id"] == voice_id), None)

    def background(self, voice_id: str) -> bool | None:
        """What the user said of a voice on the console: background (True), a
        person (False), or nothing yet (None, for the judge to say)."""
        return next((v.get("background") for v in self.known if v["id"] == voice_id), None)

    def stored(self) -> dict:
        """The voices as Bitty's server sends them, each with its prints and,
        for a server that keeps one print, their average as `print`."""
        for voice in self.known:
            voice["print"] = average(voice["prints"])
        return {"voices": self.known, "next": self.next}


def prints_of(voice: dict) -> list[dict]:
    """A voice's prints as sent: `prints`, or from a server that keeps one
    print (`print`, learned from all the voice was heard), that one."""
    if voice.get("prints") is not None:
        return [{"print": list(p["print"]), "seconds": float(p["seconds"])} for p in voice["prints"]]
    if voice.get("print") is not None:
        return [{"print": list(voice["print"]), "seconds": float(voice.get("seconds") or 0.0)}]
    return []


def learn(prints: list[dict], heard: np.ndarray, seconds: float) -> list[dict]:
    """A voice's `prints` once they've learned from a speaker (`heard`, a
    unit print, heard `seconds`): the nearest print, if it's SAME_PRINT alike
    or more, becomes the average of the two, weighted by the seconds each
    is of; otherwise the speaker is a print of its own, and past MAX_PRINTS
    the two most alike become one (`fewest`)."""
    new = {"print": [float(x) for x in heard], "seconds": float(seconds)}
    if prints:
        alike = _units(prints) @ heard
        nearest = int(np.argmax(alike))
        if alike[nearest] >= SAME_PRINT:
            return [_merged(p, new) if i == nearest else p for i, p in enumerate(prints)]
    return fewest([*prints, new])


def fewest(prints: list[dict], most: int = MAX_PRINTS) -> list[dict]:
    """`prints` as `most` at most: the two most alike become one (their
    average, weighted by the seconds each is of) until they fit, so the
    ways a voice is heard that are furthest apart are kept."""
    prints = list(prints)
    while len(prints) > most:
        alike = _units(prints) @ _units(prints).T
        np.fill_diagonal(alike, -np.inf)
        a, b = sorted(np.unravel_index(int(np.argmax(alike)), alike.shape))
        prints[a] = _merged(prints[a], prints[b])
        del prints[b]
    return prints


def average(prints: list[dict]) -> list[float] | None:
    """One print for all of `prints`, weighted by the seconds each is of:
    the print a voice had when it kept only one."""
    return _merged(*prints)["print"] if prints else None


def _merged(*prints: dict) -> dict:
    seconds = sum(p["seconds"] for p in prints)
    # prints learned from nothing (a server's from before seconds were kept) count alike
    weights = [p["seconds"] / seconds if seconds else 1 / len(prints) for p in prints]
    learned = sum(np.asarray(p["print"], dtype=float) * w for p, w in zip(prints, weights))
    return {"print": [float(x) for x in learned], "seconds": float(seconds)}


def _units(prints: list[dict]) -> np.ndarray | None:
    """Each print as a row of unit length, or None for no prints."""
    if not prints:
        return None
    rows = np.array([p["print"] for p in prints], dtype=float)
    norms = np.linalg.norm(rows, axis=1, keepdims=True)
    return rows / np.where(norms == 0, 1, norms)


def _unit(v: np.ndarray) -> np.ndarray:
    norm = np.linalg.norm(v)
    return v / norm if norm else v
