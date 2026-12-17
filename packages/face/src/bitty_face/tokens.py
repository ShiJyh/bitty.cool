"""Bitty's face in numbers: the colours and shapes its icons, screen art and
panel share. Shapes are in the units of the design, a square 900 by 900.

This module has no dependencies, so `design/build_icons.py` runs with plain
python3.
"""

FRAME = 900

# palette
INK = "#07041a"  # the glass behind the face
VIOLET_100 = "#f3ecff"
VIOLET_200 = "#d9d0fb"
VIOLET_300 = "#b79cff"
VIOLET_400 = "#9b6cf2"
VIOLET_500 = "#8b5cf6"
VIOLET_600 = "#7c3aed"
VIOLET_800 = "#2a1670"
CYAN_100 = "#e8fbff"
CYAN_200 = "#c3f5fb"
GLOW_BLUE = "#3f6dff"
# in love her eyes are hearts, pink, with a deeper pink glow
PINK_200 = "#ffaacd"
PINK_400 = "#ff5f96"
PINK_600 = "#ff2878"
BROW_LEFT = ("#d3e2ff", "#b7cdf3")  # gradient, inner end to outer
BROW_RIGHT = ("#d6d0ff", "#b9adf7")

# gradients: (offset, colour, opacity)
GLOSS = [(0, VIOLET_300, 0.75), (0.35, VIOLET_500, 0.28), (1, VIOLET_800, 0.05)]
GLOSS_ALONG = ((0, 0), (0.9, 0.8))  # start and end, as shares of its shape's box
SWEEP = [(0, VIOLET_800, 0.2), (1, VIOLET_600, 0.95)]
SWEEP_ALONG = ((0.2, 0), (1, 1))
EYE = [(0, CYAN_200, 1), (1, CYAN_100, 1)]
HEART = [(0, PINK_200, 1), (1, PINK_400, 1)]

# the glass's light: falling in from the top left, and a sweep at the bottom
# right, each a start point and cubic Bézier curves (two control points and an end)
GLOSS_START = (842, 0)
GLOSS_CURVE = ((472, 42), (132, 182), (0, 442))
SWEEP_START = (352, 900)
SWEEP_CURVE = ((612, 840), (812, 740), (900, 580))

EYE_WIDTH = 146
EYE_HEIGHT = 270
EYE_RADIUS = 46
EYE_TOP = 368
EYE_LEFTS = (204, 550)

BROW_WIDTH = 26
LEFT_BROW = ((173, 330), (345, 330))
RIGHT_BROW = ((552, 328), (722, 266))  # raised at the outer end: a sceptical look


def rgb(color: str) -> tuple[int, int, int]:
    """A colour of the palette as red, green and blue."""
    return tuple(int(color[i : i + 2], 16) for i in (1, 3, 5))
