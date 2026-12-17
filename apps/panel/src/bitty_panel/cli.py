"""Command line: draw a scene to a preview file, or send it to a display."""

import argparse
import asyncio
import inspect
import logging
import os
import re
import shutil
import sys
import textwrap
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

from bitty_panel.display import Display, IDotMatrixDisplay, PreviewDisplay
from bitty_panel.display.idotmatrix import SIZES, SLOTS
from bitty_panel.render import Animation
from bitty_panel.scenes import (
    SCENES,
    Option,
    Scene,
    all_scenes,
    describe,
    gif_dir,
    source,
)


def main() -> None:
    scenes = all_scenes()
    parser = argparse.ArgumentParser(prog="bitty-panel", description=__doc__)
    parser.add_argument("-v", "--verbose", action="store_true", help="log more")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("scenes", help="list the scenes and their options")

    scene_args = argparse.ArgumentParser(add_help=False)
    scene_args.add_argument("scene", choices=sorted(scenes))
    scene_args.add_argument(
        "--set",
        dest="data",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="pass a value to the scene, e.g. --set message=hi (repeatable)",
    )
    scene_args.add_argument(
        "--size", type=_positive, default=32, help="display size in pixels (default 32)"
    )

    preview = commands.add_parser(
        "preview", parents=[scene_args], help="save the scene as an enlarged GIF"
    )
    preview.add_argument(
        "-o", "--out", type=Path, help="GIF to write (default: <scene>.gif)"
    )

    push = commands.add_parser(
        "push", parents=[scene_args], help="show the scene on an iDotMatrix display"
    )
    push.add_argument(
        "--address", help="Bluetooth MAC of the display (default: first one found)"
    )
    push.add_argument(
        "--brightness",
        type=_brightness,
        default=100,
        help="percent, 5 to 100 (default 100)",
    )
    push.add_argument(
        "--refresh",
        type=_duration,
        metavar="DURATION",
        help="keep running, and draw the scene again every DURATION (e.g. 30s, 1m) "
        "and send it if it changed; for bitty-clock",
    )
    push.add_argument(
        "--keep",
        action="store_true",
        help="store it on the display in place of what the iDotMatrix app stored "
        "there, so it plays the scene also after it is switched on; an option "
        f"with choices can list up to {SLOTS}, e.g. --set mood=idle,happy, which "
        "the display plays in turn",
    )

    args = parser.parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )

    if args.command == "scenes":
        _list_scenes(scenes)
        return
    keep = args.command == "push" and args.keep
    # storing it again every minute would wear the display's memory for nothing
    if keep and args.refresh:
        parser.error("--keep and --refresh don't go together")
    # before drawing, which takes a while for a long animation
    if args.command == "push" and args.size not in SIZES:
        sizes = ", ".join(map(str, SIZES))
        parser.error(f"iDotMatrix panels are {sizes} pixels a side, not {args.size}")

    data = {}
    for item in args.data:
        key, sep, value = item.partition("=")
        if not sep:
            parser.error(f"--set needs KEY=VALUE, got {item!r}")
        data[key] = value

    scene = scenes[args.scene]
    try:
        inspect.signature(scene).bind(args.size, **data)
    except TypeError as error:
        parser.error(f"scene {args.scene}: {error}")
    try:
        variants = _variants(describe(scene)[1], data, several=keep)
    except ValueError as error:
        parser.error(f"scene {args.scene}: {error}")
    try:
        animations = [scene(args.size, **variant) for variant in variants]
    except ValueError as error:
        parser.error(f"scene {args.scene}: {error}")
    animation = animations[0]

    if keep:
        panel = IDotMatrixDisplay(args.size, args.address, args.brightness)
        try:
            asyncio.run(_then_close(panel, panel.keep(animations)))
        except ConnectionError as error:
            parser.exit(1, f"bitty-panel: could not store it: {error}\n")
        return

    if args.command == "preview":
        out = args.out or Path(f"{args.scene}.gif")
        # a preview there would replace a GIF it may have been made from, or
        # turn up as a scene of its own
        drawn_from = source(scene, data)
        if out.resolve().parent == gif_dir().resolve() or (
            drawn_from
            and drawn_from.exists()
            and out.exists()
            and out.samefile(drawn_from)  # also through a link of either kind
        ):
            parser.error(f"won't write the preview to {out}; pick another --out")
        display: Display = PreviewDisplay(args.size, out)
    else:
        display = IDotMatrixDisplay(args.size, args.address, args.brightness)

    if args.command == "push" and args.refresh:
        try:
            asyncio.run(
                _keep_showing(display, lambda: scene(args.size, **data), args.refresh)
            )
        except KeyboardInterrupt:
            pass
        return

    try:
        asyncio.run(_show(display, animation))
    except ConnectionError as error:
        parser.exit(1, f"bitty-panel: could not send it: {error}\n")
    if isinstance(display, PreviewDisplay):
        print(f"Saved {display.path}")


def _list_scenes(scenes: dict[str, Scene]) -> None:
    color = sys.stdout.isatty() and "NO_COLOR" not in os.environ

    def style(text: str, code: str) -> str:
        return f"\033[{code}m{text}\033[0m" if color else text

    built_in = sorted(name for name in scenes if name in SCENES)
    gifs = sorted(name for name in scenes if name not in SCENES)
    indent = " " * (2 + max(map(len, built_in)) + 2)
    width = max(40, min(shutil.get_terminal_size().columns, 100) - len(indent))

    print(style("Scenes", "1"))
    for name in built_in:
        summary, options = describe(scenes[name])
        lines = textwrap.wrap(summary, width) or [""]
        print(f"  {style(name, '1;36')}{' ' * (len(indent) - 2 - len(name))}{lines[0]}")
        for line in lines[1:]:
            print(indent + line)
        option_width = max((len(option) + 2 for option in options), default=0)
        for option_name, option in options.items():
            note = textwrap.wrap(_option_note(option), width - option_width - 2) or [""]
            label = f"{option_name}=…".ljust(option_width)
            print(f"{indent}{style(label, '33')}  {style(note[0], '2')}")
            for line in note[1:]:
                print(f"{indent}{' ' * option_width}  {style(line, '2')}")

    folder = str(gif_dir()).replace(str(Path.home()), "~", 1)
    print(f"\n{style('GIFs', '1')}  {style('from ' + folder, '2')}")
    if gifs:
        for line in textwrap.wrap("  ".join(gifs), width):
            print(f"  {style(line, '36')}")
    else:
        print(f"  {style('none yet: put .gif files there to use them as scenes', '2')}")

    print(f"\n{style('bitty-panel push <scene> [--set option=value ...]', '2')}")


def _option_note(option: Option) -> str:
    """What an option is, its choices, and its default if it has a useful one."""
    if option.choices:
        choices = (
            f"{choice} (default)" if choice == option.default else choice
            for choice in option.choices
        )
        return f"{option.help}: {', '.join(choices)}"
    if option.required:
        return f"{option.help} (required)"
    if option.default:
        return f"{option.help} (default {option.default})"
    return option.help


def _variants(
    options: dict[str, Option], data: dict[str, str], several: bool
) -> list[dict[str, str]]:
    """The data for each item to draw: just `data`, or with `several` one for
    each value an option with choices lists, comma-separated.

    Raises ValueError for a value that is not one of the choices.
    """
    variants = [data]
    for key, value in data.items():
        choices = options[key].choices
        values = value.split(",") if several and choices else [value]
        if choices and any(each not in choices for each in values):
            if not several and all(each in choices for each in value.split(",")):
                raise ValueError(f"{key} can list several values only with --keep")
            raise ValueError(f"{key} is one of {', '.join(choices)}")
        if len(values) > 1:
            if len(variants) > 1:
                raise ValueError("only one option can list several values")
            variants = [{**data, key: each} for each in values]
    if len(variants) > SLOTS:
        raise ValueError(f"the display keeps at most {SLOTS} items")
    return variants


def _positive(text: str) -> int:
    if not text.isdigit() or int(text) == 0:
        raise argparse.ArgumentTypeError(f"not a size in pixels: {text!r}")
    return int(text)


def _brightness(text: str) -> int:
    if not text.isdigit() or not 5 <= int(text) <= 100:
        raise argparse.ArgumentTypeError(f"not a percent from 5 to 100: {text!r}")
    return int(text)


def _duration(text: str) -> float:
    match = re.fullmatch(r"(\d+)([smh])", text)
    if not match or int(match[1]) == 0:
        raise argparse.ArgumentTypeError(f"not a duration like 30s, 1m or 2h: {text!r}")
    return int(match[1]) * {"s": 1, "m": 60, "h": 3600}[match[2]]


async def _keep_showing(
    display: Display, render: Callable[[], Animation], every: float
) -> None:
    """Draw the scene every so often, on the whole minute for 1m, and send it
    when it looks different from what was sent last."""
    sent = None
    try:
        while True:
            # just after the next whole interval, so the clock changes on the
            # minute; set before sending, which can take past it
            started = time.time()
            deadline = started - started % every + every + 0.5
            animation = render()
            looks = (
                [frame.tobytes() for frame in animation.frames],
                animation.frame_ms,
            )
            if looks != sent:
                try:
                    await display.show(animation)
                    sent = looks
                # Bluetooth drops now and then; it is tried again next time
                except ConnectionError as error:
                    print(f"could not send it: {error}", file=sys.stderr)
            await asyncio.sleep(max(0.0, deadline - time.time()))
    finally:
        await display.close()


async def _show(display: Display, animation: Animation) -> None:
    await _then_close(display, display.show(animation))


async def _then_close(display: Display, work: Awaitable[None]) -> None:
    try:
        await work
    finally:
        await display.close()
