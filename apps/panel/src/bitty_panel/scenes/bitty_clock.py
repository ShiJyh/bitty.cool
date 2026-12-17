"""Bitty tells the time: it looks around, then its eyes turn into the hours and
minutes for a few seconds, 12-hour. It is sleepy at night and surprised on the
hour."""

from datetime import datetime
from typing import Annotated

from bitty_face import clock

from bitty_panel.render import Animation


def render(
    size: int,
    at: Annotated[str, "a time to show instead of now, like 2026-11-18T14:05"] = "",
) -> Animation:
    now = datetime.fromisoformat(at) if at else datetime.now()
    return Animation(*clock.frames(size, now))
