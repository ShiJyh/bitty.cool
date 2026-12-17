"""Scenes turn data into an animation for a display of a given size."""

import inspect
import logging
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import (
    Annotated,
    Literal,
    TypeAliasType,
    get_args,
    get_origin,
    get_type_hints,
)

from bitty_panel.render import Animation
from bitty_panel.scenes import bitty, bitty_clock, gif

log = logging.getLogger(__name__)

type Scene = Callable[..., Animation]

# name -> render(size, **data)
SCENES: dict[str, Scene] = {
    "bitty": bitty.render,
    "bitty-clock": bitty_clock.render,
    "gif": gif.render,
}


def gif_dir() -> Path:
    """Where GIFs are that become scenes of their own: $BITTY_PANEL_GIFS, or
    ~/.local/share/bitty-panel/gifs."""
    if path := os.environ.get("BITTY_PANEL_GIFS"):
        return Path(path)
    data_home = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
    return Path(data_home) / "bitty-panel" / "gifs"


def all_scenes() -> dict[str, Scene]:
    """The built-in scenes, and one for each GIF in `gif_dir()`, named after the file."""
    scenes = dict(SCENES)
    directory = gif_dir()
    files = sorted(directory.iterdir()) if directory.is_dir() else []
    for path in files:
        if path.suffix.lower() != ".gif":
            continue
        if path.stem in scenes:
            log.warning(
                "%s is not a scene: there is a scene %s already", path, path.stem
            )
            continue
        scenes[path.stem] = _gif_file_scene(path)
    return scenes


def _gif_file_scene(path: Path) -> Scene:
    def render(size: int) -> Animation:
        return gif.render(size, str(path))

    render.source = path  # type: ignore[attr-defined]
    return render


def source(scene: Scene, data: dict[str, str]) -> Path | None:
    """The file a scene is drawn from, if any: a GIF of the library, or the
    `path` it was given."""
    if "path" in data:
        return Path(data["path"]).expanduser()
    return getattr(scene, "source", None)


@dataclass(frozen=True)
class Option:
    """Something a scene can be given with --set, read from its `render`: the
    default, the choices of a Literal, and the help of an Annotated."""

    default: object  # inspect.Parameter.empty if it has to be given
    choices: tuple[str, ...] = ()
    help: str = ""

    @property
    def required(self) -> bool:
        return self.default is inspect.Parameter.empty


def describe(scene: Scene) -> tuple[str, dict[str, Option]]:
    """A scene's summary (its module's docstring) and its options."""
    summary = inspect.getdoc(sys.modules[scene.__module__]) or ""
    hints = get_type_hints(scene, include_extras=True)
    options = {}
    for parameter in list(inspect.signature(scene).parameters.values())[
        1:
    ]:  # after size
        hint, help = hints.get(parameter.name), ""
        if get_origin(hint) is Annotated:
            hint, help = get_args(hint)[0], get_args(hint)[1]
        if isinstance(hint, TypeAliasType):  # type Theme = Literal[...]
            hint = hint.__value__
        choices = get_args(hint) if get_origin(hint) is Literal else ()
        options[parameter.name] = Option(parameter.default, choices, help)
    return summary, options
