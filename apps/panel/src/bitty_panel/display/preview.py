from pathlib import Path

from bitty_panel.render import Animation


class PreviewDisplay:
    """Writes what would be shown to an enlarged GIF, to look at without the panel."""

    def __init__(self, size: int, path: Path, zoom: int = 12) -> None:
        self._size = size
        self.path = path
        self.zoom = zoom

    @property
    def size(self) -> int:
        return self._size

    async def show(self, animation: Animation) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        animation.save_gif(self.path, zoom=self.zoom)

    async def close(self) -> None:
        pass
