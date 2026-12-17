import pytest
from bitty_face.face import MOODS

from bitty_panel.render import MAX_FRAMES
from bitty_panel.scenes import SCENES, describe

# data for every scene but gif (see test_gif.py): the least it takes, and more
EXAMPLES = {
    "bitty": [{}] + [{"mood": mood} for mood in MOODS],
    "bitty-clock": [
        {},
        {"at": "2026-11-25T10:42"},
        {"at": "2026-11-25T23:58"},  # sleepy at night
        {"at": "2026-11-25T15:00"},  # surprised on the hour
    ],
}
# scenes that are drawn for any size, not laid out for one
ANY_SIZE = ["bitty"]
# with pixel-art glyphs on a 32 grid, so at least 32x32
AT_LEAST_32 = ["bitty-clock"]


def test_every_scene_has_examples() -> None:
    assert EXAMPLES.keys() == SCENES.keys() - {"gif"}


@pytest.mark.parametrize(
    ("name", "data"),
    [(name, data) for name, cases in EXAMPLES.items() for data in cases],
)
def test_scene_fits_a_32x32_display(name: str, data: dict[str, str]) -> None:
    animation = SCENES[name](32, **data)

    assert animation.size == (32, 32)
    assert len(animation.frames) <= MAX_FRAMES


@pytest.mark.parametrize("size", [16, 64])
@pytest.mark.parametrize("name", ANY_SIZE)
def test_scene_fits_other_sizes(name: str, size: int) -> None:
    assert SCENES[name](size).size == (size, size)


@pytest.mark.parametrize("name", AT_LEAST_32)
def test_scene_scales_up(name: str) -> None:
    assert SCENES[name](48).size == (48, 48)
    assert SCENES[name](64).size == (64, 64)
    with pytest.raises(ValueError):
        SCENES[name](16)


@pytest.mark.parametrize("name", sorted(SCENES))
def test_scene_says_what_it_shows(name: str) -> None:
    summary, _ = describe(SCENES[name])

    assert summary


@pytest.mark.parametrize("name", sorted(SCENES))
def test_every_option_says_what_it_is(name: str) -> None:
    _, options = describe(SCENES[name])

    assert all(option.help for option in options.values())
