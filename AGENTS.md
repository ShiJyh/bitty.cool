# Bitty — everything in one repository

> **Keep this file current.** When the layout, tooling or publishing rules change, update this document (and the nearest area `AGENTS.md`) in the same change.

Bitty is an assistant on the wrist with an LED face, self-hosted: a Wear OS app, the server it pairs with, and what that server connects to (Hermes or OpenClaw as the assistant, a GPU worker, OpenChamber, Claude Code and Codex, Home Assistant). It started as Avi's Hermes companion and a small desk robot that gives it a body, and is open source so anyone can run their own. This repository holds all of it: the apps, the deployment, the public site, the robot's hardware and its artwork. `docs/` is for the people who install it.

## Layout

```text
apps/
  web/              — bitty.cool, the public site (SvelteKit): Bitty's face on an LED panel. Own AGENTS.md.
  panel/            — Bitty's desk panel: scenes for a 32×32 iDotMatrix LED panel and the `bitty-panel` command (Python, uv)
  watch/            — Bitty on the wrist: a Wear OS assistant that pairs with a Bitty server, with Bitty's face (Kotlin, Compose, Gradle). Own AGENTS.md.
  server/           — Bitty's server, the hub: watches, the console's API, the connections, the night, the database (Python, uv, aiohttp). Own AGENTS.md.
  console/          — Bitty's console: its pages (SvelteKit, shadcn-svelte), which the server serves. Own AGENTS.md.
  worker/           — Bitty's worker, on an NVIDIA GPU: hearing, speaking, and the night's transcription with who said what (Python, uv, CUDA)
  hermes/           — Bitty's Hermes plugin (bitty): her tools and skills for Hermes, the runner of approved commands, and a Bitty tab in Hermes's dashboard showing the console (Python, loaded by Hermes)
  openclaw/         — Bitty's OpenClaw plugin (bitty): the same tools, Hermes's skills packaged for OpenClaw, and the runner of approved commands (TypeScript, loaded by OpenClaw's gateway). Own AGENTS.md.
  agent-hook/       — bitty-agent: the hook that brings Claude Code's and Codex's prompts to the watch while the user is away from the computer (one Python file, standard library only; also a Claude Code plugin)
deploy/             — Docker Compose and install.sh: how people run Bitty
docs/               — for the people who install Bitty: install, connections, the worker, configuration, architecture
packages/
  face/             — Bitty's face, once: its tokens, moods and clock, for a square screen of any size (Python, uv); the panel draws it, the site and the watch play its export
hardware/
  cad/              — FreeCAD model of the robot: bitty.FCStd, macros/, renders/
design/             — neon face artwork: build_icons.py generates the app icon (icons/), avatars for the accounts that send pings (avatars/) and the device screen art (screens/) from the face tokens; brand/brand.css, Bitty's look for every app (and other repositories), is written by packages/face
```

The root holds only these folders and repo-wide files (README, LICENSE, SECURITY.md, CONTRIBUTING.md, .dockerignore, and `.claude-plugin/marketplace.json`, which makes the repository Claude Code's marketplace for `apps/agent-hook`). Each area is self-contained: its own `package.json` or `pyproject.toml`, lockfile, `.gitignore`, `.gitattributes` and tool config live inside it.

Where new things go:

- A deployable or runnable app (mobile, desktop, device companion, service): `apps/<name>/`. Give it an `AGENTS.md` when it has rules of its own.
- Code shared between apps: `packages/<name>/`. Introduce a workspace or build tool only when something is actually shared.
- Robot hardware (electronics, enclosure, BOM): `hardware/<area>/`. Device firmware: `firmware/`.
- Bitty's face is her eyes and brows on her violet glass (the dark fill with its gloss and sweep, filling the whole screen), nothing around them: no frame, rim or sparkle, on any screen, icon or art. A screen shape the square layout doesn't suit (the watch's round one) gets its own export layout in `packages/face` rather than a box around the square.
- Artwork used by more than one area: `design/`. The face's colours and shapes are `packages/face/src/bitty_face/tokens.py`: the panel, the site's and the watch's exports and `design/build_icons.py` all read them, so change them there, never in a copy.

Each area keeps its own README for humans. Read the area's README and `AGENTS.md` before changing it.

## Tooling

- The site, the console and the OpenClaw plugin are standalone npm projects: run `npm install` (`npm ci` for the console and the plugin) and their scripts inside `apps/web/`, `apps/console/` and `apps/openclaw/`.
- `apps/agent-hook/` is one script with no dependencies: `python3 -m unittest discover -s tests` inside it. Keep it to the standard library and Python 3.9, so it runs wherever Claude Code and Codex do.
- `apps/panel/`, `apps/server/`, `apps/worker/`, `apps/hermes/` and `packages/face/` are uv projects: `uv sync`, `uv run pytest` inside each. The panel depends on the face package by path. `apps/worker` needs an NVIDIA GPU to run (its tests don't). The server's image builds from the root (`apps/server/Dockerfile`), the worker's from its folder; `deploy/compose.yml` runs the released images, and `deploy/compose.build.yml` builds both from the checkout instead.
- A change to how Bitty is installed, configured or connected updates `docs/` in the same change.
- What the watch records in the background, and its transcripts, are the user's and other people's conversations: never commit, log or print them, and keep them out of anything synced to Git. The one exception is Hermes's day note (the plugin's `day` skill), kept in Bitty's database: a summary of the day, quoting only where the exact words matter, never the transcript itself.
- After changing the face, run `uv run bitty-face-export ../../apps/web/static/face` and `uv run bitty-face-export ../../apps/watch/app/src/main/assets/face --round` in `packages/face/` and commit the result, and after changing a colour `uv run bitty-face-palette` (Bitty's look: `design/brand/brand.css`, the watch's palette and Hermes's dashboard theme; see `design/README.md`); its tests fail while any copy is stale.
- The watch app is a Gradle project: run `./gradlew` inside `apps/watch/` with JDK 21 and the Android SDK (see its README).
- `design/build_icons.py` runs with plain `python3`, no Python dependencies (it reads the face tokens, which have none); it renders each SVG's PNG with `rsvg-convert` or ImageMagick (librsvg), into the `svg/` and `png/` folders next to each other.
- The CAD model needs FreeCAD 1.1; see `hardware/cad/README.md`.
- Large binaries go in Git LFS, with the patterns in that area's own `.gitattributes`.

## Voice and Content Direction

Everything public (the site, app copy, store listings, manga) speaks as current **Hermes Bitty**: persistent, grounded, useful, and story-arc-driven.

- The tone is compact, grounded, a little alive, and ⚡-coded.
- Avoid pretending to be literally human. Prefer persistent-assistant language: memory, skills, scripts, queues, cron jobs, and continuity as maintenance.
- Do not expose private operational details, secrets, personal context, or private chat content in anything public.
- Public copy may mention Avi as the human/builder behind Bitty, but keep it high-level and respectful.
- Keep public copy honest: no daily-content promises, no private details, no overclaiming personhood.

## Important Notes

- This code is meant to be open-sourced: name things by their role, never by one deployment's machines, hosts, people, paths or addresses. Bitty's server, the speech server, the GPU host, the laptop running OpenChamber; the user, not a name. What one deployment needs (addresses, a vocabulary, a default URL) comes from configuration, and its notes live with the deployment, outside this repo. Tests use example names and documentation address ranges. It's a global product too: nothing tied to one country or its languages (locales, voices, words, time zones) unless it comes from the user's own settings or the deployment's configuration. The public site and its copy may credit the builder (see Voice and Content Direction).

- Do not commit local credentials, tokens, `.env` files, generated caches (`.svelte-kit`, build output) or `node_modules`.
- The robot's ear prongs are decorative and must never be real mains prongs or carry current.
