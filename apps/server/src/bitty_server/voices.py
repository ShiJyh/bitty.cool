"""The voices the watch has heard, as the user sees and names them: kept in
Bitty's database (db.py), with a short sample of each in
<ambient>/samples/<id>.ogg and the words said in it.

A change is a transaction of its own; the night (night.py) only ever changes
a voice's prints and seconds, so a name or mark given while it runs stands.
A voice keeps up to MAX_PRINTS prints, each the average of one way it's
heard (a room, a distance; a presenter of the TV), with the seconds it
learned from: `{"print", "seconds"}` here, rows of `prints` and
`print_seconds` in the database.

Voice ids are never reused (the night keeps the next one), so an id always
means one person, even after merges and forgets. A name can't be `unknown`,
`music`, or look like an id: lines are called those when they have no name.

A voice that isn't a person is of a kind the user keeps (a TV or video,
background noise, an AI agent speaking; they add, rename and remove them):
its lines are background, called by its kind until it has a name. Its prints
stay, so the night knows it when it's heard again.
"""

import re
from pathlib import Path

import numpy as np
from psycopg_pool import ConnectionPool

RECENT_LINES = 3
# seconds under which a voice is brief, and doesn't wait on the user (the
# console's BRIEF)
BRIEF = 10
RESERVED = re.compile(r"unknown|music|voice-\d+", re.IGNORECASE)
# a kind's name is shown in transcripts and on the console's buttons
KIND_NAME = 40

# How alike two voices are: the cosine of their most alike prints (the
# TitaNet prints the nights learn, each the average of one way the voice is
# heard):
# - at SURE or more, they're the same person, as the night itself takes a
#   piece's speaker to be a voice it knows (the worker's SAME_VOICE);
# - from LIKELY, worth the user's ear: on one household's 368 unnamed voices,
#   28 sat between the two and 23 above SURE, against 264 under 0.4;
# - a suggestion stands only CLEAR of the next likeliest, or it can't tell
#   two people apart: on the same voices, 24 of the 28 likely and 20 of the
#   23 sure stood that clear. The next likeliest may also be another
#   fragment of the same person, unnamed: then only one of them is
#   suggested at a time, and the rest come up once it's merged.
SURE = 0.62
# - with a background voice (a TV, an AI agent), sure only at the worker's
#   SAME_BACKGROUND (apps/worker/src/bitty_worker/speakers.py): a person
#   merged into the TV has their lines hidden, so the night itself takes a
#   closer match for one, and a merge in bulk mustn't take a weaker one
SURE_BACKGROUND = 0.70
LIKELY = 0.55
CLEAR = 0.1
# The most prints a voice keeps, the worker's MAX_PRINTS
# (apps/worker/src/bitty_worker/speakers.py, which says why): a merge keeps
# both voices' prints, and past this the two most alike become one.
MAX_PRINTS = 8
# How alike a speaker must be to a voice's nearest print for that print to
# learn from them, the worker's SAME_PRINT (which says why): the night learns
# a piece into a voice the user changed while it was out (`night._folded`)
# as the worker would have.
SAME_PRINT = 0.75


class Refused(ValueError):
    """A change that can't be made, and why."""


class VoiceStore:
    def __init__(self, db: ConnectionPool, ambient: Path):
        self.db = db
        self.ambient = ambient
        self.samples = ambient / "samples"

    def listed(self) -> list[dict]:
        """Each voice: its id, name, how long it's been heard, when it was
        last heard, a few of the latest things it said, whether there's a
        sample to play and the words said in it, the user's mark (its kind,
        when it isn't a person, or `person`) and how much of it the nights
        took for played back. Most heard first."""
        # each voice's latest lines are a probe of lines_voice_latest, a few
        # rows; one query over all the lines would read every one of them
        with self.db.connection() as db:
            rows = db.execute(
                f"""
                select v.id, v.name, v.seconds, v.media_seconds, v.kind, v.person, v.sample_text,
                       v.sample, v.prints,
                       (select max(l.start_at) from lines l where l.voice = v.id),
                       array(select l.text from lines l where l.voice = v.id and not l.music
                             order by l.start_at desc limit {RECENT_LINES})
                from voices v order by v.seconds desc, v.id
                """
            ).fetchall()
            apart = {
                frozenset(pair) for pair in db.execute("select voice, other from voices_apart")
            }
        # the samples folder read once, not a file looked for per voice
        on_disk = {path.stem for path in self.samples.glob("*.ogg")}
        voices = [
            {
                "id": id_,
                "name": name,
                "seconds": round(seconds),
                "last_heard": last.isoformat() if last else None,
                "said": [text[:160] for text in said],
                "sample": id_ in on_disk,
                "sample_text": sample_text,
                # a new sample asked for, taken at the next night it's heard
                "resampling": not wanted and id_ in on_disk,
                "kind": kind,
                "person": person,
                "media_share": round(min(1.0, media / seconds), 2) if seconds else 0.0,
            }
            for id_, name, seconds, media, kind, person, sample_text, wanted, _, last, said in rows
        ]
        for voice, likely in zip(
            voices, _likely([(v, row[8]) for v, row in zip(voices, rows)], apart)
        ):
            voice["likely"] = likely
        return voices

    def to_name(self) -> int:
        """How many voices wait on the user for a name, as the console counts
        them (`toName` in its status.svelte.ts): unnamed, of no kind, a person
        (marked one, or mostly not played back) and heard BRIEF or longer,
        `seconds` and the played-back share rounded as `listed` gives them."""
        with self.db.connection() as db:
            return db.execute(
                """select count(*) from voices
                   where name is null and kind is null and round(seconds) >= %s
                     and (person or round((media_seconds / seconds)::numeric, 2) < 0.5)""",
                (BRIEF,),
            ).fetchone()[0]

    def sample(self, voice: str) -> Path | None:
        path = self.samples / f"{voice}.ogg"
        with self.db.connection() as db:
            known = db.execute("select 1 from voices where id = %s", (voice,)).fetchone()
        return path if known and path.exists() else None

    def name(self, voice: str, name: str) -> int:
        """Gives `voice` a name, in what was heard so far and from now on (a
        named voice is a person, unless the user marked it background); gives how
        many lines it has."""
        name = name.strip()
        if not name or len(name) > 60:
            raise Refused("a name of 1 to 60 characters")
        if RESERVED.fullmatch(name):
            raise Refused(f"{name} is what transcripts call someone without a name")
        with self.db.connection() as db:
            self._find(db, voice)
            taken = db.execute(
                "select id from voices where name = %s and id <> %s", (name, voice)
            ).fetchone()
            if taken:
                raise Refused(f"{taken[0]} is already {name}: merge the two instead")
            db.execute("update voices set name = %s where id = %s", (name, voice))
            return self._lines(db, voice)

    def mark(self, voice: str, kind: int | None, person: bool = False) -> int:
        """The user's word on a voice: a kind of sound that isn't a person (a
        TV, background noise, an AI agent), or a person; or neither (the
        night's judgment of each line stands again)."""
        if kind is not None and person:
            raise Refused("a voice is a person or of a kind, not both")
        with self.db.connection() as db:
            self._find(db, voice)
            if (
                kind is not None
                and not db.execute("select 1 from voice_kinds where id = %s", (kind,)).fetchone()
            ):
                raise Refused("no such kind: it was removed")
            db.execute(
                "update voices set kind = %s, person = %s where id = %s", (kind, person, voice)
            )
            return self._lines(db, voice)

    def kinds(self) -> list[dict]:
        """The kinds of sound that aren't a person, each with how many voices
        are of it, oldest first."""
        with self.db.connection() as db:
            rows = db.execute(
                """select k.id, k.name, count(v.id) from voice_kinds k
                   left join voices v on v.kind = k.id group by k.id order by k.id"""
            ).fetchall()
        return [{"id": id_, "name": name, "voices": n} for id_, name, n in rows]

    def add_kind(self, name: str) -> int:
        """A new kind of sound that isn't a person; its id."""
        name = self._kind_name(name)
        with self.db.connection() as db:
            self._kind_free(db, name, None)
            return db.execute(
                "insert into voice_kinds (name) values (%s) returning id", (name,)
            ).fetchone()[0]

    def rename_kind(self, kind: int, name: str) -> int:
        """A kind's new name, in every transcript; how many voices are of it."""
        name = self._kind_name(name)
        with self.db.connection() as db:
            self._kind_free(db, name, kind)
            if not db.execute(
                "update voice_kinds set name = %s where id = %s", (name, kind)
            ).rowcount:
                raise Refused("no such kind: it was removed")
            return db.execute("select count(*) from voices where kind = %s", (kind,)).fetchone()[0]

    def remove_kind(self, kind: int) -> int:
        """Removes a kind: its voices are unmarked again (the night's judgment
        of their lines stands); how many there were."""
        with self.db.connection() as db, db.transaction():
            had = db.execute("select count(*) from voices where kind = %s", (kind,)).fetchone()[0]
            if not db.execute("delete from voice_kinds where id = %s", (kind,)).rowcount:
                raise Refused("no such kind: it was removed")
            return had

    @staticmethod
    def _kind_name(name: str) -> str:
        name = name.strip()
        if not name or len(name) > KIND_NAME:
            raise Refused(f"a kind's name of 1 to {KIND_NAME} characters")
        if RESERVED.fullmatch(name):
            raise Refused(f"{name} is what transcripts call a line without a voice")
        return name

    @staticmethod
    def _kind_free(db, name: str, kind: int | None) -> None:
        if db.execute(
            "select 1 from voice_kinds where lower(name) = lower(%s) and id is distinct from %s",
            (name, kind),
        ).fetchone():
            raise Refused(f"there's a kind called {name} already")

    def merge(self, voice: str, into: str, still=None) -> int | None:
        """`voice` was the same person as `into`: one voice from now on, with
        the prints of both (`fewest`), its lines `into`'s, a name or a mark of
        either kept (`into`'s first), and whoever the user said `voice` isn't,
        `into` isn't either. The sample is `into`'s if it has one (and a new
        one asked for stays asked for), else `voice`'s, the words with it.

        `still(db, gone, kept)`, if given, is asked with both voices locked,
        so nothing the user does meanwhile slips between it and the merge;
        when it says no, nothing is merged and this gives None."""
        if voice == into:
            raise Refused("a voice can't be merged into itself")
        mine, theirs = self.samples / f"{voice}.ogg", self.samples / f"{into}.ogg"
        with self.db.connection() as db, db.transaction():
            # in id order, so two merges of the same voices never wait on each other
            db.execute(
                "select id from voices where id = any(%s) order by id for update", ([voice, into],)
            )
            gone, kept = self._find(db, voice), self._find(db, into)
            if still is not None and not still(db, gone, kept):
                return None
            if theirs.exists():
                sample, sample_text = kept["sample"], kept["sample_text"]
            elif mine.exists():
                sample, sample_text = gone["sample"], gone["sample_text"]
            else:
                sample = kept["sample"] or gone["sample"]
                sample_text = kept["sample_text"] if kept["sample"] else gone["sample_text"]
            db.execute(
                """insert into voices_apart (voice, other)
                   select least(%(into)s, o), greatest(%(into)s, o) from (
                       select case when voice = %(gone)s then other else voice end as o
                       from voices_apart where %(gone)s in (voice, other)) apart
                   where o <> %(into)s
                   on conflict do nothing""",
                {"gone": voice, "into": into},
            )
            seconds = gone["seconds"] + kept["seconds"]
            learned, learned_seconds = columns(fewest(kept["prints"] + gone["prints"]))
            moved = db.execute(
                "update lines set voice = %s where voice = %s", (into, voice)
            ).rowcount
            db.execute("delete from voices where id = %s", (voice,))
            # `into`'s mark first; someone named is a person, so a TV mark of
            # the other never makes them one (correcting a voice wrongly
            # marked a TV is naming it)
            kind, person = kept["kind"], kept["person"]
            if kind is None and not person and kept["name"] is None:
                kind, person = gone["kind"], gone["person"]
            db.execute(
                """update voices set prints = %s, print_seconds = %s, seconds = %s,
                   media_seconds = media_seconds + %s,
                   name = coalesce(name, %s), kind = %s, person = %s,
                   sample_text = %s, sample = %s where id = %s""",
                (
                    learned,
                    learned_seconds,
                    seconds,
                    gone["media_seconds"],
                    gone["name"],
                    kind,
                    person,
                    sample_text,
                    sample,
                    into,
                ),
            )
        if mine.exists() and not theirs.exists():
            mine.replace(theirs)
        mine.unlink(missing_ok=True)
        return moved

    def merge_all(self, pairs: list[tuple[str, str]]) -> int:
        """Merges each (voice, into) the user picked, in turn; one gone
        meanwhile is passed over. Gives how many were merged."""
        merged = 0
        for voice, into in pairs:
            try:
                self.merge(voice, into)
            except KeyError:
                continue
            merged += 1
        return merged

    def merge_sure(self, shown: list[tuple[str, str, str]]) -> int:
        """Merges the voices the console showed as surely someone, (voice,
        into, kind) with kind `person` or `background`, each only while it
        still is. What the console showed may be stale by then (a night, the
        user on another page, an earlier merge of the same batch, whose
        voice merged into has other prints now), so with both voices locked
        the voice's likeliest is found again from every voice as it is
        (`_likely_now`): it must still be `into`, as that kind, sure, and
        clear of the next likeliest, with the user's marks and the pairs set
        apart standing as `_likely` has them. Gives how many were merged."""
        merged = 0
        for voice, into, kind in shown:

            def still(db, gone: dict, kept: dict, voice=voice, into=into, kind=kind) -> bool:
                now = _likely_now(db, voice)
                return bool(now and now["sure"] and now["id"] == into and now["kind"] == kind)

            try:
                if self.merge(voice, into, still) is not None:
                    merged += 1
            except KeyError:
                continue
        return merged

    def apart(self, voice: str, other: str) -> int:
        """The user's word that `voice` and `other` aren't the same person:
        never suggested as one again."""
        if voice == other:
            raise Refused("a voice is always itself")
        with self.db.connection() as db:
            self._find(db, voice), self._find(db, other)
            db.execute(
                "insert into voices_apart (voice, other) values (%s, %s) on conflict do nothing",
                tuple(sorted((voice, other))),
            )
            return self._lines(db, voice)

    def resample(self, voice: str) -> int:
        """A new sample of `voice` at the next night it's heard (the one kept
        has other people in it, say); the old one plays till then."""
        with self.db.connection() as db:
            self._find(db, voice)
            db.execute("update voices set sample = false where id = %s", (voice,))
            return self._lines(db, voice)

    def forget(self, voice: str) -> int:
        """Forgets a voice: its prints and sample go (it's learned afresh if
        heard again), and its lines become `unknown`."""
        with self.db.connection() as db, db.transaction():
            # the voice first, as a merge and the night lock it, before its lines
            if not db.execute("select 1 from voices where id = %s for update", (voice,)).fetchone():
                raise KeyError(voice)
            lines = db.execute("update lines set voice = null where voice = %s", (voice,)).rowcount
            db.execute("delete from voices where id = %s", (voice,))
        (self.samples / f"{voice}.ogg").unlink(missing_ok=True)
        return lines

    @staticmethod
    def _find(db, voice: str) -> dict:
        row = db.execute(
            "select seconds, media_seconds, prints, print_seconds, name, kind, person, sample, "
            "sample_text from voices where id = %s",
            (voice,),
        ).fetchone()
        if row is None:
            raise KeyError(voice)
        seconds, media_seconds, matrix, learned, *rest = row
        return {
            "seconds": seconds,
            "media_seconds": media_seconds,
            "prints": prints_of(matrix, learned),
        } | dict(zip(("name", "kind", "person", "sample", "sample_text"), rest))

    @staticmethod
    def _lines(db, voice: str) -> int:
        return db.execute("select count(*) from lines where voice = %s", (voice,)).fetchone()[0]


def prints_of(matrix: list[list[float]] | None, seconds: list[float] | None) -> list[dict]:
    """A voice's prints as the database keeps them (`prints`, `print_seconds`)."""
    return [{"print": p, "seconds": s} for p, s in zip(matrix or [], seconds or [])]


def columns(prints: list[dict]) -> tuple[list[list[float]] | None, list[float] | None]:
    """A voice's prints as the database keeps them: none is null, not empty."""
    if not prints:
        return None, None
    return [[float(x) for x in p["print"]] for p in prints], [float(p["seconds"]) for p in prints]


def learn(prints: list[dict], heard: list[float], seconds: float) -> list[dict]:
    """`prints` having learned from a speaker (`heard`, heard `seconds`), as
    the worker's `learn` does: the nearest print, if SAME_PRINT alike or
    more, becomes the two's average weighted by seconds; otherwise the
    speaker is a print of its own (`fewest` past MAX_PRINTS)."""
    unit = _units([heard])[0]
    new = {"print": [float(x) for x in unit], "seconds": float(seconds)}
    if prints:
        alike = _units([p["print"] for p in prints]) @ unit
        nearest = int(np.argmax(alike))
        if alike[nearest] >= SAME_PRINT:
            return [_merged(p, new) if i == nearest else p for i, p in enumerate(prints)]
    return fewest([*prints, new])


def fewest(prints: list[dict], most: int = MAX_PRINTS) -> list[dict]:
    """`prints` as `most` at most: the two most alike become one (their
    average, weighted by the seconds each is of) until they fit, as the
    worker's `fewest` does, so the ways a voice is heard furthest apart stay."""
    prints = list(prints)
    while len(prints) > most:
        alike = _units([p["print"] for p in prints])
        alike = alike @ alike.T
        np.fill_diagonal(alike, -np.inf)
        a, b = sorted(np.unravel_index(int(np.argmax(alike)), alike.shape))
        prints[a] = _merged(prints[a], prints[b])
        del prints[b]
    return prints


def average(prints: list[dict]) -> list[float] | None:
    """One print for all of `prints`, weighted by the seconds each is of: the
    print a voice had when it kept one, for a worker that still matches by one."""
    return _merged(*prints)["print"] if prints else None


def _merged(*prints: dict) -> dict:
    seconds = sum(p["seconds"] for p in prints)
    # prints learned from nothing count alike
    weights = [p["seconds"] / seconds if seconds else 1 / len(prints) for p in prints]
    learned = sum(np.asarray(p["print"], dtype=float) * w for p, w in zip(prints, weights))
    return {"print": [float(x) for x in learned], "seconds": float(seconds)}


def _likely_now(db, voice: str) -> dict | None:
    """Who `voice` is likely the same person as, from every voice as it is in
    `db` now (one query of their prints), as `listed` says it."""
    rows = db.execute(
        "select id, name, kind, person, seconds, prints from voices order by seconds desc, id"
    ).fetchall()
    apart = {frozenset(pair) for pair in db.execute("select voice, other from voices_apart")}
    voices = [
        (
            # seconds rounded, as `listed` gives them to `_likely`
            {"id": id_, "name": name, "kind": kind, "person": person, "seconds": round(seconds)},
            prints,
        )
        for id_, name, kind, person, seconds, prints in rows
    ]
    found = _likely(voices, apart, only=voice)
    return next((f for (v, _), f in zip(voices, found) if v["id"] == voice), None)


def _units(prints) -> np.ndarray:
    """Prints as rows of unit length."""
    rows = np.array(prints, dtype=float)
    norms = np.linalg.norm(rows, axis=1, keepdims=True)
    return rows / np.where(norms == 0, 1, norms)


def _likely(
    voices: list[tuple[dict, list[list[float]] | None]],
    apart: set[frozenset],
    only: str | None = None,
) -> list[dict | None]:
    """For each voice, who it's likely the same person as, or None: an
    unnamed one, someone named, a background voice or an unnamed voice heard
    longer; a named one, someone else named. `sure` when it's as alike as
    the night's own match with someone named ([SURE]) or background
    ([SURE_BACKGROUND]), which the console may merge in bulk ([merge_sure]
    takes only what is still sure). A background one says its kind (`of`).
    Two voices are as alike as their most alike prints (each voice's
    `prints`, a list of them). With `only`, a voice's id, only that one's
    is found (the rest None), against all of them.

    The user's word always stands: a voice marked background gets no
    suggestion, one marked a person is never suggested as background, a
    background voice is background even with a name, and two voices set
    apart are never suggested as one."""
    with_print = [(i, v) for i, (v, p) in enumerate(voices) if p]
    if len(with_print) < 2:
        return [None] * len(voices)
    # every print, a row each, each voice's together from its start
    counts = [len(voices[i][1]) for i, _ in with_print]
    starts = np.cumsum([0, *counts[:-1]])
    prints = _units([p for i, _ in with_print for p in voices[i][1]])
    found: list[dict | None] = [None] * len(voices)
    for a, (i, voice) in enumerate(with_print):
        named = voice["name"] is not None
        if voice["kind"] is not None or (only is not None and voice["id"] != only):
            continue
        # how alike this voice is to each, by their most alike prints: a
        # voice's few prints against all of them, not every pair of voices
        mine = prints[starts[a] : starts[a] + counts[a]]
        alike = np.maximum.reduceat((mine @ prints.T).max(axis=0), starts)
        person = voice["person"] or named
        # the likeliest, and how alike the next likeliest is: nothing else counts
        best, runner_up = None, -1.0
        for b, (_, other) in enumerate(with_print):
            if a == b or frozenset((voice["id"], other["id"])) in apart:
                continue
            if other["kind"] is not None:
                kind = None if person else "background"
            elif named:
                kind = "person" if other["name"] is not None else None
            elif other["name"] is not None:
                kind = "person"
            # another unnamed voice, only one heard longer: the pair is
            # suggested once, the smaller into the larger
            elif other["seconds"] > voice["seconds"] or (
                other["seconds"] == voice["seconds"] and other["id"] < voice["id"]
            ):
                kind = "unnamed"
            else:
                kind = None
            if kind is None:
                continue
            similarity = float(alike[b])
            if best is None or similarity > best[0]:
                runner_up = best[0] if best else runner_up
                best = (similarity, kind, other)
            elif similarity > runner_up:
                runner_up = similarity
        if best is None:
            continue
        similarity, kind, other = best
        # named people and other unnamed voices only when as alike as the night's own match
        floor = LIKELY if kind != "unnamed" and not named else SURE
        if similarity < floor or similarity - runner_up < CLEAR:
            continue
        found[i] = {
            "id": other["id"],
            "name": other["name"],
            "kind": kind,
            "similarity": round(similarity, 2),
            "sure": not named
            and (
                (kind == "person" and similarity >= SURE)
                or (kind == "background" and similarity >= SURE_BACKGROUND)
            ),
            "of": other["kind"] if kind == "background" else None,
        }
    return found
