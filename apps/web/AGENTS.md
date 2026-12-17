# bitty.cool — Bitty's Public Site (`apps/web`)

> **Keep this file current.** When structure, tooling or publishing rules change, update this document in the same change.
>
> Repo-wide rules (layout, voice, what may be public) are in the root [`AGENTS.md`](../../AGENTS.md); this file adds what is specific to the site. Paths below are relative to `apps/web/`.

## Project Overview

Website for **bitty.cool**, prerendered: the home page (Bitty's neon face on an LED panel, the mood picker, then what she is and does with her face on a drawn watch, the agents she works with, how it works, what's kept where, what you need, getting started, questions, and the credit) and the docs (the repository's `docs/*.md`, rendered at build under `/docs`). Built with **SvelteKit 2** + **Svelte 5** runes, plain scoped CSS.

The page explains Bitty to someone who has never heard of her and gets them installed. Its copy follows the root `AGENTS.md` ("Voice and Content Direction"): honest about what leaves the user's machines, nothing promised beyond what Bitty does, no private details.

The site does not draw the face. `packages/face` (Python) draws it for the desk panel and exports the same frames to `static/face/`, which the site plays, so the site shows the panel's own frames. The clock is the exception: its time is added up in the browser from exported parts (`player.ts`, mirroring `clock.py`), which match the panel's frames to within the tolerance `packages/face`'s clock test allows; only the Python side of that is tested. The export is 32×32, the desk panel's size, unless given `--size`; the site reads the size from `face.json`, so a larger export needs no site change. To change the face, change `packages/face` and export again (see its README); never edit `static/face/` by hand.

## Tech Stack

- **Framework:** SvelteKit 2 / Svelte 5 using runes (`$state`, `$derived`, `$effect`, `$bindable`, `$props`)
- **Styling:** scoped `<style>` blocks and the CSS custom properties in `src/routes/layout.css`, whose palette comes from Bitty's look (`design/brand/brand.css`, written by `packages/face`; see `design/README.md`)
- **Fonts:** Bitty's type (`design/README.md`, "Her type"): Atkinson Hyperlegible Next for text, Pixelify Sans 600 for titles (`h1`, `h2`) and Geist Mono for the `bitty --mood` prompt and commands, from `@fontsource-variable/atkinson-hyperlegible-next`, `@fontsource-variable/pixelify-sans` and `@fontsource/geist-mono`, imported in `src/routes/layout.css`; no web font from elsewhere
- **Docs:** `marked` renders `docs/*.md` at build (`src/lib/server/docs.ts`); nothing of it reaches the browser
- **Deployment:** Push to `main` deploys via Vercel, with the Vercel project's Root Directory set to `apps/web`

## MCP Tools

Svelte MCP server may be available with these tools. If available for a Svelte code change, use them:

1. **list-sections** — discover documentation sections
2. **get-documentation** — fetch relevant docs
3. **svelte-autofixer** — run on changed Svelte code until clean
4. **playground-link** — only if explicitly requested; do not use for local project files

If MCP tools are not available in the current toolset, use local checks (`npm run check`, `npm run lint`, `npm run build`) and inspect the diff manually.

## Architecture

```text
src/routes/+page.svelte          — The home page: face, mood prompt, intro, then the sections (agents, privacy, needs, get started, questions) and the footer with the credit
src/routes/+layout.svelte        — Global layout: each page's title, description, canonical URL and their Open Graph copies (from `title` and `description` in the page's data, else the site's), Speed Insights
src/routes/+layout.ts            — Prerender config: every page is prerendered
src/routes/layout.css            — Global styles and CSS variables, headings, `.lede`, `.button`, `.visually-hidden`
src/app.html                     — HTML shell, the share image (og:image) and JSON-LD
src/lib/site.ts                  — The repository's address, once (REPO), and what follows from it: releases (the watch APK), clone URL, links to files; the site's address and description
src/lib/icons.ts                 — Her icons from design/icons, imported so their addresses change with the artwork
src/routes/site.webmanifest/     — The web app manifest, prerendered, in her ink from brand.json
src/routes/sitemap.xml/          — The sitemap, prerendered: the home page, /docs and every doc

src/lib/server/docs.ts           — Reads ../../docs/*.md at build (import.meta.glob, ?raw) and renders it with marked: links to another doc become /docs/<name> (anchors as GitHub makes them, so #fragments carry over), any other repository path opens on GitHub (repoFile), wide tables scroll
src/routes/docs/                 — /docs (the list, in ORDER, then any other doc by name) and /docs/[slug] (one doc), with a header and the docs' list beside them; every doc in docs/ becomes a page (entries), so a new doc needs no site change

../../packages/face/player/player.ts — Loads the exported sheets; frame(mood, ms, at) gives a frame's pixels (shared with the console)
src/lib/components/PanelFace.svelte — Animation loop, LED painting, mood playlist, click reaction
src/lib/components/Watch.svelte  — A drawn round watch (strap, case, crown) playing the watch's own frames on its screen, each cell an LED, nothing outside the circle; loads them only once near the screen, pauses off screen, a still frame with reduced motion
src/lib/components/Features.svelte — What she does: a list of features, each showing a mood and a line on the watch; picked by hand, or one after another while visible and nobody has picked (never with reduced motion)
src/lib/components/HowItWorks.svelte — Who talks to whom (watch → her server on your machines → assistant, worker, coding agents, home; messages back by Web Push through the watch's push service, sealed for that watch), and what happens when you talk to her
src/routes/watch-face/[file]/    — Serves the watch's round export (../watch/app/src/main/assets/face, read from apps/web at build) as /watch-face/*, prerendered, so the site plays the watch's frames without a copy

static/face/                     — Exported by packages/face: face.json, one sheet of square tiles per mood, and the glass alone (glass.png)
static/favicon.ico, apple-touch-icon.png, og.png — Asked for at fixed addresses; copied by design/build_icons.py (APP_ICONS), never edit them here
```

The repository's address lives only in `src/lib/site.ts`. When it moves, change `REPO` there; the docs' own links to it are in `docs/`.

## How the face is played

`face.json` says where each frame is and how long it lasts. A mood is a loop of frames. The clock's time isn't known in advance, so it is exported in parts: the face with its eyes left out while the time shows, plus the light of every digit in every place, which `player.ts` adds on top. The clock's rules there (which face at night or on the hour, when the time shows) mirror `packages/face/src/bitty_face/clock.py`; a test there checks that the parts add up to the panel's frames, so change both together.

- Every mood loop starts and ends on the same neutral face, so moods follow one another without a jump.
- With `prefers-reduced-motion`, the face is drawn once per change, at the middle of the mood's loop.
- Her eyes follow the pointer (`PanelFace.svelte`) only near her: within 20% of the face's width around the panel (the picker under her too), not across the page. While it moves there, her moods hold: in `auto`, a mood whose eyes can't follow (happy's arcs, the hearts, sleepy eyes, the clock, thinking) fades in 300 ms to her open eyes (idle), and a following one (idle, surprised, listening, speaking) loops. Once the pointer stops for 1.5 s or goes, her eyes ease back to the middle and the mood she left carries on from its start, faded in the same way. A mood picked by hand is never changed: it follows only if it can. A poke reacts to the mood she was in (or had left to follow the pointer): a sleeping face wakes up surprised. At most 1.5 LEDs aside and 1 up or down on the 32×32 face; a tap or drag near her counts on a phone. The player moves what's drawn on the glass (`frame`'s `gaze`, with the export's `glass.png`), the brows half as far, as the face's own `look` does. One passive handler only notes where the pointer is; the frame loop reads it. Not with `prefers-reduced-motion`.
- Frames are capped at 30 fps; `requestAnimationFrame` pauses in hidden tabs.

## Theme

From Bitty's look (`design/brand/brand.css`, written by `packages/face`):

- `--color-accent`: `--bitty-violet-300` — lavender accent, active states
- `--color-cream`: `--bitty-violet-100` — text; `--color-faint` for secondary text
- `--color-dark`: `--bitty-ink` — background, the violet glass Bitty's face sits on
- Text: `--bitty-font-sans` (Atkinson); titles (`h1`, `h2`): `--bitty-font-display` (Pixelify Sans 600); smaller headings in Atkinson; the prompt and commands: `--bitty-font-mono` (Geist Mono)
- Surfaces: `--card` and `--border` from brand.css; an LED, lit (`--bitty-led`) or unlit (`--bitty-led-off`), marks what the watch shows and what a setup needs
- Her face itself never gets a frame or rim (root `AGENTS.md`); the watch's case in `Watch.svelte` is the device's, around its round screen
- The footer heart: `--bitty-pink-400`, glowing `--bitty-pink-600`; `theme-color`: her ink from `brand.json`, at build

## Commands

Run these in `apps/web/`:

```bash
npm run dev          # Dev server
npm run check        # Svelte/type checking
npm run lint         # Prettier and ESLint
npm run build        # Production build
npm run preview      # Preview production build
```

## File Naming Conventions

- Components: PascalCase (`PanelFace.svelte`)
- Rune-based utilities: kebab-case with `.svelte.ts` suffix when applicable

## Important Notes

- Svelte 5 runes only — avoid legacy `$:` reactive declarations and stores for new code.
- Use `dvh`, not raw `vh`, for mobile browser correctness.
- Internal links go through `resolve()` from `$app/paths`; links to other sites carry `rel="external noopener"` (the lint rule `svelte/no-navigation-without-resolve` checks both).
- Never copy `docs/*.md` into the site: render it. Other areas edit it, and the site picks it up at the next build.
- The site builds from `apps/web` with the rest of the repository beside it (it reads `docs/`, `design/`, `packages/face` and the watch's face export); Vercel's "include files outside the root directory" must stay on.
