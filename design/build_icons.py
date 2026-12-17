#!/usr/bin/env python3
"""Neon face icon library generator.

Every icon is: shared <defs> + Bitty's violet glass, filling it + icon-specific
layers + her face, her eyes and brows. Add one by adding an entry to ICONS
(the face) or AVATARS (Bitty as someone else).
All geometry is in the design's units (a 900x900 square at 0,0). The face's
colours and shapes are Bitty's face tokens, shared with its panel and site.
"""
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages" / "face" / "src"))
from bitty_face import tokens as F  # noqa: E402  (no dependencies, see its docstring)


def num(points):
    """Points as SVG path numbers."""
    return " ".join(f"{v:g}" for point in points for v in point)


def stops(gradient):
    return "\n".join(
        f'      <stop offset="{offset:g}" stop-color="{color}"'
        + (f' stop-opacity="{opacity:g}"' if opacity != 1 else "")
        + "/>"
        for offset, color, opacity in gradient
    )


(BROW_L0, BROW_L1), (BROW_R0, BROW_R1) = F.LEFT_BROW, F.RIGHT_BROW

# ---------------------------------------------------------------- tokens
T = dict(
    canvas=1200, frame=F.FRAME, scale=1.25, radius=200,
    # palette
    violet_100=F.VIOLET_100, violet_200=F.VIOLET_200, violet_300=F.VIOLET_300,
    violet_400=F.VIOLET_400, violet_500=F.VIOLET_500, violet_600=F.VIOLET_600,
    violet_800=F.VIOLET_800, ink=F.INK,
    cyan_100=F.CYAN_100, cyan_200=F.CYAN_200, glow_blue=F.GLOW_BLUE,
    brow_l_a=F.BROW_LEFT[0], brow_l_b=F.BROW_LEFT[1],
    brow_r_a=F.BROW_RIGHT[0], brow_r_b=F.BROW_RIGHT[1],
    amber_a="#ffc233", amber_b="#f08a05",
    # gradients
    gloss_stops=stops(F.GLOSS), gloss_along=F.GLOSS_ALONG,
    sweep_stops=stops(F.SWEEP), sweep_along=F.SWEEP_ALONG,
    eye_stops=stops(F.EYE),
    brow_l=(BROW_L0, BROW_L1), brow_r=(BROW_R0, BROW_R1),
    # strokes / effects
    brow_w=F.BROW_WIDTH, glow_eye=16, glow_soft=8,
    # shared feature geometry
    eye_w=F.EYE_WIDTH, eye_r=F.EYE_RADIUS, eye_y=F.EYE_TOP,
    eye_lx=F.EYE_LEFTS[0], eye_rx=F.EYE_LEFTS[1],
)

DEFS = """  <defs>
    <linearGradient id="ng-gloss" x1="{gloss_along[0][0]:g}" y1="{gloss_along[0][1]:g}" x2="{gloss_along[1][0]:g}" y2="{gloss_along[1][1]:g}">
{gloss_stops}
    </linearGradient>
    <linearGradient id="ng-sweep" x1="{sweep_along[0][0]:g}" y1="{sweep_along[0][1]:g}" x2="{sweep_along[1][0]:g}" y2="{sweep_along[1][1]:g}">
{sweep_stops}
    </linearGradient>
    <linearGradient id="ng-eye" x1="0" y1="0" x2="0" y2="1">
{eye_stops}
    </linearGradient>
    <linearGradient id="ng-brow-l" gradientUnits="userSpaceOnUse" x1="{brow_l[0][0]}" y1="0" x2="{brow_l[1][0]}" y2="0">
      <stop offset="0" stop-color="{brow_l_a}"/>
      <stop offset="1" stop-color="{brow_l_b}"/>
    </linearGradient>
    <linearGradient id="ng-brow-r" gradientUnits="userSpaceOnUse" x1="{brow_r[0][0]}" y1="{brow_r[0][1]}" x2="{brow_r[1][0]}" y2="{brow_r[1][1]}">
      <stop offset="0" stop-color="{brow_r_a}"/>
      <stop offset="1" stop-color="{brow_r_b}"/>
    </linearGradient>
    <radialGradient id="ng-surface" cx="50%" cy="35%" r="75%">
      <stop offset="0" stop-color="{violet_100}"/>
      <stop offset="0.45" stop-color="{violet_200}"/>
      <stop offset="0.8" stop-color="{violet_400}"/>
      <stop offset="1" stop-color="{violet_600}"/>
    </radialGradient>
    <radialGradient id="ng-surface-light" cx="50%" cy="20%" r="80%">
      <stop offset="0" stop-color="{violet_100}"/>
      <stop offset="0.55" stop-color="{violet_200}"/>
      <stop offset="1" stop-color="{violet_300}"/>
    </radialGradient>
    <linearGradient id="ng-amber" x1="0" y1="0" x2="0.3" y2="1">
      <stop offset="0" stop-color="{amber_a}"/>
      <stop offset="1" stop-color="{amber_b}"/>
    </linearGradient>
    <filter id="ng-glow-eye" x="-60%" y="-40%" width="220%" height="180%">
      <feGaussianBlur stdDeviation="{glow_eye}"/>
    </filter>
    <filter id="ng-glow-soft" filterUnits="userSpaceOnUse" x="0" y="0" width="{frame}" height="{frame}">
      <feGaussianBlur stdDeviation="{glow_soft}"/>
    </filter>
    <clipPath id="ng-clip">
      <rect width="{frame}" height="{frame}" rx="{radius}"/>
    </clipPath>
  </defs>
"""

def glass(w, h):
    """The violet glass, its gloss and sweep, stretched over a w x h area."""
    return (
        f'  <g id="glass" transform="scale({w / F.FRAME:g} {h / F.FRAME:g})">\n'
        f'    <rect width="{F.FRAME}" height="{F.FRAME}" fill="{F.INK}"/>\n'
        f'    <path d="M0 0H{F.GLOSS_START[0]}C{num(F.GLOSS_CURVE)}Z" fill="url(#ng-gloss)"/>\n'
        f'    <path d="M{num([F.SWEEP_START])}C{num(F.SWEEP_CURVE)}V{F.FRAME}Z" fill="url(#ng-sweep)"/>\n'
        "  </g>\n"
    )


BROW_L = f"M{num([BROW_L0])}H{BROW_L1[0]}"
BROW_R = f"M{num([BROW_R0])}L{num([BROW_R1])}"


def features(eye_h):
    eyes = "".join(
        f'<rect x="{x}" y="{T["eye_y"]}" width="{T["eye_w"]}" height="{eye_h}" rx="{T["eye_r"]}"/>'
        for x in (T["eye_lx"], T["eye_rx"])
    )
    return f"""    <g id="eyes">
      <g fill="{T['glow_blue']}" opacity="0.75" filter="url(#ng-glow-eye)">{eyes}</g>
      <g fill="url(#ng-eye)">{eyes}</g>
    </g>
    <g id="brows" fill="none" stroke-linecap="round" stroke-width="{T['brow_w']}">
      <g opacity="0.5" filter="url(#ng-glow-soft)">
        <path d="{BROW_L}" stroke="{T['glow_blue']}"/>
        <path d="{BROW_R}" stroke="{T['violet_500']}"/>
      </g>
      <path d="{BROW_L}" stroke="url(#ng-brow-l)"/>
      <path d="{BROW_R}" stroke="url(#ng-brow-r)"/>
    </g>
"""


# ---------------------------------------------------------------- icons
# her face alone: the apps' and the site's icon
ICONS = {"neon-face": dict(title="Neon face", eye_h=F.EYE_HEIGHT, layers="")}

# Bitty as someone else: profile pictures for the accounts and services that
# send pings
AVATARS = {
    # a penguin, its body the design's square with rounded corners
    "neon-penguin": dict(
        title="Neon penguin",
        eye_h=217,
        layers="""    <g id="penguin" clip-path="url(#ng-clip)">
      <path d="M0 502C27 452 117 442 154 514C184 577 204 637 302 637C372 637 417 624 450 648C483 624 528 637 598 637C696 637 716 577 746 514C783 442 873 452 900 502V900H0Z" fill="url(#ng-surface)"/>
      <ellipse cx="450" cy="882" rx="390" ry="232" fill="url(#ng-surface-light)"/>
    </g>
    <path id="beak" d="M406 558H494L450 610Z" fill="url(#ng-amber)" stroke="url(#ng-amber)" stroke-width="36" stroke-linejoin="round"/>
""",
    ),
}

def build(spec, background=True):
    c = T["canvas"]
    bg = glass(c, c) if background else ""
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {c} {c}" width="{c}" height="{c}" role="img" aria-labelledby="title">\n'
        f'  <title id="title">{spec["title"]}</title>\n'
        + DEFS.format(**T) + bg
        + f'  <g id="icon" transform="translate({c / 2:g} {c / 2:g}) scale({T["scale"]:g}) translate({-T["frame"] / 2:g} {-T["frame"] / 2:g})">\n'
        + spec["layers"] + features(spec["eye_h"])
        + "  </g>\n</svg>\n"
    )


# ---------------------------------------------------------------- screens
# Bitty's display: 320x240 landscape, active area 48.96 x 36.72 mm. The icon's
# 900-unit frame spans FRAME_MM of the screen, centred, so the face lines up with the
# screen art in hardware/cad/bitty.FCStd. Keep these equal to disp_act_w and art_frame in its
# Params sheet.
SCREEN = dict(w=320, h=240, act_w_mm=48.96, frame_mm=52)


def build_screen(spec):
    w, h = SCREEN["w"], SCREEN["h"]
    k = SCREEN["frame_mm"] / T["frame"] * w / SCREEN["act_w_mm"]  # px per icon unit
    half = T["frame"] / 2
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-labelledby="title">\n'
        f'  <title id="title">{spec["title"]} ({w}x{h} screen)</title>\n'
        + DEFS.format(**T)
        + glass(w, h)
        + f'  <g id="icon" transform="translate({w / 2:g} {h / 2:g}) scale({k:.6f}) translate({-half:g} {-half:g})">\n'
        + spec["layers"] + features(spec["eye_h"])
        + "  </g>\n</svg>\n"
    )


# ---------------------------------------------------------------- web
# Her face for a browser tab, 16 to 32 px: cropped close to her eyes and
# brows (x, y and side, in the design's units), without their glow (a blur is
# mush that small), the brows drawn thicker, on her glass
FAVICON_CROP = (128, 130, 640)
FAVICON_BROW_W = 44


def favicon():
    x, y, side = FAVICON_CROP
    eyes = "".join(
        f'<rect x="{ex}" y="{T["eye_y"]}" width="{T["eye_w"]}" height="{F.EYE_HEIGHT}" rx="{T["eye_r"]}"/>'
        for ex in (T["eye_lx"], T["eye_rx"])
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x} {y} {side} {side}" width="32" height="32">\n'
        + DEFS.format(**T) + glass(F.FRAME, F.FRAME)
        + f'  <g fill="url(#ng-eye)">{eyes}</g>\n'
        + f'  <g fill="none" stroke-linecap="round" stroke-width="{FAVICON_BROW_W}">'
        + f'<path d="{BROW_L}" stroke="url(#ng-brow-l)"/><path d="{BROW_R}" stroke="url(#ng-brow-r)"/></g>\n'
        + "</svg>\n"
    )


def card(spec, w, h):
    """Her glass filling a w x h card, her face in the middle: a page's
    preview where it's shared."""
    k = h * 0.8 / T["frame"]
    half = T["frame"] / 2
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-labelledby="title">\n'
        f'  <title id="title">{spec["title"]}</title>\n'
        + DEFS.format(**T)
        + glass(w, h)
        + f'  <g id="icon" transform="translate({w / 2:g} {h / 2:g}) scale({k:g}) translate({-half:g} {-half:g})">\n'
        + spec["layers"] + features(spec["eye_h"])
        + "  </g>\n</svg>\n"
    )


def sized(svg, side):
    """`svg` drawn `side` px square."""
    return re.sub(r'width="[^"]*" height="[^"]*"', f'width="{side}" height="{side}"', svg, count=1)


def ico(pngs):
    """An .ico holding the PNGs as they are (`(side, bytes)` each), which
    every browser reads."""
    head = struct.pack("<HHH", 0, 1, len(pngs))
    offset, entries, data = 6 + 16 * len(pngs), b"", b""
    for side, png in pngs:
        entries += struct.pack("<BBBBHHII", side % 256, side % 256, 0, 0, 1, 32, len(png), offset + len(data))
        data += png
    return head + entries + data


# what's asked for at a fixed address, without a link (a browser's
# /favicon.ico, an iPhone's /apple-touch-icon.png, a shared page's preview),
# copied into each app's static folder: {folder: {name: source}}. The rest the
# apps import from here, under addresses that change with the artwork.
APP_ICONS = {
    "apps/web/static": {
        "favicon.ico": "icons/favicon.ico",
        "apple-touch-icon.png": "icons/png/neon-face-180.png",
        "og.png": "icons/png/neon-face-card.png",
    },
    # linked from the console's page itself (its HTML has nothing else before
    # its script runs), and served at its host's root by Bitty's server
    "apps/console/static": {
        "favicon.ico": "icons/favicon.ico",
        "favicon.svg": "icons/svg/neon-face-favicon.svg",
        "apple-touch-icon.png": "icons/png/neon-face-180.png",
    },
}


# ---------------------------------------------------------------- output
def rasterizer():
    """A command that renders an SVG to a PNG at its own size, through librsvg."""
    if shutil.which("rsvg-convert"):
        return lambda svg, png: ["rsvg-convert", "-o", png, svg]
    if shutil.which("magick"):
        # -strip drops the date chunks, so an unchanged icon renders to the same bytes
        return lambda svg, png: ["magick", "-background", "none", f"rsvg:{svg}", "-strip", "-depth", "8", png]
    sys.exit("PNGs need rsvg-convert (librsvg) or ImageMagick built with librsvg")


def write(folder, name, svg, render):
    """Write name.svg into folder/svg and its PNG into folder/png."""
    for kind in ("svg", "png"):
        (folder / kind).mkdir(parents=True, exist_ok=True)
    svg_path, png_path = folder / "svg" / f"{name}.svg", folder / "png" / f"{name}.png"
    svg_path.write_text(svg)
    subprocess.run(render(str(svg_path), str(png_path)), check=True)
    print("wrote", name)


if __name__ == "__main__":
    render = rasterizer()
    here = Path(__file__).parent
    for folder, specs in (("icons", ICONS), ("avatars", AVATARS)):
        for name, spec in specs.items():
            write(here / folder, name, build(spec), render)
            write(here / folder, f"{name}-transparent", build(spec, background=False), render)
    name = f"neon-face-{SCREEN['w']}x{SCREEN['h']}"
    write(here / "screens", name, build_screen(ICONS["neon-face"]), render)

    icons = here / "icons"
    write(icons, "neon-face-favicon", favicon(), render)
    write(icons, "neon-face-card", card(ICONS["neon-face"], 1200, 630), render)
    face = build(ICONS["neon-face"])
    for side in (16, 180, 192, 512):
        svg = icons / "svg" / f"neon-face-{side}.svg"
        svg.write_text(sized(favicon() if side == 16 else face, side))
        subprocess.run(render(str(svg), str(icons / "png" / f"neon-face-{side}.png")), check=True)
        svg.unlink()  # the same drawing as neon-face(-favicon).svg, only smaller
    pngs = [(side, (icons / "png" / name).read_bytes()) for side, name in ((16, "neon-face-16.png"), (32, "neon-face-favicon.png"))]
    (icons / "favicon.ico").write_bytes(ico(pngs))
    print("wrote favicon.ico")
    root = here.parent
    for folder, files in APP_ICONS.items():
        for name, source in files.items():
            shutil.copyfile(here / source, root / folder / name)
        print("copied the icons to", folder)
