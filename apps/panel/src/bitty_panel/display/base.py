from typing import Protocol

from bitty_panel.render import Animation


class Display(Protocol):
    """Something that shows animations: a real panel, a bridge to one, or a file."""

    @property
    def size(self) -> int:
        """Width and height in pixels; the displays are square."""
        ...

    async def show(self, animation: Animation) -> None:
        """Replace what is on screen with this animation.

        Raises ConnectionError if the display can't be reached.
        """
        ...

    async def close(self) -> None:
        """Let go of the connection, if there is one."""
        ...
