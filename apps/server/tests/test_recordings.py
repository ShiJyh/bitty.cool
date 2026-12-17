"""The recordings folder: where a piece is on its way through the night, how
long it is, and what's kept of it after."""

import asyncio
import struct
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from bitty_server import night as nights
from bitty_server import recordings
from bitty_server.night import Night
from bitty_server.settings import Settings
from bitty_server.worker import Worker


def page(granule: int, body: bytes) -> bytes:
    """One Ogg page holding `body` (under 255 bytes)."""
    return (
        b"OggS" + bytes(2) + struct.pack("<q", granule) + bytes(12) + bytes([1, len(body)]) + body
    )


def opus(seconds: float, skip: int = 312) -> bytes:
    """Ogg Opus as the watch writes it, but for the sound."""
    head = b"OpusHead" + bytes([1, 1]) + struct.pack("<HIhB", skip, 16_000, 0, 0)
    return page(0, head) + page(0, b"OpusTags") + page(int(seconds * 48_000) + skip, b"\x00" * 60)


def ms(at: datetime) -> int:
    return int(at.timestamp() * 1000)


def piece(folder: Path, kind: str, watch: str, at: int, audio: bytes = b"OggS") -> Path:
    path = folder / kind / watch / f"{at}.ogg"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(audio)
    return path


def test_how_long_a_piece_is_comes_from_its_last_page(tmp_path):
    path = tmp_path / "a.ogg"
    path.write_bytes(opus(104.2))
    assert recordings.seconds(path) == 104.2
    for broken in (b"not audio", opus(1)[:40]):
        path.write_bytes(broken)
        assert recordings.seconds(path) is None


def test_a_transcribed_piece_is_kept_for_the_days_set_then_deleted(tmp_path):
    today = ms(datetime.now().astimezone() - timedelta(minutes=5))
    old = ms(datetime.now().astimezone() - timedelta(days=9))
    for at in (today, old):
        recordings.keep(tmp_path, "watch-a", at, piece(tmp_path, "incoming", "watch-a", at), 7)
    # older than kept already: gone at once
    assert [p.name for _, p in recordings.pieces(tmp_path / "kept")] == [f"{today}.ogg"]
    assert recordings.pieces(tmp_path / "incoming") == []
    # no recordings kept: deleted as soon as it's transcribed
    recordings.keep(
        tmp_path, "watch-a", today + 1, piece(tmp_path, "incoming", "watch-a", today + 1), 0
    )
    assert len(recordings.pieces(tmp_path / "kept")) == 1
    assert recordings.prune(tmp_path, 0) == 1
    assert recordings.pieces(tmp_path / "kept") == []


def test_days_with_audio_transcribed_or_not_and_asking_again(tmp_path):
    day = date(2026, 11, 30)
    morning = ms(datetime(2026, 11, 30, 9).astimezone())
    piece(tmp_path, "kept", "watch-a", morning, opus(60))
    piece(tmp_path, "incoming", "watch-b", morning + 600_000)
    piece(tmp_path, "kept", "watch-a", ms(datetime(2026, 12, 1, 9).astimezone()))
    # another watch's, the same millisecond; and one sent again after its night
    piece(tmp_path, "incoming", "watch-b", morning)
    piece(tmp_path, "incoming", "watch-a", morning)
    assert recordings.days(tmp_path) == {
        day: {"recordings": 3, "transcribed": 1},
        date(2026, 12, 1): {"recordings": 1, "transcribed": 1},
    }
    assert [
        (p["watch"], p["piece"], p["seconds"], p["transcribed"])
        for p in recordings.for_day(tmp_path, day)
    ] == [
        ("watch-a", morning, 60.0, True),
        ("watch-b", morning, None, False),
        ("watch-b", morning + 600_000, None, False),
    ]
    kept = tmp_path / "kept" / "watch-a" / f"{morning}.ogg"
    assert recordings.path_of(tmp_path, "watch-a", morning) == kept
    assert recordings.path_of(tmp_path, "watch-b", morning).parent.name == "watch-b"
    for wrong in ("..", ".", "../kept", "watch-c"):
        assert recordings.path_of(tmp_path, wrong, morning) is None
    # asked again: the day's kept pieces go back to the night, and still
    # play; asking twice queues nothing more
    assert recordings.redo(tmp_path, {day}) == 1
    assert recordings.redo(tmp_path, {day}) == 1
    redo = tmp_path / "redo" / "watch-a" / f"{morning}.ogg"
    assert recordings.path_of(tmp_path, "watch-a", morning) == redo
    assert recordings.redo(tmp_path, None) == 2
    assert recordings.pieces(tmp_path / "kept") == []
    # queued work is left to the night, unless no night will get to it
    assert recordings.prune(tmp_path, 0) == 0
    assert recordings.prune(tmp_path, 0, queued=True) == 2


def night_of(tmp_path: Path) -> Night:
    settings = Settings(tmp_path / "settings.json")
    return Night(None, tmp_path / "ambient", Worker(None, None), settings, print)


async def test_keeping_recordings_for_less_mid_night_leaves_it_the_pieces_its_reading(tmp_path):
    night = night_of(tmp_path)
    old = ms(datetime.now().astimezone() - timedelta(days=30))
    queued = piece(tmp_path / "ambient", "redo", "watch-a", old)
    night.running = True
    await night.forget_recordings(queued=True)
    assert queued.exists()
    night.running = False
    await night.forget_recordings(queued=True)
    assert not queued.exists()


async def test_a_night_that_fails_to_start_leaves_the_next_ones_running(tmp_path, monkeypatch):
    night = night_of(tmp_path)
    monkeypatch.setattr(nights, "NAP", 0)
    tries = []

    async def at_night():
        tries.append(1)
        if len(tries) == 1:
            raise OSError("the recordings folder went away")
        if len(tries) == 3:
            raise asyncio.CancelledError

    async def at_once():
        pass

    monkeypatch.setattr(night, "_wait_for_the_night", at_once)
    monkeypatch.setattr(night, "_at_night", at_night)
    with pytest.raises(asyncio.CancelledError):
        await night.every_night()
    assert len(tries) == 3


async def test_the_night_counts_from_its_time_as_it_is_now(tmp_path, monkeypatch):
    night = night_of(tmp_path)
    monkeypatch.setattr(nights, "NAP", 60)
    slept = []

    async def sleep(seconds):
        slept.append(seconds)
        if len(slept) == 1:
            # meanwhile, the user moves the night to within the minute
            soon = datetime.now() + timedelta(seconds=60)
            night.settings.change_night({"at": soon.strftime("%H:%M")})

    monkeypatch.setattr(nights.asyncio, "sleep", sleep)
    night.settings.change_night({"at": (datetime.now() - timedelta(hours=1)).strftime("%H:%M")})
    await night._wait_for_the_night()
    assert len(slept) == 2 and slept[0] == 60 and slept[1] <= 60


def test_battery_log_keeps_only_the_days_kept(tmp_path, monkeypatch):
    log = tmp_path / "battery.log"
    now = datetime.now().astimezone()
    at = [(now - timedelta(days=d)).isoformat(timespec="seconds") for d in (40, 1)]
    lines = [f"{when} 1796000000000.ogg 50\n" for when in at]
    log.write_text("".join(lines))
    monkeypatch.setattr(nights, "BATTERY_TRIM", 0)
    nights._trim_battery(log, 30)
    assert log.read_text() == lines[1]
