# Bitty's Hermes plugin: `bitty`

Hermes's side of Bitty. Loaded by the [Hermes Agent](https://github.com/NousResearch/hermes-agent)
gateway, it connects to Bitty's server (`apps/server`) and gives Hermes:

- **Tools** (toolset `bitty`):
  - `bitty_watch_message`: a message on the user's watches.
  - `bitty_propose_command`: an instant voice command, for the user to approve.
  - `bitty_name_voice`: names a voice the watch heard, on the user's word.
  - `bitty_days`, `bitty_day` and `bitty_day_note`: the days the watch heard, a page at a time,
    and Hermes's note on one, shown on the console.
  - `openchamber_projects`, `openchamber_sessions`, `openchamber_read`, `openchamber_send`,
    `openchamber_start`, `openchamber_waiting` and `openchamber_answer`: OpenChamber, the user's
    coding agents. Hermes is offered these only while Bitty's server has OpenChamber connected:
    it asks the server (`/v1/connector/connected`) before offering them and keeps the answer for
    about half a minute, so a server that was down when Hermes started brings them once it's up.
- **Skills**: `bitty:watch`, `bitty:commands` and `bitty:day` (`skills/`), which say when and how.
  For the morning digest, ask Hermes to schedule it, for example "every morning at 7, follow the
  bitty:day skill for yesterday".
- **Instant commands**: when the user says one they approved, Bitty's server hands it here, and
  it runs where Hermes runs, as Hermes's own user, for at most 30 seconds (`runner.py`). It gets a
  plain environment (`PATH`, `HOME`, the locale and the session's sockets), not Hermes's, which
  holds its providers' keys; `BITTY_COMMAND_ENV` in Hermes's environment lists more names to pass
  (comma-separated).
- **A Bitty tab in Hermes's dashboard** (`dashboard/`): Bitty's console, signed in by the
  dashboard, with no second password (see below).
- **Bitty's theme for the dashboard** (`dashboard/bitty-theme.yaml`): her ink, violet and type
  around the tab, written from Bitty's look (`packages/face`, never by hand).

The plugin can't approve anything: approving a tool, a workflow or a command, and giving a
secret, stay the user's, on the watch or in OpenChamber. Bitty's server refuses them to the
connector's token whatever a tool is asked, so a misled model can't get around it.

## Install

1. Copy this folder to `~/.hermes/plugins/bitty` where Hermes runs, and enable it
   (`hermes plugins enable bitty`).
2. Give Hermes two settings in its environment (`~/.hermes/.env`):
   - `BITTY_SERVER_URL`: Bitty's `https://` address, or `http://127.0.0.1:8650` when Hermes runs on the same
     machine. Plain HTTP to another machine is refused: the plugin runs the commands the server hands it.
   - `BITTY_CONNECTOR_TOKEN_FILE`: a file holding the connector's token, which
     `bitty-server connector-token` prints. `BITTY_CONNECTOR_TOKEN` works too.
3. Restart Hermes. `hermes plugins validate <folder>` checks the plugin against the Hermes that
   runs it.
4. For the dashboard's Bitty tab, give the dashboard `BITTY_DASHBOARD_FILE`, in its own
   environment: a file of its own (not one the agent can write) holding
   `{"url": "<Bitty's address>", "token": "<what bitty-server dashboard-token prints>"}`.
   Restart the dashboard.
5. For her theme, copy `dashboard/bitty-theme.yaml` to `~/.hermes/dashboard-themes/bitty.yaml`
   and choose **Bitty** among the dashboard's themes. A plugin can't bring a theme of its own:
   Hermes reads them only from that folder. The theme puts her light behind the page through a
   class of the dashboard's (`.bg-background-base`); if an update renames it, the page is plain ink.
   Its fonts load from Google Fonts, as Hermes's own themes' do.

## The dashboard's Bitty tab

Hermes's dashboard shows Bitty's console in a tab of its own, behind the dashboard's login:

- `dashboard/manifest.json` declares the tab (`/bitty`), its script and its API.
- `dashboard/dist/index.js`, plain JavaScript with no build, frames `/api/plugins/bitty/console/`:
  the dashboard's own origin, so no cookie of Bitty's is needed (a third-party one would be).
- `dashboard/plugin_api.py` is mounted by the dashboard under `/api/plugins/bitty/`, behind its
  login. It proxies `console/…` to the console Bitty's server builds for this path
  (`/hermes/console/`), and `v1/console/…` to the console's API with the dashboard's token, which
  signs in on Bitty's server for whoever the dashboard let in. Only what the console needs passes
  each way; a change still needs the console's own header, which only its page sends.

The dashboard's token can do anything the console can, approving commands included, which the
connector's token never may. Bitty's address and the token come from one file of the
dashboard's (`BITTY_DASHBOARD_FILE`), not from Hermes's `.env`: the agent can write that, and
it overrides the dashboard's own environment, so an address there could send the token
elsewhere. Whoever can change this plugin's code or that file can use the token; on a host where
the agent has a shell, so can it.

The tab signs in only behind the dashboard's sign-in (it has one whenever it's reachable from
another machine). On a dashboard that only listens on its own machine, with no sign-in, the tab
doesn't show: every route there wants the dashboard's session header, which a frame can't send
(and any program on that machine could reach the routes). Under `plugins.isolation: host` the
plugin's routes run in Hermes's plugin host, which has no sign-in of its own, so the tab stays
unsigned. The tab needs the dashboard at its address's root (not behind a path prefix), and shows
the same Bitty under every Hermes profile: Bitty's address and token are the dashboard's, not a
profile's. Pairing a watch in the tab names Bitty's own address (`BITTY_PUBLIC_URL` on Bitty's
server); without it, pair from the console at Bitty's own address.

What a Hermes update could break: the dashboard plugin manifest (`dashboard/manifest.json`), the
`/api/plugins/<name>/` path it mounts a plugin's API under (the console is built for
`/api/plugins/bitty/console`, `apps/console` `package.json`), `window.__HERMES_PLUGIN_SDK__.React`
and `window.__HERMES_PLUGINS__.register`, the `router` the dashboard imports from
`plugin_api.py`, and `app.state.auth_required`, which says the dashboard has its sign-in (renamed,
the tab stays unsigned). Built against Hermes v0.23.4.

## Files

- `__init__.py`: the tools and `register`, Hermes's entry point.
- `client.py`: Bitty's server's connector routes.
- `runner.py`: runs the approved commands the server hands over.
- `skills/`: the skills Hermes reads. OpenClaw's plugin (`apps/openclaw`) packages these same files
  at its build, so a change here is a change there.
- `dashboard/`: the dashboard's Bitty tab.

```sh
uv run pytest      # against a stand-in server; no Hermes needed
uv run ruff check
```
