# Design

Bitty's neon face: her eyes and brows on violet glass, with no frame around
them. `build_icons.py` generates everything here from the face's colour tokens
and shapes in `packages/face/src/bitty_face/tokens.py`, which the panel and the
site share:

```sh
python3 design/build_icons.py
```

- `icons/`: her face, 1200 px, with and without background: the app icon; and
  for the web: `neon-face-favicon` (her features cropped close, without glow,
  for a 16 to 32 px tab), `favicon.ico` (16 and 32 px), the face at 16, 180,
  192 and 512 px, and `neon-face-card`, the 1200×630 preview where a page is
  shared. The site imports these (`src/lib/icons.ts`, so their addresses
  change with the artwork) and the console its manifest's two; what's asked
  for at a fixed address (the site's `/favicon.ico`, `/apple-touch-icon.png`
  and preview) and the console's page icons, linked from its HTML before any
  script, the script copies into their `static/` (`APP_ICONS`): never edit
  those copies
- `avatars/`: Bitty as someone else, profile pictures for the accounts and
  services that send pings: `neon-penguin`, Bitty as a penguin
- `screens/`: the face at the robot display's 320×240 resolution

Each of these keeps the artwork twice: `svg/` holds the source and `png/` the
same picture rendered at its own size, for places that take no SVG. The script
renders the PNGs through librsvg, so it needs `rsvg-convert` or ImageMagick
built with librsvg (`magick -list format | grep RSVG`). Commit both together.

## Bitty's look: `brand/brand.css`, and its copies

Her look is defined once, in `packages/face` (`tokens.py` for her colours,
`palette.py` for the rest), and written out for everything that wears it, so
nothing about it is defined twice. After changing either, write it all again
and commit what changed (that package's tests fail while any of it is stale):

```sh
cd packages/face && uv run bitty-face-palette
```

It writes:

- `design/brand/brand.css`, for any app, Svelte or not: plain CSS custom
  properties, no build needed to read it:
  - her palette: `--bitty-ink`, `--bitty-violet-100` to `-800`,
    `--bitty-cyan-100` and `-200`, `--bitty-glow-blue`, and her heart eyes'
    `--bitty-pink-200` to `-600`;
  - her type: `--bitty-font-sans` (Atkinson Hyperlegible Next),
    `--bitty-font-display` (Pixelify Sans, pixels like her LED panel's, for a
    wordmark, titles, big figures and dates; `.bitty-display` sets it at her
    weight) and
    `--bitty-font-mono` (Geist Mono);
  - the light on her glass behind a page: `--bitty-backdrop` (a background
    image), or `class="bitty-backdrop"` on `<body>`, fixed behind everything;
  - an LED, lit (`--bitty-led`: on, live or waiting on the user) and unlit
    (`--bitty-led-off`);
  - shadcn's colours (`--background`, `--primary`, `--sidebar`, …, `--radius`),
    dark only, as her console maps them: a shadcn-svelte app with Tailwind 4
    keeps its `@theme inline` block and imports this in place of its own `:root`.
- `design/brand/brand.json`, her palette as values with the same version, for
  what can't read CSS variables (the site's `theme-color`, a build script).
- `apps/watch/…/Palette.kt`, her palette for the watch (`Colours.kt` there
  names what the watch uses, and its own surfaces).
- `apps/hermes/dashboard/bitty-theme.yaml`, a theme for Hermes's dashboard
  (see `apps/hermes/README.md`).

Who wears it: the console (all of it), the site (its palette, type and heart),
the watch, Hermes's dashboard, the desk panel (from
the tokens directly).

### Her type: which face where

Every page, app and theme that wears her look sets its text the same way:

- **Pixelify Sans, weight 600** (`.bitty-display`, `--bitty-font-display`):
  a wordmark, page titles, hero headlines, a big figure standing on its own,
  and a date set as a heading. Nothing smaller than a heading, and never body
  text.
- **Atkinson Hyperlegible Next** (`--bitty-font-sans`): everything else, body
  text, labels, buttons, captions, a site's credit line.
- **Geist Mono** (`--bitty-font-mono`): what reads like code or a terminal: a
  command, an address to type, a prompt like bitty.cool's `bitty --mood`.
- **Figures in a column** (a table, a list of times or counts): Atkinson with
  `font-variant-numeric: tabular-nums`, never Pixelify Sans, which has no
  tabular figures.

Load only the faces a page uses.

### Using Bitty's brand elsewhere

Take `design/brand/brand.css` whole: import it before your own styles, and use
its properties rather than her colours' values. Its first line names its
version, a digest of everything in it, so a repository that keeps a copy can
check it's current by comparing the whole file with bitty.cool's (fail CI when
they differ, and refresh it from there). Never edit a copy: change
`packages/face` here.

Load the fonts yourself, from npm (`@fontsource-variable/atkinson-hyperlegible-next`,
`@fontsource-variable/pixelify-sans`, `@fontsource/geist-mono`) or Google Fonts
(`Pixelify+Sans:wght@400..700` for her display face); the family names in
`brand.css` match both. Pixelify Sans has no tabular figures (its 1 is
narrower), so figures set in it don't line up in a column: keep those in the
sans or the mono. Keep the path, `design/brand/brand.css`:
other repositories read it there.

The same tokens colour the CAD model. If the display size or `art_frame` changes
in `hardware/cad`, update `SCREEN` in `build_icons.py` to match.
