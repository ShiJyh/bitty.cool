"""Bitty's face, her neon eyes and brows on violet glass, in one of its moods: idle,
happy, sleepy, surprised or in love, or at work as an assistant: listening,
thinking, speaking, asking for approval or out of reach of home. Drawn for a
square screen of any size."""

import math
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from itertools import pairwise
from typing import Literal

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from bitty_face import tokens
from bitty_face.color import RGB, mix
from bitty_face.tokens import rgb

# The face is laid out in the units of its design (see tokens), a square that
# fills the screen, and drawn SUPERSAMPLE times larger and then reduced, which
# smooths its edges.
UNITS = tokens.FRAME
SUPERSAMPLE = 4
# The face was tuned on a 32×32 LED panel, and its pixel-art glyphs (the clock's
# digits, the Zs) sit on a grid of that many cells. They are crisp at sizes that
# are multiples of it and slightly soft at others; below it they don't fit.
GRID = 32
PIXEL = UNITS / GRID  # units per cell of the grid

type Point = tuple[float, float]
type Stop = tuple[float, RGB, float]  # offset, color, opacity


def _stops(stops: list[tuple[float, str, float]]) -> list[Stop]:
    return [(offset, rgb(color), opacity) for offset, color, opacity in stops]


GLASS_FILL = rgb(tokens.INK)
GLOSS = _stops(tokens.GLOSS)
SWEEP = _stops(tokens.SWEEP)

EYES = [  # left, top, right, bottom
    (left, tokens.EYE_TOP, left + tokens.EYE_WIDTH, tokens.EYE_TOP + tokens.EYE_HEIGHT)
    for left in tokens.EYE_LEFTS
]
EYE_RADIUS = tokens.EYE_RADIUS
EYE = _stops(tokens.EYE)
EYE_GLOW_COLOR = rgb(tokens.GLOW_BLUE)
# The design blurs its glows by less than a pixel of a small panel, where they
# would not show, so they spread wider here.
EYE_GLOW_BLUR = 40
EYE_GLOW_DIMMEST = 0.45
EYE_GLOW_BRIGHTEST = 0.9

BROW_WIDTH = tokens.BROW_WIDTH


def _raised(line: tuple[Point, Point], by: float) -> tuple[Point, Point]:
    (x0, y0), (x1, y1) = line
    return (x0, y0 - by), (x1, y1 - by)


# Higher than the design's, which sit a pixel from the eyes on a small panel and
# blur into their glow; the left one on a single row of a 32 panel.
LEFT_BROW = _raised(tokens.LEFT_BROW, 35)
RIGHT_BROW = _raised(tokens.RIGHT_BROW, 40)
LEFT_BROW_COLORS = _stops([(0, tokens.BROW_LEFT[0], 1), (1, tokens.BROW_LEFT[1], 1)])
RIGHT_BROW_COLORS = _stops([(0, tokens.BROW_RIGHT[0], 1), (1, tokens.BROW_RIGHT[1], 1)])
LEFT_BROW_GLOW = rgb(tokens.GLOW_BLUE)
RIGHT_BROW_GLOW = rgb(tokens.VIOLET_500)
BROW_GLOW_BLUR = 20
BROW_GLOW_OPACITY = 0.5

# Bitty's moods, each a loop that starts and ends on the same face and eye
# glow, so the panel can play them one after another without a jump.
# A loop is a whole number of seconds, which is how long the panel shows each
# item it keeps, and its frames last a whole number of hundredths, as in a GIF.
FRAMES = 120
FRAME_MS = 50
GLOWS = 2  # pulses of the eye glow per loop

type Keys = list[tuple[int, float]]  # (frame, value) keys a value eases between
type Shape = Literal["open", "happy", "heart", "digits"]
type Mood = Literal[
    "idle",
    "happy",
    "sleepy",
    "surprised",
    "love",
    "listening",
    "thinking",
    "speaking",
    "asking",
    "offline",
]

SHUT_HEIGHT = 0.1  # of an open eye
LID_LINE = 0.7  # how far down the eye it shuts
SHUT_Y = 551  # where it is shut, and where the other shapes of eye grow from
LOOK = 56  # units the eyes move to the side, about 2 pixels of a 32 panel

# happy eyes are arcs, ^ ^
ARC_WIDTH = 170
ARC_HEIGHT = 110
ARC_STROKE = 40
HOP = 40  # how high the face hops when happy

# in love they are hearts
HEART_WIDTH = 210
HEART_Y = 510
HEART = _stops(tokens.HEART)
LOVE_GLOW_COLOR = rgb(tokens.PINK_600)
HEART_BEATS = 4  # per loop

# Eyes can be two digits each, drawn cell by cell to stay legible, 4 by 7 cells
# of the grid, from DIGITS_TOP down, with a colon between the eyes.
DIGITS_TOP = 15
DIGIT_GAP = 1
DIGIT_GLYPHS = {
    "0": [".##.", "#..#", "#..#", "#..#", "#..#", "#..#", ".##."],
    "1": ["..#.", ".##.", "..#.", "..#.", "..#.", "..#.", ".###"],
    "2": [".##.", "#..#", "...#", "..#.", ".#..", "#...", "####"],
    "3": [".##.", "#..#", "...#", ".##.", "...#", "#..#", ".##."],
    "4": ["#..#", "#..#", "#..#", "####", "...#", "...#", "...#"],
    "5": ["####", "#...", "###.", "...#", "...#", "#..#", ".##."],
    "6": [".##.", "#...", "#...", "###.", "#..#", "#..#", ".##."],
    "7": ["####", "...#", "..#.", "..#.", ".#..", ".#..", ".#.."],
    "8": [".##.", "#..#", "#..#", ".##.", "#..#", "#..#", ".##."],
    "9": [".##.", "#..#", "#..#", ".###", "...#", "...#", ".##."],
    " ": ["...."] * 7,  # a blank, to draw one digit of a pair on its own
}
COLON = [".......", "..##...", "..##...", ".......", "..##...", "..##..."]
COLON_LEFT = 13  # the colon's glyph, 7 wide, is centered between the eyes

# when sleepy, Zs rise past the right brow, one after another. They are drawn
# cell by cell, which a smoothed Z this small is not legible as; positions are
# in cells of the grid.
Z_GLYPH = ["#####", "...#.", "..#..", ".#...", "#####"]
Z_START = (25, 5)
Z_END = (27, 0)
Z_FRAMES = 18
Z_COLOR = (205, 195, 255)

# when thinking, three dots under the eyes light up in turn, each 2 by 2 cells
DOT_GLYPH = ["##", "##"]
DOT_LEFTS = (11, 15, 19)
DOT_TOP = 25

# when asking, a question mark shows above the right brow
QUESTION_GLYPH = [".##.", "#..#", "...#", "..#.", "....", "..#."]
QUESTION_CORNER = (25, 2)
QUESTION_COLOR = rgb(tokens.VIOLET_100)


@dataclass(frozen=True)
class Layout:
    """Where the face's extras go, in cells of the grid: the question mark's
    top left corner, the Zs' path and the thinking dots' top row."""

    question: tuple[int, int]
    z_path: tuple[tuple[int, int], tuple[int, int]]
    dots_top: int


# In the top right corner of a square screen. A round screen cuts that corner
# off, so there the question mark sits centred above the brows and the Zs
# rise further in, over the right brow; and the dots sit higher, leaving the
# wide part of the circle below them for the watch's caption.
SQUARE = Layout(QUESTION_CORNER, (Z_START, Z_END), DOT_TOP)
ROUND = Layout((14, 1), ((20, 6), (19, 2)), 23)


@dataclass(frozen=True)
class Pose:
    look: Point = (0, 0)  # units the eyes look aside and down
    lid: float = 0  # 0 open to 1 shut
    shape: Shape = "open"
    size: float = 1  # of the eyes
    hop: float = 0  # units the face is up
    brows: float = 0  # units the brows are raised
    sceptic: float = 0  # units the right brow's outer end is raised further
    love: float = 0  # 0 to 1, how pink the glow is
    zs: tuple[float, ...] = ()  # how far each Z has risen, 0 to 1
    digits: tuple[str, str] = ("", "")  # in the left and right eye, as digits
    colon: float = 0  # 0 to 1, how bright the colon between digit eyes is
    brightness: float = 1  # of the eyes and their glow
    dots: tuple[float, ...] = ()  # how bright each thinking dot is, 0 to 1
    question: float = 0  # 0 to 1, how much the question mark shows


def mood_frames(size: int, mood: Mood, round_screen: bool = False) -> list[Image.Image]:
    """A loop of FRAMES frames of FRAME_MS each, for a square screen or a
    round one (see `draw`)."""
    pose = MOODS[mood]
    frames = []
    for index in range(FRAMES):
        phase = index / FRAMES
        glow = (1 + math.cos(2 * math.pi * GLOWS * phase)) / 2
        frames.append(draw(size, pose(index), glow, round_screen))
    return frames


def ease(keys: Keys, index: int) -> float:
    """The value at a frame, eased in and out between the keys around it."""
    for (start, a), (end, b) in pairwise(keys):
        if start <= index <= end:
            t = (index - start) / (end - start)
            return a + (b - a) * (1 - math.cos(math.pi * t)) / 2
    raise ValueError(f"no key around frame {index}")


def hold(start: int, end: int, value: float, ramp: int, frames: int = FRAMES) -> Keys:
    """Keys that ease to a value by `start` and back to 0 from `end`, in a loop
    of `frames`."""
    return [
        (0, 0),
        (start - ramp, 0),
        (start, value),
        (end, value),
        (end + ramp, 0),
        (frames, 0),
    ]


def _idle(index: int) -> Pose:
    """Looks around, raises a brow at what it sees on the right, and blinks."""
    look = ease(
        [(0, 0), (40, 0), (46, -1), (62, -1), (70, 1), (90, 1), (96, 0), (120, 0)],
        index,
    )
    lid = ease(
        [
            (0, 0),
            (18, 0),
            (20, 1),
            (21, 1),
            (23, 0),
            (102, 0),
            (104, 1),
            (106, 0),
            (108, 1),
            (110, 0),
            (120, 0),
        ],
        index,
    )
    return Pose(
        look=(look * LOOK, 0),
        lid=lid,
        sceptic=ease(hold(76, 88, 34, 4), index),
    )


def _happy(index: int) -> Pose:
    """Squints into ^ ^ and hops four times."""
    lid = ease(
        [(0, 0), (8, 0), (11, 1), (14, 0), (96, 0), (99, 1), (102, 0), (120, 0)], index
    )
    hops = 0.0
    if 16 <= index <= 92:
        hops = abs(math.sin(math.pi * (index - 16) / 19)) * HOP
    return Pose(
        lid=lid,
        shape="happy" if 11 <= index < 99 else "open",
        hop=hops,
        brows=ease(hold(16, 92, 30, 6), index),
    )


def _sleepy(index: int) -> Pose:
    """Nods off, lets a few Zs rise, and wakes up."""
    lid = ease(
        [
            (0, 0),
            (14, 0),
            (28, 0.55),
            (38, 0.5),
            (42, 0.3),
            (52, 1),
            (104, 1),
            (110, 0),
            (120, 0),
        ],
        index,
    )
    zs = tuple(
        (index - start) / Z_FRAMES
        for start in (48, 66, 84)
        if start <= index <= start + Z_FRAMES
    )
    return Pose(
        look=(0, ease(hold(30, 100, 15, 16), index)),
        lid=lid,
        brows=ease(hold(30, 100, -10, 16), index),
        sceptic=ease(hold(30, 100, -40, 16), index),
        zs=zs,
    )


def _surprised(index: int) -> Pose:
    """Goes wide-eyed, blinks twice, and looks around for what it was."""
    look = ease(
        [(0, 0), (52, 0), (56, -1), (63, -1), (67, 1), (74, 1), (78, 0), (120, 0)],
        index,
    )
    lid = ease([(0, 0), (36, 0), (38, 1), (40, 0), (42, 1), (44, 0), (120, 0)], index)
    return Pose(
        look=(look * LOOK, 0),
        lid=lid,
        size=1 + ease(hold(23, 76, 0.22, 3), index),
        brows=ease(hold(22, 76, 55, 3), index),
    )


def _love(index: int) -> Pose:
    """Its eyes turn to beating hearts and its glow to pink."""
    lid = ease(
        [(0, 0), (8, 0), (11, 1), (14, 0), (96, 0), (99, 1), (102, 0), (120, 0)], index
    )
    beat = (index * HEART_BEATS / FRAMES) % 1
    swell = math.exp(-(((beat - 0.1) / 0.06) ** 2)) + 0.6 * math.exp(
        -(((beat - 0.34) / 0.07) ** 2)
    )
    hearts = 11 <= index < 99
    return Pose(
        lid=lid,
        shape="heart" if hearts else "open",
        size=1 + 0.12 * swell if hearts else 1,
        brows=ease(hold(14, 96, 20, 6), index),
        love=ease(hold(14, 96, 1, 6), index),
    )


BLINK = [(0, 0), (58, 0), (60, 1), (62, 0), (120, 0)]  # once, mid-loop


def _listening(index: int) -> Pose:
    """All ears: eyes a little wider and up at you, brows raised, a slow blink
    and two small nods."""
    nods = 0.0
    for start in (34, 82):
        if start <= index <= start + 10:
            nods = math.sin(math.pi * (index - start) / 10) * 18
    return Pose(
        look=(0, ease(hold(10, 110, -26, 8), index) + nods),
        lid=ease(BLINK, index),
        size=1 + ease(hold(10, 110, 0.14, 8), index),
        brows=ease(hold(10, 110, 40, 8), index),
    )


def _thinking(index: int) -> Pose:
    """Looks up to one side and then the other, half squinting with a brow
    raised, while three dots under its eyes light up in turn."""
    look = ease(
        [(0, 0), (10, 0), (18, 1), (52, 1), (62, -1), (96, -1), (106, 0), (120, 0)],
        index,
    )
    shown = ease(hold(16, 104, 1, 6), index)
    # the dots glow dimly and light up in turn, a round every 1.5 s
    turns = [
        ((1 + math.cos(2 * math.pi * (index / 30 - dot / 3))) / 2) ** 2
        for dot in range(len(DOT_LEFTS))
    ]
    dots = tuple(shown * (0.25 + 0.75 * turn) for turn in turns)
    return Pose(
        look=(look * LOOK, ease(hold(14, 102, -22, 8), index)),
        lid=ease(hold(14, 102, 0.3, 8), index),
        sceptic=ease(hold(18, 100, 34, 6), index),
        dots=dots,
    )


def _speaking(index: int) -> Pose:
    """Talks: its eyes squeeze and bob with the syllables, and its brows
    bounce."""
    talk = ease(hold(8, 110, 1, 6), index)
    syllables = (1 - math.cos(2 * math.pi * index * 9 / FRAMES)) / 2
    phrasing = 0.6 + 0.4 * math.sin(2 * math.pi * index * 2 / FRAMES)
    return Pose(
        look=(0, -talk * 10 * abs(math.sin(math.pi * index * 6 / FRAMES))),
        lid=talk * 0.55 * syllables * phrasing,
        brows=talk * (12 + 10 * math.sin(2 * math.pi * index * 3 / FRAMES)),
    )


def _asking(index: int) -> Pose:
    """Asks for a yes or no: brows up and pleading, a question mark over them,
    and its eyes going down to the buttons and back up to you."""
    look_y = ease(
        [
            (0, 0),
            (12, 0),
            (20, 40),
            (40, 40),
            (48, -10),
            (80, -10),
            (88, 40),
            (100, 40),
            (110, 0),
            (120, 0),
        ],
        index,
    )
    question = ease(hold(12, 106, 1, 6), index)
    return Pose(
        look=(0, look_y),
        lid=ease(BLINK, index),
        brows=ease(hold(10, 108, 30, 8), index),
        sceptic=ease(hold(10, 108, -34, 8), index),
        question=question,
    )


def _offline(index: int) -> Pose:
    """Can't reach home: its light flickers and fades, it looks around for
    home, and its eyes droop."""
    gone = ease(hold(12, 104, 1, 10), index)
    flicker = 0.0
    for start in (26, 31, 72):
        if start <= index <= start + 3:
            flicker = math.sin(math.pi * (index - start) / 3)
    look = ease(
        [(0, 0), (36, 0), (42, -1), (52, -1), (60, 1), (70, 1), (78, 0), (120, 0)],
        index,
    )
    return Pose(
        look=(look * LOOK, gone * 18),
        lid=gone * 0.4,
        brows=gone * -10,
        sceptic=gone * -40,
        brightness=(1 - 0.45 * gone) * (1 - 0.6 * flicker),
    )


MOODS: dict[str, Callable[[int], Pose]] = {
    "idle": _idle,
    "happy": _happy,
    "sleepy": _sleepy,
    "surprised": _surprised,
    "love": _love,
    "listening": _listening,
    "thinking": _thinking,
    "speaking": _speaking,
    "asking": _asking,
    "offline": _offline,
}


def glass(size: int) -> Image.Image:
    """The glass alone, as `draw` puts the face on it: what a frame is where
    nothing is drawn. The site moves what's drawn over it to look at the
    pointer."""
    return _glass(size).reduce(SUPERSAMPLE)


# Where the brows end and the eyes begin, in units down the face: the site
# moves the brows half as far as the eyes, as `look` does.
BROWS_END = max(y for line in (LEFT_BROW, RIGHT_BROW) for _, y in line) + BROW_WIDTH / 2
EYES_START = tokens.EYE_TOP


def draw(size: int, pose: Pose, glow: float, round_screen: bool = False) -> Image.Image:
    """The face on its glass, filling a square screen of `size` pixels a side,
    or a round screen of that diameter, with its extras further in (ROUND),
    clear of the round edge."""
    canvas = _glass(size).copy()
    _features(canvas, size, pose, glow, ROUND if round_screen else SQUARE)
    return canvas.reduce(SUPERSAMPLE)


def _features(
    canvas: Image.Image,
    size: int,
    pose: Pose,
    glow: float,
    layout: Layout,
) -> None:
    """The eyes, brows and the rest on a face `size` pixels a side, drawn on
    `canvas`, SUPERSAMPLE times larger, its extras where `layout` says."""
    scale = size * SUPERSAMPLE / UNITS  # pixels of the large canvas per unit
    look_x, look_y = pose.look
    look_y -= pose.hop

    eyes = _mask(size)
    eye_draw = ImageDraw.Draw(eyes)
    squash = 1 - (1 - SHUT_HEIGHT) * pose.lid
    for (left, top, right, bottom), digits in zip(EYES, pose.digits):
        center_x = (left + right) / 2 + look_x
        if pose.shape == "open":
            width = (right - left) * pose.size
            height = (bottom - top) * pose.size
            top = (top + bottom - height) / 2
            shut = height * squash
            top += (height - shut) * LID_LINE + look_y
            left = center_x - width / 2
            radius = min(EYE_RADIUS * pose.size, shut / 2)
            box = [v * scale for v in (left, top, left + width, top + shut)]
            eye_draw.rounded_rectangle(box, radius * scale, fill=255)
        elif pose.shape == "digits":
            glyph = _join([DIGIT_GLYPHS[digit] for digit in digits], DIGIT_GAP)
            pixel_x = round(center_x / PIXEL - len(glyph[0]) / 2)
            _glyph(eye_draw, glyph, (pixel_x, DIGITS_TOP), scale, squash)
        elif pose.shape == "happy":
            _arc(eye_draw, (center_x, SHUT_Y + look_y), ARC_HEIGHT * squash, scale)
        else:
            center_y = SHUT_Y + (HEART_Y - SHUT_Y) * (1 - pose.lid) + look_y
            _heart(eye_draw, (center_x, center_y), pose.size, squash, scale)
    glow_color = mix(EYE_GLOW_COLOR, LOVE_GLOW_COLOR, pose.love)
    strength = EYE_GLOW_DIMMEST + (EYE_GLOW_BRIGHTEST - EYE_GLOW_DIMMEST) * glow
    strength *= pose.brightness
    _blend(canvas, glow_color, _blur(eyes, EYE_GLOW_BLUR * scale), strength)
    paint = _heart_paint(size) if pose.shape == "heart" else _eye_paint(size)
    _blend(canvas, paint, eyes, pose.brightness)
    if pose.shape == "digits" and pose.colon > 0:
        colon = _mask(size)
        _glyph(ImageDraw.Draw(colon), COLON, (COLON_LEFT, DIGITS_TOP), scale, squash)
        _blend(canvas, paint, colon, pose.colon * pose.brightness)

    # the brows follow the eyes a little and dip as they shut
    follow = (look_x / 2, look_y + pose.lid * BROW_WIDTH / 2)
    (lx0, ly0), (lx1, ly1) = LEFT_BROW
    (rx0, ry0), (rx1, ry1) = RIGHT_BROW
    up, sceptic = pose.brows, pose.sceptic
    left_line = ((lx0, ly0 - up), (lx1, ly1 - up))
    right_line = ((rx0, ry0 - up - sceptic / 3), (rx1, ry1 - up - sceptic))
    brows = [
        (left_line, LEFT_BROW, LEFT_BROW_COLORS, LEFT_BROW_GLOW),
        (right_line, RIGHT_BROW, RIGHT_BROW_COLORS, RIGHT_BROW_GLOW),
    ]
    for line, gradient, stops, brow_glow in brows:
        mask = _mask(size)
        start, end = [(x + follow[0], y + follow[1]) for x, y in line]
        _stroke(ImageDraw.Draw(mask), start, end, BROW_WIDTH, scale)
        _blend(
            canvas, brow_glow, _blur(mask, BROW_GLOW_BLUR * scale), BROW_GLOW_OPACITY
        )
        _blend(canvas, _brow_paint(size, gradient, tuple(stops)), mask)

    if pose.question > 0:
        mask = _mask(size)
        _glyph(ImageDraw.Draw(mask), QUESTION_GLYPH, layout.question, scale)
        _blend(canvas, QUESTION_COLOR, mask, pose.question)

    for risen in pose.zs:
        mask = _mask(size)
        _z(ImageDraw.Draw(mask), risen, layout.z_path, scale)
        _blend(canvas, Z_COLOR, mask, math.sin(math.pi * risen))

    for left, lit in zip(DOT_LEFTS, pose.dots):
        if lit > 0:
            mask = _mask(size)
            _glyph(ImageDraw.Draw(mask), DOT_GLYPH, (left, layout.dots_top), scale)
            _blend(canvas, _eye_paint(size), mask, lit * pose.brightness)


def _arc(draw: ImageDraw.ImageDraw, base: Point, height: float, scale: float) -> None:
    """A happy eye: an arc over `base`, with round ends."""
    x, y = base
    half = ARC_WIDTH / 2
    pad = ARC_STROKE / 2
    box = (x - half - pad, y - height - pad, x + half + pad, y + height + pad)
    draw.arc(
        [v * scale for v in box], 180, 360, fill=255, width=round(ARC_STROKE * scale)
    )
    for end_x in (x - half, x + half):
        _dot(draw, (end_x, y), pad, scale)


def _heart(
    draw: ImageDraw.ImageDraw, center: Point, size: float, squash: float, scale: float
) -> None:
    """A heart eye, `squash` as tall as it is when open."""
    x, y = center
    unit = HEART_WIDTH * size / 32  # the curve is 32 wide
    points = []
    for step in range(48):
        t = 2 * math.pi * step / 48
        curve_x = 16 * math.sin(t) ** 3
        curve_y = (
            13 * math.cos(t)
            - 5 * math.cos(2 * t)
            - 2 * math.cos(3 * t)
            - math.cos(4 * t)
        )
        # the curve spans y from -17 to 12, so it is centered at -2.5
        points.append(
            (
                (x + curve_x * unit) * scale,
                (y - (curve_y + 2.5) * unit * squash) * scale,
            )
        )
    draw.polygon(points, fill=255)


def _z(
    draw: ImageDraw.ImageDraw,
    risen: float,
    path: tuple[tuple[int, int], tuple[int, int]],
    scale: float,
) -> None:
    """A Z on its way along `path`, from its start to its end, on whole pixels."""
    (x0, y0), (x1, y1) = path
    corner = (round(x0 + (x1 - x0) * risen), round(y0 + (y1 - y0) * risen))
    _glyph(draw, Z_GLYPH, corner, scale)


def _join(glyphs: list[list[str]], gap: int) -> list[str]:
    """Glyphs side by side, `gap` pixels apart."""
    return [("." * gap).join(rows) for rows in zip(*glyphs)]


def _glyph(
    draw: ImageDraw.ImageDraw,
    rows: list[str],
    corner: tuple[int, int],
    scale: float,
    squash: float = 1,
) -> None:
    """A glyph on whole cells of the grid from its top left corner, `squash`
    as tall about its middle."""
    left, top = corner
    middle = top + len(rows) / 2
    for dy, row in enumerate(rows):
        y0 = (middle + (top + dy - middle) * squash) * PIXEL * scale
        # at least a row of the large canvas, as PIL draws no less
        y1 = max(y0, y0 + squash * PIXEL * scale - 1)
        for dx, lit in enumerate(row):
            if lit == "#":
                x = (left + dx) * PIXEL * scale
                draw.rectangle((x, y0, x + PIXEL * scale - 1, y1), fill=255)


@cache
def _glass(size: int) -> Image.Image:
    """The violet glass behind the face, its gloss and sweep, which do not move."""
    scale = size * SUPERSAMPLE / UNITS
    canvas = Image.new("RGB", (size * SUPERSAMPLE,) * 2, GLASS_FILL)

    gloss = _mask(size)
    gloss_outline = [(0, 0), tokens.GLOSS_START] + _curve_points(
        tokens.GLOSS_START, [tokens.GLOSS_CURVE]
    )
    ImageDraw.Draw(gloss).polygon(
        [(x * scale, y * scale) for x, y in gloss_outline], 255
    )
    # gradients set across the bounding box of their shape, as the design's are
    paint = _paint(size, _along_box(_box(gloss_outline), *tokens.GLOSS_ALONG), GLOSS)
    _blend(canvas, paint, gloss)

    sweep = _mask(size)
    sweep_outline = (
        [tokens.SWEEP_START]
        + _curve_points(tokens.SWEEP_START, [tokens.SWEEP_CURVE])
        + [(900, 900)]
    )
    ImageDraw.Draw(sweep).polygon(
        [(x * scale, y * scale) for x, y in sweep_outline], 255
    )
    paint = _paint(size, _along_box(_box(sweep_outline), *tokens.SWEEP_ALONG), SWEEP)
    _blend(canvas, paint, sweep)
    return canvas


@cache
def _eye_paint(size: int) -> Image.Image:
    _, top, _, bottom = EYES[0]
    return _paint(size, _along((0, top), (0, bottom)), EYE)


@cache
def _heart_paint(size: int) -> Image.Image:
    top, bottom = HEART_Y - HEART_WIDTH / 2, HEART_Y + HEART_WIDTH / 2
    return _paint(size, _along((0, top), (0, bottom)), HEART)


@cache
def _brow_paint(
    size: int, gradient: tuple[Point, Point], stops: tuple[Stop, ...]
) -> Image.Image:
    return _paint(size, _along(*gradient), list(stops))


def _mask(size: int) -> Image.Image:
    return Image.new("L", (size * SUPERSAMPLE,) * 2)


def _blur(mask: Image.Image, radius: float) -> Image.Image:
    return mask.filter(ImageFilter.GaussianBlur(radius))


def _blend(
    canvas: Image.Image,
    paint: RGB | Image.Image,
    mask: Image.Image,
    opacity: float = 1,
) -> None:
    """Paint the canvas where the mask is, with a color or an RGBA picture whose
    own alpha counts too."""
    if isinstance(paint, Image.Image):
        mask = ImageChops.multiply(mask, paint.getchannel("A"))
        paint = paint.convert("RGB")
    if opacity < 1:
        mask = mask.point(lambda v: round(v * opacity))
    canvas.paste(paint, (0, 0), mask)


def _stroke(
    draw: ImageDraw.ImageDraw, start: Point, end: Point, width: float, scale: float
) -> None:
    """A line with round ends."""
    (x0, y0), (x1, y1) = [(x * scale, y * scale) for x, y in (start, end)]
    draw.line((x0, y0, x1, y1), fill=255, width=round(width * scale))
    for point in (start, end):
        _dot(draw, point, width / 2, scale)


def _dot(draw: ImageDraw.ImageDraw, center: Point, radius: float, scale: float) -> None:
    x, y, r = center[0] * scale, center[1] * scale, radius * scale
    draw.ellipse((x - r, y - r, x + r, y + r), fill=255)


def _curve_points(
    start: Point, curves: list[tuple[Point, Point, Point]], steps: int = 12
) -> list[Point]:
    """Points along cubic Bézier curves that follow on from each other."""
    points = []
    for c1, c2, end in curves:
        for step in range(1, steps + 1):
            t = step / steps
            u = 1 - t
            points.append(
                tuple(
                    u**3 * a + 3 * u * u * t * b + 3 * u * t * t * c + t**3 * d
                    for a, b, c, d in zip(start, c1, c2, end)
                )
            )
        start = end
    return points


def _box(points: list[Point]) -> tuple[float, float, float, float]:
    xs, ys = [x for x, _ in points], [y for _, y in points]
    return min(xs), min(ys), max(xs), max(ys)


def _along_box(
    box: tuple[float, float, float, float], start: Point, end: Point
) -> Callable[[float, float], float]:
    """`_along` for start and end given as shares of a box."""
    left, top, right, bottom = box
    along = _along(start, end)
    return lambda x, y: along((x - left) / (right - left), (y - top) / (bottom - top))


def _along(start: Point, end: Point) -> Callable[[float, float], float]:
    """How far a point is along a linear gradient from start to end, 0 to 1."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = dx * dx + dy * dy
    return lambda x, y: ((x - start[0]) * dx + (y - start[1]) * dy) / length


def _paint(
    size: int, along: Callable[[float, float], float], stops: list[Stop]
) -> Image.Image:
    """An RGBA picture of the canvas's size, colored by the gradient's stops."""
    pixels = size * SUPERSAMPLE
    unit = UNITS / pixels
    data = []
    for py in range(pixels):
        for px in range(pixels):
            t = min(max(along((px + 0.5) * unit, (py + 0.5) * unit), 0.0), 1.0)
            for (o0, c0, a0), (o1, c1, a1) in pairwise(stops):
                if t <= o1:
                    share = (t - o0) / (o1 - o0)
                    data.append(
                        (*mix(c0, c1, share), round(255 * (a0 + (a1 - a0) * share)))
                    )
                    break
    image = Image.new("RGBA", (pixels, pixels))
    image.putdata(data)
    return image
