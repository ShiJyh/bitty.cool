"""Bitty's face, her neon eyes and brows, in one of its moods: idle, happy,
sleepy, surprised or in love, or listening, thinking, speaking, asking or
offline as on the watch."""

from typing import Annotated

from bitty_face.face import FRAME_MS, Mood, mood_frames

from bitty_panel.render import Animation


def render(size: int, mood: Annotated[Mood, "how bitty feels"] = "idle") -> Animation:
    return Animation(mood_frames(size, mood), FRAME_MS)
