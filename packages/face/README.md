# Bitty's face

The neon face, in one place: her eyes and brows on violet glass, with nothing
around them; its colours and shapes, its moods, its clock, and how to draw them
for a square screen of any size: the 32×32 desk panel today, another panel or
an OLED tomorrow. A round screen, the watch's, gets the face filling it:
`draw(..., round_screen=True)` moves the question mark and the Zs in from the
top right corner, which a circle cuts off. `draw()` and `mood_frames()` take
the size. The face was tuned on the 32×32 panel, and its pixel-art glyphs (the
clock's digits, the Zs) sit on a 32-cell grid: crisp at multiples of 32,
slightly soft at other sizes, and the clock needs at least 32. A screen that
isn't square shows the face centred, as `design/build_icons.py` does for the
robot's 320×240 screen.

- `tokens.py`: the palette and the shapes, in the design's 900-unit frame. No
  dependencies; `design/build_icons.py` reads it for the icons and screen art.
- `face.py`: the moods, each a 6-second loop that starts and ends on the same
  face, and `draw()`. `idle`, `happy`, `sleepy`, `surprised` and `love` are
  how Bitty feels; `listening`, `thinking` (dots under its eyes), `speaking`,
  `asking` (a question mark, for an approval) and `offline`
  (can't reach home) are Bitty at work as an assistant, on the watch.
- `clock.py`: Bitty telling the time with its eyes.
- `export.py`: writes the face for the apps that can't run Python.

Bitty's desk panel (`apps/panel`) draws from here. The site (`apps/web`) and
the watch (`apps/watch`) can't run Python, so they play frames exported from
here. After changing the face, export it again for both and commit what
changed:

```sh
uv sync
uv run bitty-face-export ../../apps/web/static/face            # 32×32, or --size 64
uv run bitty-face-export ../../apps/watch/app/src/main/assets/face --round   # 32×32, round
uv run bitty-face-palette          # after changing a colour: Bitty's look (design/README.md)
uv run pytest       # also checks that every copy is current
```

The clock's time isn't known in advance, so its export comes in parts: the face
with its eyes left out while the time shows, and the light of each digit in
each place, which the site adds on top. A test checks that the parts add up to
the frames the panel shows.

## The web player

`player/player.ts` plays the exported frames in a browser (the moods, and the
clock put together from its parts); the site (`apps/web`) and the console
(`apps/console`) both draw Bitty's face with it. Given a gaze (`frame(mood, ms, at,
gaze)`, in pixels), it moves what's drawn on the glass that way, the brows half
as far, as a pose's `look` does: the square export has the glass alone for it
(`glass.png`, and `look` in `face.json`). Without one, frames are as exported;
the site's face follows the pointer with it.
