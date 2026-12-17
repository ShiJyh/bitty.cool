"""Writes Bitty's face for the apps that can't draw it, the site on a square
screen and the watch on a round one: each mood's frames as one sheet of tiles,
and a manifest that says where everything is and how long it lasts.

The site and the watch play these. Moods are whole loops. The
clock's time is not known in advance, so it comes in parts that the site adds
up: the face with its eyes left out while the time shows, and for each frame
the time shows, the light of every digit in every place, and of the colon.
Light adds to the face behind it, so a frame of the panel is the face plus the
light of its four digits and colon, times the brightness of the hour.

The square export also has the glass alone (`look`), so the site can move what
is drawn on it toward the pointer; the watch's has none.
"""

import argparse
import json
from pathlib import Path

from PIL import Image, ImageChops

from bitty_face import clock
from bitty_face.face import (
    BROWS_END,
    EYES_START,
    FRAME_MS,
    FRAMES,
    GRID,
    MOODS,
    UNITS,
    draw,
    glass,
    mood_frames,
)

SIZE = 32  # by default, the desk panel's
COLUMNS = 16  # tiles across a sheet
BLANK = ("  ", "  ")
SLOTS = 4  # digits: two in each eye


def in_slot(slot: int, digit: str) -> tuple[str, str]:
    """Eyes with only `digit`, in the `slot`th place from the left."""
    places = [" "] * SLOTS
    places[slot] = digit
    return places[0] + places[1], places[2] + places[3]


def sheet(tiles: list[Image.Image]) -> Image.Image:
    size, _ = tiles[0].size
    rows = -(-len(tiles) // COLUMNS)
    image = Image.new("RGB", (COLUMNS * size, rows * size))
    for i, tile in enumerate(tiles):
        image.paste(tile, ((i % COLUMNS) * size, (i // COLUMNS) * size))
    return image


def clock_tiles(
    size: int = SIZE, round_screen: bool = False
) -> tuple[list[Image.Image], dict]:
    tiles: list[Image.Image] = []
    faces = {}
    for face in clock.FACES:
        start = len(tiles)
        for index in range(clock.FACE_FRAMES):
            pose = clock.pose(face, index, BLANK, colon=0)
            tiles.append(draw(size, pose, clock.glow(index), round_screen))
        faces[face] = {"start": start}

    def light_of(index: int, digits: tuple[str, str], colon: float) -> Image.Image:
        glow = clock.glow(index)
        behind = draw(
            size, clock.pose("idle", index, BLANK, colon=0), glow, round_screen
        )
        lit = draw(size, clock.pose("idle", index, digits, colon), glow, round_screen)
        return ImageChops.subtract(lit, behind)

    shown = range(clock.EYES_SHUT, clock.DIGITS_SHUT + 1)
    digits = len(tiles)
    for index in shown:
        for slot in range(SLOTS):
            for digit in "0123456789":
                tiles.append(light_of(index, in_slot(slot, digit), 0))
    colon = len(tiles)
    for index in shown:
        tiles.append(light_of(index, BLANK, 1))

    return tiles, {
        "frames": clock.FACE_FRAMES,
        "eyesShut": clock.EYES_SHUT,
        "digitsOpen": clock.DIGITS_OPEN,
        "digitsShut": clock.DIGITS_SHUT,
        "digitsMs": clock.DIGITS_MS,
        "colonMs": clock.COLON_MS,
        "night": {
            "from": clock.NIGHT_FROM,
            "until": clock.NIGHT_UNTIL,
            "brightness": clock.NIGHT_BRIGHTNESS,
        },
        "faces": faces,
        "digits": digits,  # then by frame, slot and digit
        "colon": colon,  # then by frame
    }


def export(out: Path, size: int = SIZE, round_screen: bool = False) -> None:
    out.mkdir(parents=True, exist_ok=True)
    manifest: dict = {
        "size": size,
        "round": round_screen,
        "columns": COLUMNS,
        "frameMs": FRAME_MS,
        "moods": {},
    }
    for mood in MOODS:
        frames = mood_frames(size, mood, round_screen)
        sheet(frames).save(out / f"{mood}.png", optimize=True)
        manifest["moods"][mood] = {"sheet": f"{mood}.png", "frames": FRAMES}
    tiles, manifest["clock"] = clock_tiles(size, round_screen)
    sheet(tiles).save(out / "clock.png", optimize=True)
    manifest["clock"]["sheet"] = "clock.png"
    if not round_screen:
        # for the site, whose face looks at the pointer: the glass alone,
        # and the rows where the brows end and the eyes begin
        glass(size).save(out / "glass.png", optimize=True)
        manifest["look"] = {
            "glass": "glass.png",
            "browsEnd": BROWS_END * size / UNITS,
            "eyesStart": EYES_START * size / UNITS,
        }
    (out / "face.json").write_text(json.dumps(manifest, indent=2) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(prog="bitty-face-export", description=__doc__)
    parser.add_argument("out", type=Path, help="the folder to write to")
    parser.add_argument(
        "--size",
        type=int,
        default=SIZE,
        help=f"pixels a side, at least {GRID} (default {SIZE})",
    )
    parser.add_argument(
        "--round",
        action="store_true",
        help="fill a round screen, a watch's, instead of a square one",
    )
    args = parser.parse_args()
    if args.size < GRID:
        parser.error(f"--size must be at least {GRID}")
    export(args.out, args.size, args.round)


if __name__ == "__main__":
    main()
