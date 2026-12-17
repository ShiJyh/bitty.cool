"""The recordings folder (BITTY_AMBIENT_DIR): the pieces the watches send,
where each is on its way through the night, and what's kept of them after.

- incoming/<watch>/<piece>.ogg: sent by a watch, waiting for the night;
- redo/<watch>/<piece>.ogg: transcribed already, and asked for again on the
  console: the night transcribes it anew, replacing its lines;
- kept/<watch>/<piece>.ogg: transcribed, kept for the console to play for
  the days the console says (Listening → Keeping), then deleted;
- failed/<watch>/: what couldn't be read in three nights; tries/: their count.

A piece is Opus in Ogg, named for when it began (epoch ms), of any length up
to ten minutes. It's the user's and other people's words: never logged, and
nowhere but here and the night's worker.
"""

import re
import struct
from datetime import date, datetime, timedelta
from pathlib import Path

NAME = "[0-9]" * 13 + ".ogg"
# a watch's folder: its id, as watches.py makes them, or BEFORE_PAIRING's
WATCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
# where audio a day may be played from: all but what couldn't be read
WITH_AUDIO = ("incoming", "redo", "kept")


def pieces(folder: Path) -> list[tuple[str, Path]]:
    """The pieces in one of the folders (incoming/, redo/, kept/), oldest
    first: (the watch it's from, its file)."""
    found = (
        [
            (watch.name, piece)
            for watch in folder.iterdir()
            if watch.is_dir()
            for piece in watch.glob(NAME)
        ]
        if folder.is_dir()
        else []
    )
    return sorted(found, key=lambda found: (found[1].name, found[0]))


def piece_day(piece: int) -> date:
    """The day a piece is of: the server's own date (TZ) when it began."""
    return began(piece).date()


def began(piece: int) -> datetime:
    return datetime.fromtimestamp(piece / 1000).astimezone()


def keep(ambient: Path, watch: str, piece: int, path: Path, keep_days: int) -> None:
    """A piece the night has transcribed (`piece`, as the database now calls
    it): kept to be played for `keep_days`, or deleted when that's 0."""
    if keep_days <= 0 or piece_day(piece) < date.today() - timedelta(days=keep_days):
        path.unlink(missing_ok=True)
        return
    kept = ambient / "kept" / watch
    kept.mkdir(parents=True, exist_ok=True)
    path.replace(kept / f"{piece}.ogg")


def prune(ambient: Path, keep_days: int, queued: bool = False) -> int:
    """Deletes the kept recordings of days older than `keep_days` (all of
    them at 0), and those queued to be transcribed again too when `queued`
    (when no night will get to them); how many."""
    oldest = date.today() - timedelta(days=keep_days)
    gone = 0
    for kind in ("kept", "redo") if queued else ("kept",):
        for _, path in pieces(ambient / kind):
            if keep_days <= 0 or piece_day(int(path.stem)) < oldest:
                path.unlink(missing_ok=True)
                gone += 1
    return gone


def redo(ambient: Path, days: set[date] | None) -> int:
    """Has the night transcribe again the kept recordings of `days` (all of
    them, when None); how many of those days' pieces are now queued, asked
    for before included. Their lines stay until the new ones are in."""
    for watch, path in pieces(ambient / "kept"):
        if days is not None and piece_day(int(path.stem)) not in days:
            continue
        folder = ambient / "redo" / watch
        folder.mkdir(parents=True, exist_ok=True)
        try:
            path.replace(folder / path.name)
        except FileNotFoundError:
            pass  # deleted meanwhile
    return sum(
        1
        for _, path in pieces(ambient / "redo")
        if days is None or piece_day(int(path.stem)) in days
    )


def _recordings(ambient: Path) -> dict[tuple[str, int], tuple[str, Path]]:
    """Each piece with audio once, by (watch, piece), with where it is: one
    sent again after its night is in two folders, and plays from the later."""
    found = {}
    for kind in WITH_AUDIO:
        for watch, path in pieces(ambient / kind):
            found[(watch, int(path.stem))] = (kind, path)
    return found


def days(ambient: Path) -> dict[date, dict]:
    """Each day with recordings: how many, and how many of them transcribed
    (those may be transcribed again)."""
    counted: dict[date, dict] = {}
    for (_, piece), (kind, _) in _recordings(ambient).items():
        day = counted.setdefault(piece_day(piece), {"recordings": 0, "transcribed": 0})
        day["recordings"] += 1
        day["transcribed"] += kind == "kept"
    return counted


def for_day(ambient: Path, day: date) -> list[dict]:
    """A day's pieces with audio, in order: whose and when each began, how
    long it is, and whether it's been transcribed (`kept`) or waits for the
    night."""
    return sorted(
        (
            {
                "watch": watch,
                "piece": piece,
                "start": began(piece).isoformat(),
                "seconds": seconds(path),
                "transcribed": kind == "kept",
            }
            for (watch, piece), (kind, path) in _recordings(ambient).items()
            if piece_day(piece) == day
        ),
        key=lambda found: (found["piece"], found["watch"]),
    )


def path_of(ambient: Path, watch: str, piece: int) -> Path | None:
    """A watch's piece's audio, wherever it is now."""
    if not WATCH.fullmatch(watch):
        return None
    found = None
    for kind in WITH_AUDIO:
        path = ambient / kind / watch / f"{piece}.ogg"
        if path.is_file():
            found = path
    return found


def seconds(path: Path) -> float | None:
    """How long an Ogg Opus piece is, from its header and last page; None
    when it isn't one (or is cut short before its first page)."""
    try:
        with path.open("rb") as file:
            head = file.read(28 + 255 + 19)
            size = file.seek(0, 2)
            file.seek(max(0, size - 65_536))
            tail = file.read()
    except OSError:
        return None
    opus = head.find(b"OpusHead")
    if head[:4] != b"OggS" or opus < 0 or len(head) < opus + 12:
        return None
    skip = struct.unpack_from("<H", head, opus + 10)[0]
    last = tail.rfind(b"OggS")
    if last < 0 or last + 14 > len(tail):
        return None
    granule = struct.unpack_from("<q", tail, last + 6)[0]
    # Opus counts in 48 kHz samples whatever it was recorded at
    return max(0.0, (granule - skip) / 48_000) if granule > 0 else None
