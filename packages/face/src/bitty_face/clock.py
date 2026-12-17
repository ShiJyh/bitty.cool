"""Bitty tells the time: it looks around, then its eyes turn into the hours and
minutes for a few seconds, 12-hour. It is sleepy at night and surprised on the
hour."""

import math
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from typing import Literal

from PIL import Image

from bitty_face.face import FRAME_MS, GRID, LOOK, Z_FRAMES, Pose, draw, ease, hold

# The loop, in frames of FRAME_MS: bitty's face, its eyes shutting by
# EYES_SHUT and opening as digits by DIGITS_OPEN, which then stay for DIGITS_MS
# while the colon blinks, shut by DIGITS_SHUT and open as eyes again by
# EYES_OPEN, and the face settles back to how the loop began.
FACE_FRAMES = 80
EYES_SHUT = 52
DIGITS_OPEN = 56
DIGITS_SHUT = 60
EYES_OPEN = 64
SHUTTING = [
    (0, 0),
    (EYES_SHUT - 4, 0),
    (EYES_SHUT, 1),
    (DIGITS_OPEN, 0),
    (DIGITS_SHUT, 1),
    (EYES_OPEN, 0),
    (FACE_FRAMES, 0),
]
DIGITS_MS = 6000
COLON_MS = 500  # on, then off

NIGHT_FROM, NIGHT_UNTIL = 23, 7  # hours bitty is sleepy
NIGHT_BRIGHTNESS = 0.55

type Face = Literal["idle", "sleepy", "surprised"]


def face_at(now: datetime) -> Face:
    if now.hour >= NIGHT_FROM or now.hour < NIGHT_UNTIL:
        return "sleepy"
    return "surprised" if now.minute == 0 else "idle"


def digits_at(now: datetime) -> tuple[str, str]:
    return now.strftime("%I"), now.strftime("%M")


def shows_digits(index: int) -> bool:
    return EYES_SHUT <= index <= DIGITS_SHUT


def pose(face: Face, index: int, digits: tuple[str, str], colon: float = 1) -> Pose:
    """The face at a frame of the loop, with `digits` in its eyes while they show."""
    pose = FACES[face](index)
    shut = ease(SHUTTING, index)
    if shows_digits(index):
        return replace(pose, shape="digits", lid=shut, digits=digits, colon=colon)
    return replace(pose, lid=pose.lid + (1 - pose.lid) * shut)


def glow(index: int) -> float:
    """The eye glow at a frame of the loop."""
    return (1 + math.cos(2 * math.pi * index / FACE_FRAMES)) / 2


def frames(
    size: int, now: datetime, round_screen: bool = False
) -> tuple[list[Image.Image], list[int]]:
    """The loop at `now`, as frames and how long each lasts, for a square or a
    round screen (see `draw`)."""
    if size < GRID:
        raise ValueError(
            f"bitty's clock needs at least {GRID}x{GRID} for its digits, not {size}x{size}"
        )
    face, digits = face_at(now), digits_at(now)
    images, durations = [], []
    for index in range(FACE_FRAMES):
        images.append(draw(size, pose(face, index, digits), glow(index), round_screen))
        durations.append(FRAME_MS)

        if index == DIGITS_OPEN:
            # the time, still but for the colon
            for beat in range(DIGITS_MS // COLON_MS):
                lit = pose(face, index, digits, colon=1.0 if beat % 2 == 0 else 0.0)
                images.append(draw(size, lit, glow(index), round_screen))
                durations.append(COLON_MS)
    return images, durations


def _idle(index: int) -> Pose:
    """Looks left, then right with a raised brow."""
    look = ease(
        [(0, 0), (6, 0), (10, -1), (20, -1), (26, 1), (40, 1), (46, 0), (80, 0)],
        index,
    )
    return Pose(
        look=(look * LOOK, 0),
        sceptic=ease(hold(30, 40, 34, 4, FACE_FRAMES), index),
    )


def _sleepy(index: int) -> Pose:
    """Drowsy and dim, with Zs rising."""
    zs = tuple(
        (index - start) / Z_FRAMES
        for start in (4, 26)
        if start <= index <= start + Z_FRAMES
    )
    return Pose(
        look=(0, 15),
        lid=0.55,
        brows=-10,
        sceptic=-40,
        zs=zs,
        brightness=NIGHT_BRIGHTNESS,
    )


def _surprised(index: int) -> Pose:
    """Goes wide-eyed, and keeps its brows up while it shows the time."""
    return Pose(
        size=1 + ease(hold(8, 44, 0.22, 3, FACE_FRAMES), index),
        brows=ease(hold(7, 70, 55, 3, FACE_FRAMES), index),
    )


FACES: dict[str, Callable[[int], Pose]] = {
    "idle": _idle,
    "sleepy": _sleepy,
    "surprised": _surprised,
}
