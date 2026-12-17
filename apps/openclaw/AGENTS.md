# Bitty's OpenClaw plugin (`apps/openclaw`)

> **Keep this file current.** Repo-wide rules are in the root [`AGENTS.md`](../../AGENTS.md); the connector's API and its security are `apps/server`'s ([`AGENTS.md`](../server/AGENTS.md)). Paths are relative to `apps/openclaw/`.

- **The same plugin as Hermes's** (`apps/hermes`): the same tools by the same names and descriptions, over the same connector routes, the same runner rules. A change to one is made to the other in the same change; `test/plugin.test.mjs` fails when the tool lists differ.
- **The skills are written once, in `apps/hermes/skills`.** `scripts/skills.mjs` copies them into `skills/` at build (gitignored, packed), named `bitty-<name>`. Never edit or commit a copy here; the tests fail when the built copy differs from the source.
- **OpenClaw's plugin API is experimental.** The entry (`src/index.ts`) is the plain object `definePluginEntry` returns, with the part of the API it uses typed by hand: no OpenClaw import, so the build and the tests stay small. Check a change against a real gateway (`openclaw plugins install npm-pack:…`, `openclaw plugins inspect bitty --runtime`), and say in the README which OpenClaw version it was built against (`package.json`'s `openclaw.build`).
- **What only the user may do** stays out of here: the plugin never approves, never gives a secret, and never asks for more than conversation read access (the `before_prompt_build` hook that adds `watchStyle` to the watch's sessions). A new capability OpenClaw asks consent for needs a reason in the README.
- **The runner** (`src/runner.ts`) mirrors `apps/hermes/runner.py`: `sh -c` in its own process group, a plain environment (never the gateway's), at most 30 s, 4 KB of output a stream, a long poll that never stops on one bad round. Plain HTTP only to a server on this machine (`src/server.ts`); a redirect is refused.
- No runtime dependencies: Node's own `fetch` and `child_process`. Tools' parameters are plain JSON Schemas.
- `npm run check` and `npm test` before changing it.
