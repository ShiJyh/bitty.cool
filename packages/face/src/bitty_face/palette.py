"""Writes Bitty's look from the face's tokens (tokens.py) for everything that
wears it without Python, so none of it is defined anywhere else:

- design/brand/brand.css: plain CSS custom properties for any app (her
  palette, her type, the light on her glass behind a page, shadcn's colours as
  her console maps them), with a version, for repositories that keep a copy;
- design/brand/brand.json: her palette as values, for what can't read CSS;
- the watch's palette (Kotlin);
- Hermes's dashboard theme, which the bitty plugin ships.

Who uses what is in design/README.md.
"""

import argparse
import hashlib
import json
from collections.abc import Callable
from pathlib import Path

from bitty_face import tokens

# where each lands, from the repository's root
BRAND_CSS = Path("design/brand/brand.css")
WATCH_PALETTE = Path("apps/watch/app/src/main/java/cool/bitty/watch/Palette.kt")
HERMES_THEME = Path("apps/hermes/dashboard/bitty-theme.yaml")
BRAND_JSON = Path("design/brand/brand.json")

# the palette's colours, by the name the CSS gives them (--bitty-<name>)
COLOURS = {
    "ink": tokens.INK,
    "violet-100": tokens.VIOLET_100,
    "violet-200": tokens.VIOLET_200,
    "violet-300": tokens.VIOLET_300,
    "violet-400": tokens.VIOLET_400,
    "violet-500": tokens.VIOLET_500,
    "violet-600": tokens.VIOLET_600,
    "violet-800": tokens.VIOLET_800,
    "cyan-100": tokens.CYAN_100,
    "cyan-200": tokens.CYAN_200,
    "glow-blue": tokens.GLOW_BLUE,
    "pink-200": tokens.PINK_200,
    "pink-400": tokens.PINK_400,
    "pink-600": tokens.PINK_600,
}

# her type: the family names the fonts' npm packages give them
# (@fontsource-variable/atkinson-hyperlegible-next and /pixelify-sans, @fontsource/geist-mono),
# then Google Fonts' (FONT_URL); each app loads the fonts itself
FONT_SANS = "'Atkinson Hyperlegible Next Variable', 'Atkinson Hyperlegible Next', system-ui, sans-serif"
# pixels like her LED panel's: a wordmark, titles, big figures and dates, at
# DISPLAY_WEIGHT (Pixelify Sans has 400 to 700; it has no tabular figures,
# its 1 is narrower than its other digits)
FONT_DISPLAY = (
    "'Pixelify Sans Variable', 'Pixelify Sans', 'Atkinson Hyperlegible Next Variable', "
    "'Atkinson Hyperlegible Next', system-ui, sans-serif"
)
DISPLAY_WEIGHT = 600
# for code and figures that line up: what bitty.cool's site sets her in
FONT_MONO = "'Geist Mono', ui-monospace, monospace"
FONT_URL = (
    "https://fonts.googleapis.com/css2?family=Atkinson+Hyperlegible+Next:wght@200..800"
    "&family=Pixelify+Sans:wght@400..700&family=Geist+Mono:wght@400;600&display=swap"
)
RADIUS = "0.625rem"
DESTRUCTIVE = "oklch(0.72 0.17 15)"

Ref = Callable[[str], str]


def _var(name: str) -> str:
    return f"var(--bitty-{name})"


def _hex(name: str) -> str:
    return COLOURS[name]


def _mix(ref: Ref, colour: str, percent: int, other: str | None = None) -> str:
    return f"color-mix(in oklab, {ref(colour)} {percent}%, {other or ref('ink')})"


def _backdrop(ref: Ref) -> list[str]:
    """The light on her glass: in from the top left, and a sweep at the bottom right."""
    return [
        f"radial-gradient(60rem 30rem at 0% -10%, {_mix(ref, 'violet-500', 22, 'transparent')}, transparent 70%)",
        f"radial-gradient(50rem 30rem at 100% 110%, {_mix(ref, 'violet-600', 18, 'transparent')}, transparent 70%)",
    ]


def _shadcn(ref: Ref) -> dict[str, str]:
    """shadcn's colours (shadcn-svelte, Tailwind 4) as her console maps them:
    her violet glass, dark only."""
    return {
        "background": ref("ink"),
        "foreground": ref("violet-100"),
        "card": _mix(ref, "violet-800", 24),
        "card-foreground": ref("violet-100"),
        "popover": _mix(ref, "violet-800", 40),
        "popover-foreground": ref("violet-100"),
        "primary": ref("violet-300"),
        "primary-foreground": ref("ink"),
        "secondary": _mix(ref, "violet-800", 55),
        "secondary-foreground": ref("violet-100"),
        "muted": _mix(ref, "violet-800", 35),
        "muted-foreground": _mix(ref, "violet-200", 68),
        "accent": _mix(ref, "violet-800", 60),
        "accent-foreground": ref("violet-100"),
        "destructive": DESTRUCTIVE,
        "border": _mix(ref, "violet-300", 16, "transparent"),
        "input": _mix(ref, "violet-300", 20, "transparent"),
        "ring": ref("violet-400"),
    }


def _lines(values: dict[str, str], prefix: str) -> str:
    return "\n".join(f"\t--{prefix}{name}: {value};" for name, value in values.items())


def css() -> str:
    shadcn = _shadcn(_var) | {
        "chart-1": _var("cyan-200"),
        "chart-2": _var("violet-300"),
        "chart-3": _var("violet-500"),
        "chart-4": _var("glow-blue"),
        "chart-5": _var("violet-800"),
        "radius": RADIUS,
        "sidebar": "var(--card)",
        "sidebar-foreground": "var(--foreground)",
        "sidebar-primary": "var(--primary)",
        "sidebar-primary-foreground": "var(--primary-foreground)",
        "sidebar-accent": "var(--accent)",
        "sidebar-accent-foreground": "var(--accent-foreground)",
        "sidebar-border": "var(--border)",
        "sidebar-ring": "var(--ring)",
    }
    backdrop = ",\n\t\t".join(_backdrop(_var))
    body = f"""/* her palette, her type, the light on her glass and her LEDs */
:root {{
{_lines(COLOURS, "bitty-")}
	--bitty-font-sans: {FONT_SANS};
	--bitty-font-display: {FONT_DISPLAY};
	--bitty-font-mono: {FONT_MONO};
	--bitty-backdrop:
		{backdrop};
	/* an LED: lit when on, live or waiting on you, and unlit */
	--bitty-led: {_var("cyan-200")};
	--bitty-led-off: {_mix(_var, "violet-800", 70)};
	color-scheme: dark;
}}

/* shadcn's colours, as her console maps them */
:root {{
{_lines(shadcn, "")}
}}

/* the light on her glass behind a page, staying put: on <body> */
.bitty-backdrop::before {{
	content: '';
	position: fixed;
	inset: 0;
	z-index: -1;
	pointer-events: none;
	background-image: var(--bitty-backdrop);
}}

/* her pixels: a wordmark, titles, big figures and dates */
.bitty-display {{
	font-family: var(--bitty-font-display);
	font-weight: {DISPLAY_WEIGHT};
}}
"""
    version = hashlib.sha256(body.encode()).hexdigest()[:12]
    return f"""/* Bitty's look, version {version}: bitty.cool's design/brand/brand.css,
   written by bitty-face-palette from packages/face (tokens.py, palette.py).
   Change it there and run that again, never here; a copy elsewhere is
   current while its version matches. Plain CSS custom properties: what's
   here and the fonts to load are in bitty.cool's design/README.md. */

{body}"""


def _kotlin_name(name: str) -> str:
    return "".join(part.capitalize() for part in name.split("-"))


def kotlin() -> str:
    lines = "\n".join(
        f"    val {_kotlin_name(name)} = Color(0xFF{colour[1:].upper()})"
        for name, colour in COLOURS.items()
    )
    return f"""// Bitty's palette, written by bitty-face-palette from packages/face
// (tokens.py): change it there and run that again, never here.
package cool.bitty.watch

import androidx.compose.ui.graphics.Color

object Palette {{
{lines}
}}
"""


def _rgba(colour: str, alpha: float) -> str:
    r, g, b = (int(colour[i : i + 2], 16) for i in (1, 3, 5))
    return f"rgba({r}, {g}, {b}, {alpha})"


def _camel(name: str) -> str:
    first, *rest = name.split("-")
    return first + "".join(part.capitalize() for part in rest)


def hermes_theme() -> str:
    """Hermes's dashboard theme (~/.hermes/dashboard-themes/*.yaml), Hermes
    Agent v0.23's schema: her ink and violet, her type, the console's colours,
    and the light on her glass behind the dashboard."""
    # the page's own colours are the palette's background and midground
    colours = {
        name: value
        for name, value in _shadcn(_hex).items()
        if name not in ("background", "foreground")
    }
    overrides = "\n".join(
        f'  {_camel(name)}: "{value}"' for name, value in colours.items()
    )
    backdrop = ", ".join(_backdrop(_hex))
    return f"""# Bitty's look for Hermes's dashboard, written by bitty-face-palette from
# bitty.cool's packages/face (tokens.py): change it there, never here.
# Copy it to ~/.hermes/dashboard-themes/ and choose Bitty among the themes.
name: bitty
label: Bitty
description: "Her violet glass: ink, violet, and her LEDs' cyan"
palette:
  background: "{COLOURS["ink"]}"
  midground: "{COLOURS["violet-100"]}"
  foreground:
    hex: "#ffffff"
    alpha: 0
  warmGlow: "{_rgba(COLOURS["violet-500"], 0.22)}"
  noiseOpacity: 0
typography:
  fontSans: "{FONT_SANS}"
  fontDisplay: "{FONT_DISPLAY}"
  fontMono: "{FONT_MONO}"
  fontUrl: "{FONT_URL}"
layout:
  radius: "{RADIUS}"
colorOverrides:
{overrides}
# the light on her glass, on the dashboard's page (v0.23's class for it;
# renamed, the page is plain ink)
customCSS: |
  .bg-background-base {{ background-image: {backdrop}; background-attachment: fixed; }}
"""


def json_palette() -> str:
    """Her palette as values, for what can't read CSS variables (a page's
    theme-color, a build script), with brand.css's version."""
    version = css().split("version ", 1)[1][:12]
    return json.dumps({"version": version, "colours": COLOURS}, indent=2) + "\n"


OUTPUTS = {
    BRAND_CSS: css,
    BRAND_JSON: json_palette,
    WATCH_PALETTE: kotlin,
    HERMES_THEME: hermes_theme,
}


def main() -> None:
    parser = argparse.ArgumentParser(prog="bitty-face-palette", description=__doc__)
    parser.add_argument(
        "root",
        type=Path,
        nargs="?",
        default=Path(__file__).resolve().parents[4],
        help="bitty.cool's root (default: the checkout this runs from)",
    )
    args = parser.parse_args()
    for path, write in OUTPUTS.items():
        out = args.root / path
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(write())
        print(f"wrote {path}")
