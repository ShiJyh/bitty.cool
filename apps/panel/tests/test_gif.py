from pathlib import Path

import pytest
from PIL import Image

from bitty_panel.render import MAX_FRAMES
from bitty_panel.scenes import all_scenes, describe, gif


def save_gif(path: Path, size: tuple[int, int], durations: list[int]) -> Path:
    frames = [
        Image.new("RGB", size, (index % 256, 80, 160))
        for index in range(len(durations))
    ]
    frames[0].save(
        path, save_all=True, append_images=frames[1:], duration=durations, loop=0
    )
    return path


def test_long_gif_is_thinned_but_takes_as_long(tmp_path: Path) -> None:
    durations = [40] * 300
    animation = gif.render(
        32, str(save_gif(tmp_path / "long.gif", (64, 64), durations))
    )

    assert len(animation.frames) == MAX_FRAMES
    assert sum(animation.frame_ms) == sum(durations)


def test_frames_keep_their_own_durations(tmp_path: Path) -> None:
    animation = gif.render(
        32, str(save_gif(tmp_path / "a.gif", (32, 32), [100, 500, 100]))
    )

    assert animation.frame_ms == [100, 500, 100]


def test_wide_gif_is_fitted_and_centered_on_black(tmp_path: Path) -> None:
    animation = gif.render(
        32, str(save_gif(tmp_path / "wide.gif", (64, 32), [100, 100]))
    )
    frame = animation.frames[0]

    assert frame.size == (32, 32)
    assert frame.getpixel((16, 0)) == (0, 0, 0)  # above the picture
    assert frame.getpixel((16, 16)) != (0, 0, 0)


def test_transparent_parts_are_black(tmp_path: Path) -> None:
    path = tmp_path / "clear.png"
    Image.new("RGBA", (32, 32), (255, 0, 0, 0)).save(path)

    assert gif.render(32, str(path)).frames[0].getpixel((5, 5)) == (0, 0, 0)


@pytest.mark.parametrize("name", ["missing.gif", "notes.txt"])
def test_bad_file_is_a_value_error(tmp_path: Path, name: str) -> None:
    (tmp_path / "notes.txt").write_text("not a picture")
    with pytest.raises(ValueError):
        gif.render(32, str(tmp_path / name))


def test_gifs_in_the_folder_are_scenes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BITTY_PANEL_GIFS", str(tmp_path))
    save_gif(tmp_path / "nyan.gif", (32, 32), [100, 100])
    save_gif(tmp_path / "bitty.gif", (32, 32), [100, 100])  # the built-in bitty wins
    (tmp_path / "notes.txt").write_text("not a gif")

    scenes = all_scenes()

    assert "nyan" in scenes and "notes" not in scenes
    assert describe(scenes["bitty"])[0].startswith("Bitty")
    assert describe(scenes["nyan"])[1] == {}  # nothing to set
    assert len(scenes["nyan"](32).frames) == 2


def test_cut_off_gif_fails_with_a_value_error_or_not_at_all(tmp_path: Path) -> None:
    whole = save_gif(tmp_path / "whole.gif", (32, 32), [100] * 20).read_bytes()
    cut = tmp_path / "cut.gif"
    # cut at many points: the header, a frame's palette, its image data
    for length in range(20, len(whole) - 1, max(1, len(whole) // 40)):
        cut.write_bytes(whole[:length])
        try:
            gif.render(32, str(cut))
        except ValueError:
            pass


def test_path_may_start_with_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    save_gif(tmp_path / "a.gif", (32, 32), [100, 100])

    assert len(gif.render(32, "~/a.gif").frames) == 2
