import math
from functools import cache
from pathlib import Path

import idotmatrix
from bitty_face.color import RGB
from PIL import Image, ImageDraw, ImageFont

# Pixel fonts that come with idotmatrix. They are only crisp at some sizes,
# e.g. PixelOperator8 at 8, where it is 7 pixels high.
FONTS_DIR = Path(idotmatrix.__file__).parent / "fonts"


@cache
def _font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS_DIR / name), size)


def text_mask(
    text: str, font: str = "16-PixelOperator8.ttf", size: int = 8
) -> Image.Image:
    """The text as a 1-bit mask, cropped to the pixels it covers."""
    loaded = _font(font, size)
    _, _, right, bottom = loaded.getbbox(text)
    mask = Image.new("1", (right + 4, bottom + 4))
    draw = ImageDraw.Draw(mask)
    draw.fontmode = "1"  # no smoothing, the fonts are made of whole pixels
    draw.text((0, 0), text, font=loaded, fill=1)
    return mask.crop(mask.getbbox())


def paste_scrolling(
    frames: list[Image.Image], mask: Image.Image, color: RGB, y: int, gap: int
) -> None:
    """Scroll `mask` from right to left through the frames, in a loop without a jump.

    It moves a whole number of pixels per frame, and the next pass follows at
    least `gap` pixels behind.
    """
    width = frames[0].width
    step = math.ceil((mask.width + gap) / len(frames))
    period = len(frames) * step
    fill = Image.new("RGB", mask.size, color)
    for index, frame in enumerate(frames):
        x = width - index * step
        # the pass before may still be on screen when this one comes in
        for pass_x in (x, x - period):
            frame.paste(fill, (pass_x, y), mask)
