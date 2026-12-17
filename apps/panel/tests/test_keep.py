import io
from pathlib import Path

import pytest
from idotmatrix.modules.gif import GifModule
from idotmatrix.screensize import ScreenSize
from idotmatrix.util.image_utils import ResizeMode
from PIL import Image

from bitty_panel import cli
from bitty_panel.display import idotmatrix
from bitty_panel.render import Animation
from bitty_panel.scenes import SCENES, describe

BITTY = describe(SCENES["bitty"])[1]
GIF = describe(SCENES["gif"])[1]


def test_keep_draws_one_item_for_each_listed_choice() -> None:
    variants = cli._variants(BITTY, {"mood": "idle,happy,idle"}, several=True)

    assert variants == [{"mood": "idle"}, {"mood": "happy"}, {"mood": "idle"}]


def test_text_with_commas_stays_one_value() -> None:
    data = {"path": "cats, dogs and birds.gif"}

    assert cli._variants(GIF, data, several=True) == [data]


def test_a_list_needs_keep() -> None:
    with pytest.raises(ValueError, match="only with --keep"):
        cli._variants(BITTY, {"mood": "idle,happy"}, several=False)


def test_the_display_keeps_twelve_items_at_most() -> None:
    with pytest.raises(ValueError, match="at most 12"):
        cli._variants(BITTY, {"mood": ",".join(["idle"] * 13)}, several=True)


def test_kept_items_share_their_colors() -> None:
    # a face that ends one item and starts the next stays the same face
    face = SCENES["bitty"](32, mood="idle").frames[0]
    reds = [Image.new("RGB", (32, 32), (255, i, 0)) for i in range(0, 256, 4)]
    blues = [Image.new("RGB", (32, 32), (0, i, 255)) for i in range(0, 256, 4)]

    red, blue = idotmatrix._common_colors(
        [Animation([*reds, face]), Animation([face, *blues])]
    )

    assert red.frames[-1].tobytes() == blue.frames[0].tobytes()
    colors = {
        color
        for frame in [*red.frames, *blue.frames]
        for _, color in frame.getcolors(maxcolors=1024)
    }
    assert len(colors) <= idotmatrix.COLORS


def test_moods_stay_seamless_as_the_panel_receives_them(tmp_path: Path) -> None:
    # The library quantizes each GIF again on upload; the face where one mood
    # hands over to the next must come out the same in both. Uses its private
    # conversion, which is what is sent.
    gifs = GifModule(connection_manager=None, screen_size=ScreenSize((32, 32)))
    moods = [SCENES["bitty"](32, mood=mood) for mood in ("idle", "love")]
    sent = []
    for index, mood in enumerate(idotmatrix._common_colors(moods)):
        path = tmp_path / f"{index}.gif"
        mood.save_gif(path)
        data = gifs._load_gif_and_adapt_to_canvas(
            path, 32, ResizeMode.FIT, colors=idotmatrix.COLORS, shared_palette=True
        )
        with Image.open(io.BytesIO(data)) as gif:
            first = gif.convert("RGB")
            gif.seek(gif.n_frames - 1)
            sent.append((first, gif.convert("RGB")))

    (idle_first, idle_last), (love_first, love_last) = sent
    assert idle_last.tobytes() == love_last.tobytes()
    assert idle_first.tobytes() == love_first.tobytes()
