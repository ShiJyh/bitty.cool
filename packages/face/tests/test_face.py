import hashlib
import importlib.util
import json
from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image, ImageChops

from bitty_face import clock, export, palette
from bitty_face.face import (
    BROWS_END,
    EYES_START,
    MOODS,
    UNITS,
    Pose,
    draw,
    glass,
    mood_frames,
)

APPS = Path(__file__).parents[3] / "apps"
# where the apps that can't run Python keep the face `bitty-face-export` wrote
EXPORTS = {
    "site": APPS / "web" / "static" / "face",
    "watch": APPS / "watch" / "app" / "src" / "main" / "assets" / "face",
}


@pytest.mark.parametrize("mood", sorted(MOODS))
def test_moods_start_and_end_on_the_same_face(mood: str) -> None:
    # so one can follow another without a jump
    idle = mood_frames(32, "idle")
    frames = mood_frames(32, mood)

    assert frames[0].tobytes() == idle[0].tobytes()
    assert frames[-1].tobytes() == idle[-1].tobytes()


def lit_outside_the_circle(round_screen: bool, pose: Pose) -> int:
    """How much light `pose` adds, over the same face without it, where a
    round screen has no pixels."""
    size = 32
    plain = draw(size, Pose(), 1, round_screen)
    lit = ImageChops.difference(draw(size, pose, 1, round_screen), plain)
    middle, reach = (size - 1) / 2, size / 2
    return max(
        max(lit.getpixel((x, y)))
        for x in range(size)
        for y in range(size)
        if (x - middle) ** 2 + (y - middle) ** 2 > reach**2
    )


EXTRAS = {
    "question mark": Pose(question=1),
    **{f"Z {risen}": Pose(zs=(risen,)) for risen in (0.25, 0.5, 0.75)},
}


@pytest.mark.parametrize("extra", sorted(EXTRAS))
def test_a_round_faces_extras_stay_inside_the_circle(extra: str) -> None:
    assert lit_outside_the_circle(True, EXTRAS[extra]) < 8


def test_where_the_square_face_puts_them_a_round_screen_cuts_off() -> None:
    # why the round face has a layout of its own
    assert lit_outside_the_circle(False, EXTRAS["question mark"]) >= 8


def test_the_clock_shows_the_minute_in_its_eyes() -> None:
    one, _ = clock.frames(32, datetime(2026, 11, 25, 10, 41))
    two, _ = clock.frames(32, datetime(2026, 11, 25, 10, 42))

    # the same face to begin with, but not the same time
    assert one[0].tobytes() == two[0].tobytes()
    assert [f.tobytes() for f in one] != [f.tobytes() for f in two]


def compose_clock(
    tiles: list[Image.Image], parts: dict, now: datetime
) -> list[Image.Image]:
    """The clock's frames at `now`, added up from its exported parts the way
    the site does it."""
    face = parts["faces"][clock.face_at(now)]
    brightness = parts["night"]["brightness"] if clock.face_at(now) == "sleepy" else 1

    def lit(base: Image.Image, index: int, colon: bool) -> Image.Image:
        step = index - parts["eyesShut"]
        lights = [
            parts["digits"] + (step * export.SLOTS + slot) * 10 + int(digit)
            for slot, digit in enumerate("".join(clock.digits_at(now)))
        ]
        if colon:
            lights.append(parts["colon"] + step)
        for tile in lights:
            light = tiles[tile].point(lambda v: round(v * brightness))
            base = ImageChops.add(base, light)
        return base

    frames = []
    for index in range(parts["frames"]):
        base = tiles[face["start"] + index]
        frames.append(lit(base, index, True) if clock.shows_digits(index) else base)
        if index == parts["digitsOpen"]:
            for beat in range(parts["digitsMs"] // parts["colonMs"]):
                frames.append(lit(base, index, beat % 2 == 0))
    return frames


@pytest.mark.parametrize(
    ("now", "size", "round_screen"),
    [
        (datetime(2026, 11, 25, 10, 42), 32, False),
        (datetime(2026, 11, 25, 15, 0), 32, False),  # surprised on the hour
        (datetime(2026, 11, 25, 23, 58), 32, False),  # sleepy and dim at night
        (datetime(2026, 11, 25, 10, 42), 48, False),  # not a multiple of the grid
        (datetime(2026, 11, 25, 10, 42), 32, True),  # the watch's
    ],
)
def test_the_exported_clock_adds_up_to_the_panels(
    now: datetime, size: int, round_screen: bool
) -> None:
    tiles, parts = export.clock_tiles(size, round_screen)
    panel, _ = clock.frames(size, now, round_screen)
    site = compose_clock(tiles, parts, now)

    assert len(site) == len(panel)
    for ours, theirs in zip(site, panel):
        # light from neighbouring digits overlaps a little where it adds up
        worst = max(
            high for _, high in ImageChops.difference(ours, theirs).getextrema()
        )
        assert worst <= 12


def test_a_frame_is_its_glass_where_nothing_is_drawn() -> None:
    # the site moves what's drawn over the glass to look at the pointer
    size = 32
    behind = glass(size)
    for frame in mood_frames(size, "idle")[::30]:
        # the bottom rows, below the eyes and their glow
        rows = (0, size - 3, size, size)
        assert frame.crop(rows).tobytes() == behind.crop(rows).tobytes()
    assert 0 < BROWS_END < EYES_START < UNITS


@pytest.mark.parametrize("app", sorted(EXPORTS))
def test_the_apps_copies_are_current(app: str, tmp_path: Path) -> None:
    # the site and the watch play what `bitty-face-export` wrote; run it again
    # for each after a change
    assets = EXPORTS[app]
    manifest = json.loads((assets / "face.json").read_text())
    export.export(tmp_path, manifest["size"], manifest["round"])

    written = sorted(path.name for path in tmp_path.iterdir())
    assert written == sorted(path.name for path in assets.iterdir())
    for name in written:
        fresh, committed = tmp_path / name, assets / name
        if name.endswith(".json"):
            assert json.loads(fresh.read_text()) == json.loads(committed.read_text())
            continue
        # pixels, not bytes: another PNG encoder may write the same picture differently
        with Image.open(fresh) as a, Image.open(committed) as b:
            assert (a.mode, a.size) == (b.mode, b.size), name
            assert a.tobytes() == b.tobytes(), name


def test_bittys_look_is_current_everywhere_it_is_written() -> None:
    # the console, the site, the watch and Hermes's dashboard wear what
    # `bitty-face-palette` wrote; run it again after changing the palette
    for path, write in palette.OUTPUTS.items():
        assert (APPS.parent / path).read_text() == write(), path


def test_the_brand_stylesheets_version_is_the_digest_of_what_it_says() -> None:
    # a copy kept elsewhere is current while its version matches
    header, body = palette.css().split("*/\n\n", 1)
    digest = hashlib.sha256(body.encode()).hexdigest()[:12]
    assert header.startswith(f"/* Bitty's look, version {digest}:")


def test_the_apps_serve_the_icons_design_made() -> None:
    # design/build_icons.py copies them; run it again after changing the face
    root = APPS.parent
    spec = importlib.util.spec_from_file_location(
        "build_icons", root / "design" / "build_icons.py"
    )
    build_icons = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build_icons)
    for folder, files in build_icons.APP_ICONS.items():
        for name, source in files.items():
            assert (root / folder / name).read_bytes() == (
                root / "design" / source
            ).read_bytes(), name
