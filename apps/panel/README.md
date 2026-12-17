# Bitty's desk panel

Scenes for Bitty's 32×32 LED desk panel, and a command to preview them or send
them to an iDotMatrix panel. Bitty's own face
and clock come from `packages/face`, which the site plays too.

## Use

```sh
uv sync
uv run bitty-panel scenes                                # the scenes and their options
uv run bitty-panel push bitty-clock --refresh 1m         # keeps running, sends the time every minute
uv run bitty-panel push gif --set path=nyan.gif          # any GIF or picture, fitted to the panel
uv run bitty-panel preview bitty                         # writes bitty.gif, enlarged
uv run bitty-panel preview bitty --set mood=love         # pass data to the scene
uv run bitty-panel push bitty                            # first panel found over Bluetooth
uv run bitty-panel push bitty --set mood=happy           # or idle, sleepy, surprised, love
uv run bitty-panel push bitty --keep --set mood=idle,happy,idle,sleepy  # the panel plays these in turn, also after a restart
uv run bitty-panel push bitty --address AA:BB:CC:DD:EE:FF --brightness 60
uv run pytest
```

## Bitty

Bitty's face, from `packages/face`: her neon eyes and brows, in one of its
moods: `idle` looks around and raises a brow, `happy` squints into ^ ^ and hops, `sleepy` nods off with Zs
rising, `surprised` goes wide-eyed, and `love` turns its eyes into beating
hearts. The watch's moods work here too: `listening`, `thinking`, `speaking`,
`asking` and `offline`. Each is a 6-second loop that starts and ends on the same face, so the
panel can play them one after another without a jump.

### Bitty's clock

`bitty-clock` is bitty telling the time, in a 10-second loop. It looks around,
then its eyes shut and open as the hours and minutes, which stay for 6 seconds
with the colon blinking, and turn back into eyes. The time is 12-hour. From
23:00 to 7:00 bitty is sleepy and dim, and on the hour it is surprised.

The panel loops whatever it was sent, so a clock drawn here would stop at the
time it was drawn. `--refresh 1m` keeps `push` running: it draws the scene again
at the start of every minute and sends it if it changed (any scene can be
refreshed); each minute's upload takes about 15 seconds. Stop it with Ctrl-C. A
send that fails, e.g. when the panel is out of range, is tried again the next
minute. `--set at=2026-11-18T14:05` draws a given time instead, to preview it.

## GIFs

Every `.gif` in `~/.local/share/bitty-panel/gifs` (or the folder in `$BITTY_PANEL_GIFS`)
is a scene of its own, named after the file: `nyan.gif` is `bitty-panel push nyan`.

A GIF is scaled to fit the panel and centered on black. Pixel art scaled by a
whole factor keeps its hard edges; other pictures are smoothed. A GIF with more
than 128 frames is thinned out, and the frames it keeps last longer, so it plays
at the same speed.

## Layout

```
src/bitty_panel/
  cli.py          the `bitty-panel` command
  render/         drawing helpers scenes share: Animation, colors, pixel text, scrolling
  scenes/         each scene turns data into an Animation for a display size
  display/        where animations go: an iDotMatrix panel, or a preview GIF
tests/
```

A display only has to offer `size`, `show(animation)` and `close()`
(`display/base.py`), so another kind of panel or a network bridge is one new
file there.

## iDotMatrix

The panel is not a frame buffer. A still picture is sent as one image, which is
quick. An animation is uploaded as a GIF of at most 128 frames that the panel
then loops by itself, which takes a few seconds for a long one. So anything that
moves is drawn into the animation.

The panel also keeps up to 12 items of its own, which the iDotMatrix app
stores, and plays those again when it is switched on, whatever was pushed
before. `--keep` stores the scene there instead and empties the other slots,
so the panel plays it from then on. An option with choices can list up to 12 of
them, which the panel plays in turn, each for as long as the longest one takes:
`bitty-panel push bitty --keep --set mood=idle,happy,idle,love`.

## Adding a scene

Write `scenes/<name>.py`, starting with a one-line docstring (`bitty-panel scenes`
shows it), with `render(size: int, **data) -> Animation`, raise `ValueError`
for a size or value it can't draw, add it to `SCENES` in `scenes/__init__.py`
and give it examples in `tests/test_scenes.py`.

Its options are the other parameters of `render`, all strings. Give each a
note with `Annotated[str, "what it is"]`; a parameter typed with a `Literal`
offers just those values, and `bitty-panel scenes` lists them.
