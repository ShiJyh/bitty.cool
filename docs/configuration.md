# Configuration

Bitty's server is set up entirely by environment variables (`deploy/.env`
with Docker Compose). A secret is never in a variable itself: the variable
names a file holding it. Paths are as the server sees them; in the compose
file's container, `deploy/data/server/` is `/data`.

Each connection is optional: leave its variables empty and it's simply not
offered. `bitty-server doctor` checks what's set.

## The server

| Variable | Default | What it is |
|---|---|---|
| `BITTY_PUBLIC_URL` | none (the doctor asks for it) | The `https://` address the watch and the console use. |
| `TZ` | the system's (the doctor asks for it) | The time zone the days and the night follow, such as `Europe/Berlin`. The doctor checks it's one this machine knows: a misspelt zone isn't an error anywhere else, the clock just reads UTC. |
| `BITTY_HOST`, `BITTY_PORT` | `0.0.0.0`, `8650` | Where the server listens. `127.0.0.1` when the HTTPS in front of it (Caddy, a Cloudflare tunnel) runs on the same machine, as `install.sh` sets it for those: then nothing else reaches the server's plain HTTP. `0.0.0.0` (every address) only for a proxy on another machine. |
| `BITTY_STATE_DIR` | `state` (`/data/state` in the image) | Paired watches, settings, commands, the console's sessions (their digests), the connector's and the dashboard's tokens, with OpenClaw, Bitty's device key and token there, and `push_key.pem`, the key the server signs its pushes with (made at first start; delete it and every watch registers again when Bitty next opens on it). |
| `BITTY_AMBIENT_DIR` | the state folder's `ambient/` (`/data/ambient` in the image) | What the watches recorded, until the night, and each voice's sample. Recordings of people: keep it out of backups that leave your network. |
| `BITTY_DATABASE_URL_FILE` | none | A file holding the PostgreSQL connection string (`postgresql://user:password@host:port/database`). Without it, no listening all day, voices or days. |
| `BITTY_CONSOLE_PASSWORD_FILE` | none | The console's password, as a hash; `bitty-server password` sets it. Without it, no one can log in. |
| `BITTY_TRUSTED_PROXIES` | none | The reverse proxies in front of the server, as CIDRs. Only they may say who's behind them, for the login limits and pairing. |
| `BITTY_CLIENT_ADDRESS_HEADER` | `X-Forwarded-For` | The header they say it in; `CF-Connecting-IP` behind Cloudflare. |
| `BITTY_PUSH_HOSTS` | `fcm.googleapis.com` | The push services a watch may register its Web Push endpoint at, comma-separated hosts (`host:port` for a port other than 443). Google's, through Play services on the watch, is the default; add a UnifiedPush distributor's server, such as a self-hosted ntfy, for a watch without Play services. The server posts only to these, over HTTPS, and never follows a redirect, so a watch can't make it post into your network. |

## Docker Compose

Read by `docker compose` from `deploy/.env`, not by the server:

| Variable | Default | What it is |
|---|---|---|
| `COMPOSE_PROFILES` | none | What runs besides the server and its database, comma-separated: `worker` (the worker on this machine's NVIDIA GPU), `caddy` (HTTPS on your own domain) or `tunnel` (a Cloudflare Tunnel, no ports opened). |
| `BITTY_DOMAIN` | none | For `caddy`: the domain in `BITTY_PUBLIC_URL`, which Caddy gets a certificate for. |
| `BITTY_VERSION` | the checkout's release | Another release's images, such as `1.0.1`. Updating is checking out its tag and running `./install.sh`, which needs nothing here. |
| `COMPOSE_FILE` | `compose.yml` | `compose.yml:compose.build.yml` builds the server and the worker from the checkout instead of pulling the released images, for working on them. |
| `BITTY_DATABASE_PORT` | `5433` | The host's port for the database, on `127.0.0.1` only: the server reaches it there, as it runs on the host's network. |
| `BITTY_WORKER_PORT` | `8660` | The host's port for the `worker` profile's worker, on `127.0.0.1` only (what travels there is speech): `BITTY_WORKER_URL`'s port. A worker on another machine runs from its own folder ([worker.md](worker.md#running-it)). |

The `tunnel` profile's token is a secret, so it isn't in `.env`: `install.sh`
keeps it in `deploy/data/tunnel/token.env` (`TUNNEL_TOKEN=…`, readable by
you alone), which only the tunnel's container reads.

## Connections

| Variable | What it is |
|---|---|
| `BITTY_ASSISTANT` | The assistant the watch talks to: `hermes` or `openclaw`, one at a time, or `none` (whatever else is set up). Unset, whichever of the two is set up; with both set up, it must say which. |
| `BITTY_HERMES_URL`, `BITTY_HERMES_KEY_FILE` | Hermes's API server, and its `API_SERVER_KEY`. |
| `BITTY_OPENCLAW_URL` | OpenClaw's gateway, `ws://host:18789` (or `wss://`; `http(s)://` works too). |
| `BITTY_OPENCLAW_TOKEN_FILE` | The gateway's token (`gateway.auth.token`), only to pair: `bitty-server openclaw-pair` signs in with it once, and the server uses the device token OpenClaw gives it from then on ([connections.md](connections.md#openclaw-the-assistant)). |
| `BITTY_OPENCLAW_AGENT` | The OpenClaw agent the watch talks to; `main` unless set. |
| `BITTY_WORKER_URL`, `BITTY_WORKER_TOKEN_FILE` | The worker, and the token you gave it. |
| `BITTY_JUDGE_URL`, `BITTY_JUDGE_MODEL`, `BITTY_JUDGE_KEY_FILE` | The night's judge, until the console sets a list ([worker.md](worker.md#the-nights-judge)): an OpenAI-compatible endpoint such as `http://host:8080/v1`, the model to ask, and its key if it needs one. |
| `BITTY_OPENCHAMBER_URLS` | OpenChamber's addresses, comma-separated, tried in order. |
| `BITTY_OPENCHAMBER_TOKEN_FILE` | A client token made in OpenChamber. |
| `BITTY_OPENCHAMBER_SSH` | `user@host` of the computer OpenChamber runs on, for typed secrets when OpenChamber has no HTTPS address, and to tell finished sessions only while its screen is locked. Over SSH, a secret goes to OpenChamber on that computer's loopback, at the port of the first address in `BITTY_OPENCHAMBER_URLS` (80 when it names none), so list its own `http://host:port` first. Whether the screen is locked is asked of `loginctl`: a computer without it (macOS) always counts as locked, and every finished session is told. The server's key and the hosts it trusts are in `data/server/ssh` (its `~/.ssh`). |
| `BITTY_HOME_ASSISTANT_URL`, `BITTY_HOME_ASSISTANT_TOKEN_FILE` | Home Assistant, and a long-lived access token. |
| `BITTY_MACHINES_FILE` | Machines the watch can wake and ask after ([connections.md](connections.md#machines-to-wake)). A machine's magic packet goes to `255.255.255.255`, which reaches the server's own network; give it `"broadcast": "192.0.2.255"`, its network's broadcast address, when it's on another one. |

Hermes's plugin has its own two settings, in Hermes's environment:
`BITTY_SERVER_URL` and `BITTY_CONNECTOR_TOKEN` (or `BITTY_CONNECTOR_TOKEN_FILE`).
OpenClaw's plugin has the same two in its own settings
(`plugins.entries.bitty.config`): `serverUrl` and `connectorTokenFile`, and
`commandEnv` and `watchStyle` ([apps/openclaw](../apps/openclaw/README.md)).
The worker's are in [worker.md](worker.md#running-it).

## Settings kept by the server

Changed on the console (or the watch), not in the environment:

- **The watch's**: speak replies, follow-ups, listen all day, her names and
  answering to them, only my voice, a second language, where Bitty hears and
  speaks (the worker or the watch) and each one's voice in each language, the
  watch's pages in order, and the pause. Shared by every paired watch.
- **Computers** whose Claude Code and Codex ask on the watch: each one's
  name and its token's digest, in the state folder's `computers.json`
  (Settings → Computers; [connections.md](connections.md#claude-code-and-codex)).
  The hook's own settings are on each computer, in
  `~/.config/bitty/agent.json` ([apps/agent-hook](../apps/agent-hook/README.md#settings)).
- **Listening**: how many days of transcripts are kept (30 unless set), when
  the night runs (04:30 unless set), the languages spoken around you
  (`en` unless set), and the night's judges, in order (the environment's
  `BITTY_JUDGE_*` until set). A judge's key typed on the console is kept in
  the state folder's `judge_keys.json`, readable by the server alone.

## Commands

```sh
bitty-server                  # run the server
bitty-server doctor           # what's set up, and whether each part answers
bitty-server password         # set the console's password
bitty-server connector-token  # the token Hermes's plugin connects with
bitty-server dashboard-token  # the token Hermes's dashboard shows the console with
bitty-server import-notes DIR # keep day notes from files named YYYY-MM-DD.md
```

With Docker Compose, prefix them with `docker compose exec server`.
