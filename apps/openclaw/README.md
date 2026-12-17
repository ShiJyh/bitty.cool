# Bitty's OpenClaw plugin: `bitty`

OpenClaw's side of Bitty, as [apps/hermes](../hermes) is Hermes's. Loaded by the
[OpenClaw](https://github.com/openclaw/openclaw) gateway, it connects to Bitty's server
(`apps/server`) and gives OpenClaw:

- **Tools**, the same as Hermes's, by the same names:
  - `bitty_watch_message`: a message on the user's watches.
  - `bitty_propose_command`: an instant voice command, for the user to approve.
  - `bitty_name_voice`: names a voice the watch heard, on the user's word.
  - `bitty_days`, `bitty_day` and `bitty_day_note`: the days the watch heard, a page at a time,
    and a note on one, shown on the console.
  - `openchamber_projects`, `openchamber_sessions`, `openchamber_read`, `openchamber_send`,
    `openchamber_start`, `openchamber_waiting` and `openchamber_answer`: OpenChamber, the user's
    coding agents, offered only while Bitty's server has OpenChamber connected (asked every half
    minute).
- **Skills**: `bitty-watch`, `bitty-commands` and `bitty-day`, which say when and how. They are
  Hermes's skills (`apps/hermes/skills`), copied in when the plugin is built and named `bitty-…`,
  since OpenClaw keeps one list of skills for everyone.
- **Instant commands**: when the user says one they approved, Bitty's server hands it here, and it
  runs where the gateway runs, as its user, for at most 30 seconds (`src/runner.ts`). It gets a
  plain environment (`PATH`, `HOME`, the locale and the session's sockets), never the gateway's,
  which holds its providers' keys; `commandEnv` (or `BITTY_COMMAND_ENV` in the gateway's
  environment) lists more names to pass.
- **How to answer on a wrist**: the watch's own conversations (`bitty-watch-…` sessions) get
  `watchStyle` added to the system prompt: one or two short spoken sentences first, details
  after a blank line. Set it to `""` to add nothing. This hook is why the plugin asks for
  conversation access (`contracts.conversationAccess: ["read"]`); it reads nothing but the
  session's key.

The plugin can't approve anything: approving a tool, a workflow or a command, and giving a
secret, stay the user's, on the watch or in OpenChamber. Bitty's server refuses them to the
connector's token whatever a tool is asked.

The watch's conversations themselves don't go through this plugin: Bitty's server talks to the
gateway directly (`apps/server/src/bitty_server/openclaw.py`). [docs/connections.md](../../docs/connections.md)
says how to set up both.

## Install

Built and tested against OpenClaw 2026.12.14, whose plugin API is still experimental: another
version may need changes here.

```sh
npm ci && npm pack                    # here, in apps/openclaw: bitty-openclaw-plugin-1.0.0.tgz
openclaw plugins install npm-pack:./bitty-openclaw-plugin-1.0.0.tgz --force --accept-capabilities
openclaw config set plugins.entries.bitty.config.serverUrl https://bitty.example.org
openclaw config set plugins.entries.bitty.config.connectorTokenFile /path/to/connector_token
```

- `serverUrl`: Bitty's `https://` address, or `http://127.0.0.1:8650` when the gateway runs on
  the same machine. Plain HTTP to another machine is refused: the plugin runs the commands the
  server hands it.
- `connectorTokenFile`: a file holding the connector's token, which `bitty-server
  connector-token` prints. `BITTY_SERVER_URL` and `BITTY_CONNECTOR_TOKEN_FILE` in the gateway's
  environment work too.

`--force` is OpenClaw's acknowledgement of a package from outside ClawHub;
`--accept-capabilities` approves the conversation access above. The gateway picks up the
plugin and its settings without a restart. `openclaw plugins inspect bitty --runtime` shows
what loaded.

## Files

- `src/index.ts`: the entry OpenClaw loads: the tools, the runner's service and the hook. It is
  the plain object OpenClaw's `definePluginEntry` returns, so neither the build nor the tests
  need OpenClaw itself.
- `src/server.ts`: Bitty's server's connector routes.
- `src/runner.ts`: runs the approved commands the server hands over.
- `src/tools.ts`: the tools.
- `scripts/skills.mjs`: copies Hermes's skills into `skills/` at build.
- `openclaw.plugin.json`: the manifest: the tools, the skills, the settings.

```sh
npm ci
npm run check   # types
npm test        # builds, then the tests against a stand-in server; no OpenClaw needed
```
