import sys
from pathlib import Path

import pytest
from PIL import Image

from bitty_panel import cli


def run(monkeypatch: pytest.MonkeyPatch, *args: str) -> None:
    monkeypatch.setattr(sys, "argv", ["bitty-panel", *args])
    cli.main()


@pytest.mark.parametrize("link", ["symlink_to", "hardlink_to"])
def test_preview_wont_replace_the_gif_a_library_scene_links_to(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, link: str
) -> None:
    library, downloads = tmp_path / "gifs", tmp_path / "downloads"
    library.mkdir()
    downloads.mkdir()
    original = downloads / "nyan.gif"
    Image.new("RGB", (32, 32), (255, 0, 0)).save(original)
    getattr(library / "nyan.gif", link)(original)
    monkeypatch.setenv("BITTY_PANEL_GIFS", str(library))
    before = original.read_bytes()

    with pytest.raises(SystemExit):
        run(monkeypatch, "preview", "nyan", "--out", str(original))

    assert original.read_bytes() == before


def test_push_refuses_a_size_no_panel_has_before_drawing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def draw(*_: object, **__: object) -> None:
        raise AssertionError("drawn")

    monkeypatch.setitem(cli.SCENES, "bitty", draw)
    with pytest.raises(SystemExit) as exit:
        run(monkeypatch, "push", "bitty", "--size", "128")

    assert exit.value.code == 2
