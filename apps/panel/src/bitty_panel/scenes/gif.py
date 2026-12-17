"""A GIF (or any picture) from a file, fitted to the display."""

from pathlib import Path
from typing import Annotated

from PIL import Image, ImageSequence, UnidentifiedImageError

from bitty_panel.render import MAX_FRAMES, Animation

# Browsers show frames that claim less than this for 100 ms, and GIFs are made
# to look right there.
MIN_FRAME_MS = 20
DEFAULT_FRAME_MS = 100


def render(size: int, path: Annotated[str, "a GIF or picture file"]) -> Animation:
    frames, durations = [], []
    try:
        # the shell leaves ~ alone in --set path=~/..., so it is expanded here
        with Image.open(Path(path).expanduser()) as image:
            for frame in ImageSequence.Iterator(image):
                duration = frame.info.get("duration") or 0
                durations.append(
                    duration if duration >= MIN_FRAME_MS else DEFAULT_FRAME_MS
                )
                frames.append(_fit(frame.convert("RGBA"), size))
    except FileNotFoundError:
        raise ValueError(f"no file {path}") from None
    except UnidentifiedImageError:
        raise ValueError(f"not a picture: {path}") from None
    # a damaged or cut off file fails while its frames are read, in several ways
    except (OSError, IndexError, SyntaxError) as error:
        raise ValueError(f"could not read {path}: {error}") from None

    if len(frames) > MAX_FRAMES:
        frames, durations = _thin(frames, durations, MAX_FRAMES)
    return Animation(frames, durations)


def _fit(frame: Image.Image, size: int) -> Image.Image:
    """The frame scaled to fit the display, centered on black."""
    width, height = frame.size
    scale = min(size / width, size / height)
    new_size = (max(1, round(width * scale)), max(1, round(height * scale)))
    # pixel art scaled by a whole factor keeps its hard edges; anything else,
    # like a photo, is smoothed
    whole = all(
        max(old, new) % min(old, new) == 0 for old, new in zip(frame.size, new_size)
    )
    resample = Image.Resampling.NEAREST if whole else Image.Resampling.LANCZOS
    resized = frame.resize(new_size, resample)

    canvas = Image.new("RGB", (size, size))
    offset = ((size - new_size[0]) // 2, (size - new_size[1]) // 2)
    canvas.paste(resized, offset, resized)  # transparent parts stay black
    return canvas


def _thin(
    frames: list[Image.Image], durations: list[int], count: int
) -> tuple[list[Image.Image], list[int]]:
    """Every so many frames, each kept one lasting as long as those it stands for,
    so the animation takes as long as before."""
    kept, kept_durations = [], []
    for index in range(count):
        start = index * len(frames) // count
        end = (index + 1) * len(frames) // count
        kept.append(frames[start])
        kept_durations.append(sum(durations[start:end]))
    return kept, kept_durations
