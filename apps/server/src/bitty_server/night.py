"""The night: what the watches recorded all day, transcribed by the worker
(apps/worker) a piece at a time and kept in Bitty's database.

It runs at the console's time (Listening → the night) while a worker is set
up and listening all day is on, or pieces wait for it; the console can also
start it now. Each piece
goes to the worker with the voices as they stand and the judges to ask
(judges.py), and comes back as lines and what it changed of the voices, kept
in one transaction; only then is its audio moved on, kept for the console to
play as long as it says, or deleted (recordings.py). Names and marks given
meanwhile are never undone: a piece brings back prints and seconds, never
names. A piece the console asked to transcribe again (redo/) goes the same
way, its new lines replacing the old in that transaction.

A piece whose audio can't be read three nights running is set aside in
`failed/`; any other failure (the worker, the database) stops the night with
the rest of the pieces kept for the next, and tells the user on the watch.
Days older than the console's settings are forgotten first, and recordings
kept longer than it says.

Also each voice's sample that has no words yet is heard again, so the console
shows what its sample says.
"""

import asyncio
import base64
import json
import logging
import re
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from psycopg_pool import ConnectionPool

from bitty_server import recordings
from bitty_server import worker as working
from bitty_server.db import BACKGROUND
from bitty_server.judges import Judges
from bitty_server.settings import Settings
from bitty_server.voices import average, columns, fewest, learn, prints_of
from bitty_server.worker import Worker

log = logging.getLogger("bitty-server.night")


class Busy(Exception):
    """A night is running."""


TRIES = 3
PREPARE_SECONDS = 45 * 60
# how often the schedule looks at the night's time again
NAP = 60
VOICE_ID = re.compile(r"voice-\d{1,9}")
# battery.log is trimmed once it's this big
BATTERY_TRIM = 1024 * 1024
# whose the pieces recorded before watches paired are: they lay in incoming/ itself
BEFORE_PAIRING = "watch-from-before-pairing"


class Night:
    def __init__(
        self,
        database: ConnectionPool | None,
        ambient: Path,
        worker: Worker,
        settings: Settings,
        tell,
        judges: Judges | None = None,
    ):
        self.database, self.ambient, self.worker, self.settings = (
            database,
            ambient,
            worker,
            settings,
        )
        self.judges = judges
        # tell(text): a word to the user's watch, best-effort
        self.tell = tell
        self.running = False
        # one at a time: a night starting, and recordings queued to be transcribed again
        self.moving = asyncio.Lock()
        # how the last night went, kept across restarts
        self.kept = ambient / "last_night.json"
        self._adopt_old_layout()

    def _adopt_old_layout(self) -> None:
        """Pieces, set-aside pieces and their tries from before each watch had
        a folder, into a folder of their own: otherwise no night would see
        them, and their audio would stay on disk for good."""
        for kind in ("incoming", "failed"):
            flat = sorted((self.ambient / kind).glob("[0-9]" * 13 + ".ogg"))
            if flat:
                folder = self.ambient / kind / BEFORE_PAIRING
                folder.mkdir(parents=True, exist_ok=True)
                for piece in flat:
                    piece.replace(folder / piece.name)
                log.info(
                    "%d pieces in %s/ from before pairing, kept for the night", len(flat), kind
                )
        for tries in (self.ambient / "tries").glob("[0-9]" * 13):
            tries.replace(tries.with_name(f"{BEFORE_PAIRING}-{tries.name}"))

    @property
    def set_up(self) -> bool:
        return self.database is not None and self.worker.set_up

    @property
    def last(self) -> dict | None:
        try:
            return json.loads(self.kept.read_text())
        except (OSError, ValueError):
            return None

    def status(self) -> dict:
        return {
            "set_up": self.set_up,
            "running": self.running,
            "waiting": len(recordings.pieces(self.ambient / "incoming")),
            "again": len(recordings.pieces(self.ambient / "redo")),
            "last": self.last,
        }

    async def every_night(self) -> None:
        """Runs the night at the console's time, each day, while listening all
        day is on or something waits for it. Without a night, the recordings
        kept are still deleted on time. Nothing that fails one day stops the
        next."""
        first = True
        while True:
            try:
                if first:
                    first = False
                    await self.forget_recordings()
                await self._wait_for_the_night()
                await self._at_night()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("the night's schedule failed; it goes on tomorrow")
                await asyncio.sleep(NAP)

    async def _wait_for_the_night(self) -> None:
        """Sleeps till the console's time, looking again every NAP, so a time
        changed meanwhile (or a clock moved: summer time, a suspended host)
        counts from then."""
        while (left := _until(self.settings.read()["night"]["at"])) > NAP:
            await asyncio.sleep(NAP)
        await asyncio.sleep(left)

    async def _at_night(self) -> None:
        settings = self.settings.read()
        waiting = await asyncio.to_thread(self.status)
        if self.running:
            return
        if self.set_up and (settings["watch"]["ambient"] or waiting["waiting"] or waiting["again"]):
            await self.run()
        else:
            await self.forget_recordings(queued=True)

    async def forget_recordings(self, queued: bool = False) -> int:
        """Deletes the recordings kept longer than the console says (see
        recordings.prune), and battery.log's lines as old as the transcripts
        kept; how many recordings."""
        settings = self.settings.read()
        # those queued again are a running night's to read: it forgets them itself when done
        queued = queued and not self.running

        def forget() -> int:
            _trim_battery(self.ambient / "battery.log", settings["keep_days"])
            return recordings.prune(self.ambient, settings["keep_audio_days"], queued)

        return await asyncio.to_thread(forget)

    async def run(self) -> dict:
        """One night; what came of it (also kept as `last`)."""
        async with self.moving:
            if self.running:
                raise Busy()
            self.running = True
        started = time.time()
        try:
            result = await self._run()
        except Exception as e:
            log.exception("the night failed")
            result = {"failed": f"{type(e).__name__}: {e}"[:300]}
        finally:
            self.running = False
            # after the night, so what was queued for it was heard first (or
            # tried: a night that failed doesn't keep it past its time)
            await self.forget_recordings(queued=True)
        last = result | {"started": started, "finished": time.time()}
        self.kept.parent.mkdir(parents=True, exist_ok=True)
        self.kept.write_text(json.dumps(last))
        if "failed" in result or result.get("set_aside"):
            self.tell(_told(result))
        return last

    async def _run(self) -> dict:
        settings = self.settings.read()
        forgotten = await asyncio.to_thread(self._prune, settings["keep_days"])
        waiting = [(w, p, False) for w, p in recordings.pieces(self.ambient / "incoming")] + [
            (w, p, True) for w, p in recordings.pieces(self.ambient / "redo")
        ]
        done = set_aside = 0
        if waiting:
            await self._prepare()
        oldest = date.today() - timedelta(days=settings["keep_days"])
        for watch, path, again in waiting:
            piece = int(path.stem)
            if again and recordings.piece_day(piece) < oldest:
                # its day was forgotten meanwhile: it isn't brought back
                path.unlink(missing_ok=True)
                continue
            kept = None if again else await asyncio.to_thread(self._kept, piece, watch)
            if kept is not None:
                # sent again, or a night stopped after keeping it: its audio
                # goes where the database has it
                await asyncio.to_thread(
                    recordings.keep, self.ambient, watch, kept, path, settings["keep_audio_days"]
                )
                continue
            voices = await asyncio.to_thread(self._voices)
            try:
                audio = await asyncio.to_thread(path.read_bytes)
            except FileNotFoundError:
                continue  # deleted meanwhile: the console kept recordings for less
            try:
                answer = await self.worker.piece(
                    audio,
                    voices,
                    night_languages(settings),
                    self.judges.for_worker() if self.judges else [],
                )
            except working.Unreadable:
                set_aside += self._unreadable(watch, path)
                continue
            except (working.Failed, working.NotSetUp) as e:
                return {
                    "failed": str(e),
                    "done": done,
                    "left": len(waiting) - done,
                    "forgotten": forgotten,
                }
            kept = await asyncio.to_thread(self._keep, piece, watch, answer, again, voices)
            await asyncio.to_thread(
                recordings.keep, self.ambient, watch, kept, path, settings["keep_audio_days"]
            )
            (self.ambient / "tries" / f"{watch}-{piece}").unlink(missing_ok=True)
            done += 1
        heard = await self._hear_samples()
        log.info("the night: %d pieces, %d set aside, %d samples heard", done, set_aside, heard)
        return {
            "done": done,
            "set_aside": set_aside,
            "forgotten": forgotten,
            "samples_heard": heard,
        }

    async def _prepare(self) -> None:
        """Has the worker load the night's models, waiting till they are."""
        state = await self.worker.prepare()
        deadline = time.monotonic() + PREPARE_SECONDS
        while state["state"] != "ready":
            if state["state"] == "failed":
                raise working.Failed(f"the worker's night models didn't load: {state.get('error')}")
            if time.monotonic() > deadline:
                raise working.Failed("the worker took too long to load the night's models")
            await asyncio.sleep(10)
            state = await self.worker.night_state()

    def _unreadable(self, watch: str, path: Path) -> int:
        """Counts a night a piece couldn't be read; set aside after TRIES."""
        tries = self.ambient / "tries" / f"{watch}-{path.stem}"
        tries.parent.mkdir(parents=True, exist_ok=True)
        count = int(tries.read_text()) + 1 if tries.exists() else 1
        if count < TRIES:
            tries.write_text(str(count))
            return 0
        failed = self.ambient / "failed" / watch
        failed.mkdir(parents=True, exist_ok=True)
        path.replace(failed / path.name)
        tries.unlink(missing_ok=True)
        log.warning("a piece couldn't be read in %d nights; set aside", TRIES)
        return 1

    # -- the database (in threads) -------------------------------------------------

    def _prune(self, keep_days: int) -> int:
        """Forgets the days older than `keep_days`: their lines and Hermes's
        notes on them, which hold the same conversations."""
        oldest = date.today() - timedelta(days=keep_days)
        with self.database.connection() as db, db.transaction():
            gone = db.execute("delete from pieces where day < %s", (oldest,)).rowcount
            db.execute("delete from day_notes where day < %s", (oldest,))
        cutoff = time.time() - keep_days * 86400
        for set_aside in (self.ambient / "failed").glob("*/*.ogg"):
            if set_aside.stat().st_mtime < cutoff:
                set_aside.unlink()
        return gone

    def _kept(self, piece: int, watch: str) -> int | None:
        """This watch's piece as the database has it already, if it does
        (moved on a millisecond or so if another watch's began at the same
        one; from before pieces said their watch, at its own)."""
        with self.database.connection() as db:
            found = db.execute(
                """select piece from pieces where (piece >= %s and piece < %s and watch = %s)
                   or (piece = %s and watch is null) order by piece limit 1""",
                (piece, piece + 1000, watch, piece),
            ).fetchone()
        return found[0] if found else None

    def _voices(self) -> dict:
        """The voices as the worker matches against them: no lines, no
        samples. Each with its prints, and their average as `print` for a
        worker that still matches by one."""
        with self.database.connection() as db:
            rows = db.execute(
                f"select v.id, v.name, v.prints, v.print_seconds, v.seconds, {BACKGROUND}, v.sample "
                "from voices v order by v.id"
            ).fetchall()
            counter = db.execute("select value from counters where name = 'next_voice'").fetchone()
        voices = []
        for id_, name, matrix, learned, seconds, background, sample in rows:
            prints = prints_of(matrix, learned)
            voices.append(
                {
                    "id": id_,
                    "name": name,
                    "prints": prints,
                    "print": average(prints),
                    "seconds": seconds,
                    "background": background,
                    "sample": sample,
                }
            )
        return {"voices": voices, "next": counter[0] if counter else 1}

    async def redo(self, days: set[date] | None) -> int:
        """Has the next night transcribe again the recordings kept of `days`
        (all, when None); how many pieces are queued for those days. Not
        while a night runs: it may be moving them itself."""
        async with self.moving:
            if self.running:
                raise Busy()
            return await asyncio.to_thread(recordings.redo, self.ambient, days)

    def _keep(
        self, piece: int, watch: str, answer: dict, again: bool = False, sent: dict | None = None
    ) -> int:
        """A piece's lines and what it changed of the voices, in one
        transaction; the piece as the database calls it. A piece heard
        `again` leaves the voices it heard before as they are: they learned
        from it the first time. `sent` is the voices as the worker was given
        them (`_voices`).

        The worker's answer was made from `sent`, and the user may have
        changed the voices while it worked. What of it stands:
        - names and marks: never in the answer, never written; the user's
          stand.
        - a voice forgotten, or merged into another, meanwhile: its row is
          gone and stays gone; its lines in this piece are `unknown`, and
          what the piece taught it is dropped.
        - a voice merged into (or otherwise changed) meanwhile: its prints
          and seconds as they are now stand, and the piece's learning is
          learned into them again (`_folded`), so neither the merge's prints
          nor the piece's are lost. Prints written back as sent only when
          the voice is still as it was sent, checked with its row locked.
        - a new voice: the worker's (no one else gives its ids).
        - media seconds, a sample and its words: added to what's there."""
        samples = self.ambient / "samples"
        with self.database.connection() as db, db.transaction():
            # another watch's piece that began the same millisecond
            while (
                other := db.execute(
                    "select watch from pieces where piece = %s", (piece,)
                ).fetchone()
            ) and other[0] not in (watch, None):
                piece += 1
            as_sent = {v["id"]: v for v in (sent or {}).get("voices", [])}
            # Every voice this piece touches (heard, or its lines'; a new one
            # only if it's in already, from a piece kept before), as they are
            # now, locked till the commit in one statement, in id order as a
            # merge locks them: no merge or forget slips in between, and none
            # waits on a lock this takes later. `no key update`, so what only
            # refers to a voice (a pair set apart, another piece's line)
            # needn't wait for the night.
            needed = {v["id"] for v in answer["voices"]} | {
                line["voice"] for line in answer["lines"] if line["voice"]
            }
            now = {
                id_: (prints_of(matrix, learned), seconds)
                for id_, matrix, learned, seconds in db.execute(
                    """select id, prints, print_seconds, seconds from voices
                       where id = any(%s) order by id for no key update""",
                    (sorted(needed),),
                )
            }
            inserted = set()
            for voice in answer["voices"]:
                sample = answer["samples"].get(voice["id"])
                if voice["new"]:
                    prints, learned = columns(_learned(voice))
                    row = db.execute(
                        """insert into voices (id, prints, print_seconds, seconds, media_seconds,
                               sample, sample_text)
                           values (%s, %s, %s, %s, %s, %s, %s) on conflict (id) do nothing
                           returning id""",
                        (
                            voice["id"],
                            prints,
                            learned,
                            voice["seconds"],
                            voice["media_seconds"],
                            sample is not None,
                            sample and sample["text"],
                        ),
                    ).fetchone()
                    if row:
                        inserted.add(row[0])
                elif again:
                    db.execute(
                        """update voices set sample = sample or %s,
                               sample_text = coalesce(%s, sample_text) where id = %s""",
                        (sample is not None, sample and sample["text"], voice["id"]),
                    )
                elif voice["id"] in now:
                    was = as_sent.get(voice["id"])
                    if was is None or now[voice["id"]] == (was["prints"], was["seconds"]):
                        learned_prints, seconds = _learned(voice), voice["seconds"]
                    else:
                        learned_prints, seconds = _folded(*now[voice["id"]], voice, was)
                    prints, learned = columns(learned_prints)
                    db.execute(
                        """update voices set prints = %s, print_seconds = %s, seconds = %s,
                               media_seconds = media_seconds + %s,
                               sample = sample or %s, sample_text = coalesce(%s, sample_text)
                           where id = %s""",
                        (
                            prints,
                            learned,
                            seconds,
                            voice["media_seconds"],
                            sample is not None,
                            sample and sample["text"],
                            voice["id"],
                        ),
                    )
                # else gone meanwhile (merged away or forgotten): it stays gone
            db.execute(
                """insert into counters (name, value) values ('next_voice', %s)
                   on conflict (name) do update set value = greatest(counters.value, excluded.value)""",
                (answer["next"],),
            )
            # the voices still here, as this commits: those locked above, and
            # the new ones put in; the lines name only these, and only these
            # get a sample (one forgotten meanwhile mustn't come back as a file)
            known = set(now) | inserted
            day = recordings.piece_day(piece)
            began = recordings.began(piece)
            db.execute(
                """insert into pieces (piece, day, watch) values (%s, %s, %s)
                   on conflict (piece) do update set day = excluded.day, imported_at = now()""",
                (piece, day, watch),
            )
            db.execute("delete from lines where piece = %s", (piece,))
            with db.cursor() as cursor:
                cursor.executemany(
                    """insert into lines (piece, day, start_at, end_at, voice, music, text, media)
                       values (%s, %s, %s, %s, %s, %s, %s, %s)""",
                    [
                        (
                            piece,
                            day,
                            began + timedelta(seconds=line["start"]),
                            began + timedelta(seconds=line["end"]),
                            line["voice"] if line["voice"] in known else None,
                            bool(line.get("music")),
                            line["text"],
                            bool(line.get("media")),
                        )
                        for line in answer["lines"]
                    ],
                )
            # the samples once their voices are in; written before the commit,
            # so a sample never goes missing for a voice that says it has one
            for voice, sample in answer["samples"].items():
                # a file named by what the worker says: only ever a voice's id
                if not VOICE_ID.fullmatch(voice):
                    raise ValueError("the worker named a sample for no voice id")
                if voice not in known:
                    continue
                samples.mkdir(parents=True, exist_ok=True)
                partial = samples / f"{voice}.partial"
                partial.write_bytes(base64.b64decode(sample["audio"]))
                partial.replace(samples / f"{voice}.ogg")
        return piece

    async def _hear_samples(self) -> int:
        """The words of each sample that has none yet (one kept before samples
        came with their words)."""
        missing = await asyncio.to_thread(self._unheard_samples)
        heard = 0
        for voice in missing:
            path = self.ambient / "samples" / f"{voice}.ogg"
            if not path.exists():
                continue
            try:
                text = await self.worker.hear_ogg(path.read_bytes())
            except working.Unreadable:
                text = ""
            except (working.Failed, working.NotSetUp) as e:
                log.warning("the samples' words wait for another night: %s", e)
                break
            await asyncio.to_thread(self._sample_text, voice, text)
            heard += 1
        return heard

    def _unheard_samples(self) -> list[str]:
        with self.database.connection() as db:
            return [
                row[0]
                for row in db.execute("select id from voices where sample and sample_text is null")
            ]

    def _sample_text(self, voice: str, text: str) -> None:
        with self.database.connection() as db:
            db.execute("update voices set sample_text = %s where id = %s", (text, voice))


def _learned(voice: dict) -> list[dict]:
    """A voice's prints as the worker sends them back, no more than this
    server keeps. A worker that learns one print sends only `print`, the
    average of all it heard of the voice: that becomes its only print,
    learned from all the voice's seconds (a newer worker splits it again as
    it hears the voice in other ways)."""
    if voice.get("prints") is not None:
        return fewest(voice["prints"])
    if voice.get("print") is not None:
        return [{"print": voice["print"], "seconds": voice["seconds"]}]
    return []


def _folded(prints: list[dict], seconds: float, voice: dict, was: dict) -> tuple[list[dict], float]:
    """A voice's prints and seconds as they are now (changed since the piece
    was sent), having learned what the piece taught it (`heard`, in order,
    as the worker learned it from the voice as sent). A worker from before
    `heard` says only where it ended: its seconds count, its prints don't."""
    for heard in voice.get("heard", []):
        if heard["print"] is not None:
            prints = learn(prints, heard["print"], heard["seconds"])
    return prints, seconds + voice["seconds"] - was["seconds"]


def night_languages(settings: dict) -> list[str]:
    """The languages the night listens for: those set for it, and the
    second language the user speaks to Bitty (they speak it around her too)."""
    second = settings["watch"].get("second_language")
    return list(dict.fromkeys([*settings["night"]["languages"], *([second] if second else [])]))


def _trim_battery(log: Path, keep_days: int) -> None:
    """Drops battery.log's lines older than `keep_days`, once it's grown
    BATTERY_TRIM: it gains a line a piece. A line a watch adds while this
    runs may be lost; it's only a battery reading."""
    try:
        if log.stat().st_size < BATTERY_TRIM:
            return
        lines = log.read_text().splitlines(keepends=True)
    except FileNotFoundError:
        return
    since = datetime.now().astimezone() - timedelta(days=keep_days)

    def recent(line: str) -> bool:
        try:
            return datetime.fromisoformat(line.split(" ", 1)[0]) >= since
        except ValueError:
            return False

    partial = log.with_name(f".{log.name}.trim")
    partial.write_text("".join(filter(recent, lines)))
    partial.replace(log)


def _until(at: str) -> float:
    """Seconds from now until the next `HH:MM`, server time."""
    hour, minute = (int(part) for part in at.split(":"))
    now = datetime.now().astimezone()
    then = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if then <= now:
        then += timedelta(days=1)
    return (then - now).total_seconds()


def _told(result: dict) -> str:
    if "failed" in result:
        return f"Last night's transcription stopped: {result['failed']} The recordings wait for tonight."
    return f"{result['set_aside']} recorded pieces couldn't be read in {TRIES} nights; they're set aside."
