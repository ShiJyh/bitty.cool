import logging
import math
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from bleak.exc import BleakError
from idotmatrix import IDotMatrixClient, ScreenSize
from idotmatrix.connection_manager import CommandRejectedError, UploadError
from idotmatrix.util.image_utils import palettize_together

from bitty_panel.render import MAX_FRAMES, Animation

log = logging.getLogger(__name__)

# what the panels come in, pixels a side
SIZES = sorted(width for width, _ in (size.value for size in ScreenSize))

# The items the panel keeps (see `IDotMatrixDisplay.keep`).
SLOTS = 12
COLORS = 64  # of a GIF sent to the panel: fewer upload faster


class IDotMatrixDisplay:
    """An iDotMatrix panel over Bluetooth.

    A still picture is sent as one image, which is quick. An animation is
    uploaded as a GIF that the device then loops by itself; that takes a few
    seconds, so it should only happen when what is shown changes.

    The panel also keeps up to 12 items of its own, which the iDotMatrix app
    stores, plays them in turn, and goes back to them when it is switched on.
    """

    def __init__(
        self, size: int, address: str | None = None, brightness: int = 100
    ) -> None:
        """`address` is the Bluetooth MAC; without it the first device found is used."""
        self._size = size
        self._brightness = brightness
        self._client = IDotMatrixClient(
            screen_size=ScreenSize((size, size)),
            mac_address=address,
            # its handlers would only disconnect on Ctrl-C, not stop the command
            install_signal_handlers=False,
        )
        self._connected = False

    @property
    def size(self) -> int:
        return self._size

    async def show(self, animation: Animation) -> None:
        """Raises ConnectionError if the panel can't be reached or the transfer fails."""
        self._check(animation)
        async with self._connection():
            if len(animation.frames) == 1:
                pixels = list(animation.frames[0].convert("RGB").getdata())
                await self._client.image.show_image_pixeldata(pixels)
                return
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "animation.gif"
                animation.save_gif(path)
                await self._client.gif.upload_gif_file(
                    path,
                    colors=COLORS,
                    shared_palette=True,
                    progress=lambda sent, total: log.debug(
                        "uploaded %d/%d", sent, total
                    ),
                )

    async def keep(self, animations: list[Animation]) -> None:
        """Store the animations in place of every item the panel keeps, so it
        plays them in turn from now on, also after it is switched on. Each is
        on screen for as long as the longest takes, in whole seconds.

        Raises ConnectionError if the panel can't be reached or the transfer fails.
        """
        if not 1 <= len(animations) <= SLOTS:
            raise ValueError(
                f"the panel keeps 1 to {SLOTS} items, not {len(animations)}"
            )
        for animation in animations:
            self._check(animation)
        seconds = max(
            math.ceil(_length_ms(animation) / 1000) for animation in animations
        )
        animations = _common_colors(animations)
        async with self._connection():
            with tempfile.TemporaryDirectory() as directory:
                paths = []
                for index, animation in enumerate(animations):
                    paths.append(Path(directory) / f"{index}.gif")
                    animation.save_gif(paths[-1])
                # in this order, from the first slot
                await self._client.materials.store(
                    paths,
                    display_time=seconds,
                    keep_order=True,
                    clear_unused=False,
                    colors=COLORS,
                    shared_palette=True,
                )
            # only once they are all stored, so a dropped connection does not
            # leave the panel with nothing
            if len(paths) < SLOTS:
                await self._client.materials.clear(range(len(paths), SLOTS))

    async def close(self) -> None:
        if self._connected:
            await self._client.disconnect()
            self._connected = False

    def _check(self, animation: Animation) -> None:
        if animation.size != (self._size, self._size):
            raise ValueError(
                f"animation is {animation.size}, the display is {self._size}x{self._size}"
            )
        if len(animation.frames) > MAX_FRAMES:
            raise ValueError(
                f"animation has {len(animation.frames)} frames, the device plays at most {MAX_FRAMES}"
            )

    @asynccontextmanager
    async def _connection(self) -> AsyncIterator[None]:
        """Connected to the panel, with the ways the library and Bluetooth fail
        turned into ConnectionError; "no device found" is an AssertionError there."""
        try:
            if not self._connected:
                await self._client.connect()
                self._connected = True
                try:
                    await self._client.set_brightness(self._brightness)
                except BaseException:
                    # connect afresh next time, which sets the brightness again
                    await self.close()
                    raise
            yield
        except (
            BleakError,
            TimeoutError,
            OSError,
            UploadError,
            CommandRejectedError,
            AssertionError,
        ) as error:
            raise ConnectionError(str(error) or type(error).__name__) from error


def _length_ms(animation: Animation) -> int:
    if isinstance(animation.frame_ms, list):
        return sum(animation.frame_ms)
    return animation.frame_ms * len(animation.frames)


def _common_colors(animations: list[Animation]) -> list[Animation]:
    """The animations in COLORS colors they share. Each GIF gets a palette of
    its own on the way to the panel, so a face that ends one item and starts
    the next would change color a little in between otherwise."""
    frames = palettize_together(
        [frame for animation in animations for frame in animation.frames], COLORS
    )
    shared = []
    for animation in animations:
        count = len(animation.frames)
        ours, frames = frames[:count], frames[count:]
        shared.append(
            Animation([frame.convert("RGB") for frame in ours], animation.frame_ms)
        )
    return shared
