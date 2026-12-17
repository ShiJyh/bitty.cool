from dataclasses import dataclass
from pathlib import Path

from PIL import Image

# The most frames the displays play in a loop; the iDotMatrix stops at 128.
MAX_FRAMES = 128


@dataclass(frozen=True)
class Animation:
    """What a scene draws: one frame for a still picture, or several that loop."""

    frames: list[Image.Image]
    frame_ms: int | list[int] = 100  # for every frame, or one for each

    def __post_init__(self) -> None:
        if not self.frames:
            raise ValueError("an animation needs at least one frame")
        if isinstance(self.frame_ms, list) and len(self.frame_ms) != len(self.frames):
            raise ValueError(
                f"{len(self.frame_ms)} durations for {len(self.frames)} frames"
            )
        sizes = {frame.size for frame in self.frames}
        if len(sizes) != 1:
            raise ValueError(f"all frames must have the same size, got {sorted(sizes)}")

    @property
    def size(self) -> tuple[int, int]:
        return self.frames[0].size

    def save_gif(self, path: Path, zoom: int = 1) -> None:
        """Save as a looping GIF, enlarged by `zoom` with hard pixel edges."""
        frames = self.frames
        if zoom != 1:
            width, height = self.size
            frames = [
                frame.resize((width * zoom, height * zoom), Image.Resampling.NEAREST)
                for frame in frames
            ]
        frames[0].save(
            path,
            save_all=True,
            append_images=frames[1:],
            duration=self.frame_ms,
            loop=0,
        )
