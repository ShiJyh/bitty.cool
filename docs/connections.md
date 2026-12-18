# Connect Bitty to what you have

Bitty's server works alone: the watch pairs, Bitty runs her commands and
messages reach the watch. Each connection below adds something, and each is
optional. After changing `deploy/.env` or a secret's file, run `./install.sh`
in `deploy/` again: it starts what changed, restarts the server (which reads
some files only as it starts) and runs `bitty-server doctor` to see it
answer. The console's **Now** page shows what's connected, and the watch shows
only what is.

Secrets go in files under `deploy/data/server/secrets/` (inside the server's
container, `/data/secrets/`), never in `.env` itself. Make each one readable
by you only: `chmod 600`. A connection's address in `.env` is a line install.sh
may have written empty, for none: change that line rather than adding another.

## Hermes: the assistant

With [Hermes Agent](https://github.com/NousResearch/hermes-agent), anything you
say that isn't a command goes to Hermes, and Bitty speaks its answer. Hermes
can also message your watch, propose instant commands, name the voices the
watch heard, and keep a note on each day.

Two connections, one each way:

1. **Bitty → Hermes**: the watch's conversations go through Bitty's server to
   Hermes's API server, with Hermes's own key, which never reaches the watch.
   Enable Hermes's API server (`API_SERVER_ENABLED=true` and an
   `API_SERVER_KEY` in Hermes's `.env`). It listens on its own machine only
   unless told otherwise: when Hermes runs elsewhere, also set
   `API_SERVER_HOST` to an address of that machine Bitty's server can reach
   (on your private network, not the internet). Then in `deploy/.env`:

   ```sh
   BITTY_HERMES_URL=http://<hermes-host>:8642
   BITTY_HERMES_KEY_FILE=/data/secrets/hermes_key
   ```

   and put the `API_SERVER_KEY` in `data/server/secrets/hermes_key`.

2. **Hermes → Bitty**: Bitty's Hermes plugin (`apps/hermes`). Copy that folder
   to `~/.hermes/plugins/bitty` where Hermes runs, enable it
   (`hermes plugins enable bitty`), put the connector's token in a file of
   its own, readable by Hermes's user only:

   ```sh
   docker compose exec server bitty-server connector-token
   ```

   and add to Hermes's `.env`:

   ```sh
   BITTY_SERVER_URL=https://bitty.example.com   # Bitty's address
   BITTY_CONNECTOR_TOKEN_FILE=<that file>
   ```

   The plugin runs the commands Bitty's server hands it, so it talks to the
   server only over HTTPS, or plain HTTP on the same machine:
   `http://127.0.0.1:8650` when Hermes runs on Bitty's machine outside a
   container. Hermes in a container of its own can't reach that address;
   give it Bitty's `https://` address.

   Restart Hermes. The console's Now page shows **Hermes's plugin** lit once
   it has connected.

3. **Bitty in Hermes's dashboard**, optional: the plugin adds a Bitty tab to
   Hermes's dashboard that shows this console, signed in by the dashboard, so
   there's no second password. Give the dashboard a file of its own, named by
   `BITTY_DASHBOARD_FILE` in its own environment, holding Bitty's address and
   the token this prints, and restart the dashboard:

   ```sh
   docker compose exec server bitty-server dashboard-token
   ```

   ```json
   {"url": "https://bitty.example.com", "token": "<the token>"}
   ```

   The token can do all the console can, approving commands included: keep the
   file out of Hermes's `.env` and anywhere the agent can write. The tab needs
   the dashboard's sign-in (it has one whenever it's reachable from another
   machine). The console at Bitty's own address stays as it is.

The plugin can't approve anything: approving a tool or a workflow, and giving a
secret, stay yours, on the watch. Bitty's server refuses them to the plugin's
token whatever Hermes is told.

For a morning digest of what the watch heard, ask Hermes to schedule it, for
example: "every morning at 7, follow the bitty:day skill for yesterday".

How Hermes should answer a wrist is Hermes's own setting: in its
`config.yaml`, `platform_hints.api_server.append` with something like "Answer
in one or two short spoken sentences first; details after a blank line."

## OpenClaw: the assistant

[OpenClaw](https://github.com/openclaw/openclaw) can be the assistant instead
of Hermes: the watch talks to it the same way, and it gets the same tools and
skills. Bitty has one assistant at a time; with both set up, `BITTY_ASSISTANT`
says which (`hermes` or `openclaw`). Bitty was built and checked against
OpenClaw 2026.12.14.

1. **Bitty → OpenClaw**: Bitty's server talks to OpenClaw's gateway over its
   WebSocket protocol, as one of the gateway's paired devices, allowed to
   read, write and answer approvals, never to administer it. Keep the gateway
   on your private network, not the internet: its default port is 18789, and
   it listens on its own machine only unless `gateway.bind` says otherwise.
   In `deploy/.env`:

   ```sh
   BITTY_ASSISTANT=openclaw
   BITTY_OPENCLAW_URL=ws://<gateway-host>:18789   # wss:// behind TLS
   BITTY_OPENCLAW_TOKEN_FILE=/data/secrets/openclaw_gateway_token
   ```

   and put the gateway's token (`gateway.auth.token` in OpenClaw's config) in
   `data/server/secrets/openclaw_gateway_token`. It is the gateway owner's
   token, used only to pair: install.sh asks for it, pairs, and deletes it.
   By hand:

   ```sh
   docker compose exec server bitty-server openclaw-pair
   ```

   It prints a request id and waits; on the gateway's machine, approve it:

   ```sh
   openclaw devices approve <request id>
   ```

   Bitty keeps the device token OpenClaw gives it in its state folder
   (`openclaw_device_token`, beside its key, `openclaw_device.pem`), and signs
   in with that from then on: delete `data/server/secrets/openclaw_gateway_token`
   once it says it's paired, and restart the server. To pair again (OpenClaw
   forgot the device, say), delete `openclaw_device_token` and run it again.
   `BITTY_OPENCLAW_AGENT` picks another of OpenClaw's agents than `main`.

   For the watch to see OpenClaw's approvals, OpenClaw has to ask for them:
   by default it runs commands without asking. To ask before every command:

   ```sh
   openclaw exec-policy set --host gateway --security allowlist --ask always
   ```

   With `--ask always`, OpenClaw offers "allow once" and "deny" only, never
   "allow always", wherever it asks. With `--ask on-miss` it asks only for
   commands not on its allowlist, and offers "allow always" elsewhere; the
   watch answers once or deny whatever is offered. OpenClaw denies an
   approval at once while nothing that can show it is connected, so one asked
   while Bitty's server is away from the gateway is denied, never left waiting.
   The watch sees only the approvals of the runs it started (each names its
   run); any other, in the same session or not, stays on OpenClaw's own screens.

2. **OpenClaw → Bitty**: Bitty's OpenClaw plugin (`apps/openclaw`), the same
   tools and skills as Hermes's plugin, and the runner of your instant
   commands. In a checkout of this repository, on the gateway's machine, with
   Node.js 24:

   ```sh
   cd apps/openclaw && npm ci && npm pack
   openclaw plugins install npm-pack:./bitty-openclaw-plugin-1.0.0.tgz --force --accept-capabilities
   openclaw config set plugins.entries.bitty.config.serverUrl https://bitty.example.com
   openclaw config set plugins.entries.bitty.config.connectorTokenFile <a file holding the connector's token>
   ```

   The connector's token is what
   `docker compose exec server bitty-server connector-token` prints; keep its
   file readable by OpenClaw's user only. As with Hermes, plain HTTP is taken
   only for a server on the same machine (`http://127.0.0.1:8650`). OpenClaw
   applies the plugin and its settings without a restart; the console's Now
   page shows **OpenClaw's plugin** lit once it has connected. The plugin asks
   for conversation access (`--accept-capabilities`) only to tell the watch's
   own conversations to answer briefly (its `watchStyle` setting; `""` turns
   that off).

The plugin can't approve anything either: Bitty's server refuses it what only
you may do. For the morning digest, add an automation in OpenClaw that
follows the `bitty-day` skill:

```sh
openclaw cron add --name "Bitty's morning" --cron "0 7 * * *" --no-deliver \
  --message "Follow the bitty-day skill for yesterday."
```

## A worker on another machine

The worker hears, speaks and transcribes the day on an NVIDIA GPU
([worker.md](worker.md)). install.sh sets it up on the server's own machine;
for a GPU elsewhere, run it there:

```sh
# on the GPU machine, with Docker and the NVIDIA Container Toolkit
mkdir -p bitty-worker && cp <the server's deploy/data/worker/token> bitty-worker/token
docker run -d --name bitty-worker --restart unless-stopped --gpus all \
  -p <its-private-address>:8660:8660 -v "$PWD/bitty-worker:/data" \
  ghcr.io/avilabss/bitty-worker:1.0.1      # the server's release
```

`<its-private-address>` is the GPU machine's address on your home network or
VPN, so the worker answers there and nowhere else (Docker's published ports
skip a firewall like ufw). Then point the server at it with
`./install.sh --again`, or in `deploy/.env`:

```sh
BITTY_WORKER_URL=http://<its-private-address>:8660
```

The first start downloads the models (a few GB) into `bitty-worker/`. The
server and the worker talk plain HTTP with a shared token: keep them on the
same private network, or put a VPN between them (WireGuard, Tailscale). What
travels between them is your speech and the day's recordings. When you update
Bitty, run the worker of the same release.

## OpenChamber: coding agents

With OpenChamber, what your
coding agents wait on you for (a question, a tool's permission, a choice)
reaches the watch, and you answer it there, and Hermes can start and follow
coding sessions for you. Make a client token in OpenChamber and run
`./install.sh --again`, which asks for OpenChamber's addresses and the token.
By hand, put the token in `data/server/secrets/openchamber_token`, and:

```sh
BITTY_OPENCHAMBER_URLS=http://<computer>:4096
BITTY_OPENCHAMBER_TOKEN_FILE=/data/secrets/openchamber_token
```

List more than one address, comma-separated, to try them in order (the home
network's, then a VPN's). A secret OpenChamber asks for is typed on the watch
and sent to OpenChamber only over HTTPS, or over SSH to the computer
(`BITTY_OPENCHAMBER_SSH=user@computer`); with neither, it's answered on the
computer instead. With SSH, Bitty also tells you a session finished only while
that computer's screen is locked. For SSH, install.sh makes the server a key
(`data/server/ssh/id_ed25519`, its `~/.ssh` in the container), shows the
computer's host key for you to compare and trusts it, and prints the line to
add to `~/.ssh/authorized_keys` on the computer.

Hermes's plugin offers Hermes the OpenChamber tools only while the server has
OpenChamber connected, so connecting it later needs no change on Hermes's side.

## Claude Code and Codex

With a small hook on each computer (`bitty-agent`, in
[apps/agent-hook](../apps/agent-hook/README.md)), Claude Code and Codex ask
on the watch while you're away from the computer: a tool to allow or deny,
Claude Code's questions, and a word when a turn ends. They show on the
watch's Agents page beside OpenChamber's, headed with the harness and the
computer. While you're at the computer nothing changes: the terminal asks.

1. On the console, **Settings → Computers**, name the computer and **Connect
   a computer**. Its token is shown once; Bitty keeps only its fingerprint.
2. On the computer (Linux or macOS, with Python 3.9 or newer):

   ```sh
   curl -fsSLo ~/.local/bin/bitty-agent https://raw.githubusercontent.com/avilabss/bitty.cool/v1.0.1/apps/agent-hook/bitty-agent
   chmod +x ~/.local/bin/bitty-agent
   bitty-agent setup https://bitty.example.org
   ```

   `setup` asks for the token, keeps it in `~/.config/bitty/agent.json`
   (readable by you alone), checks that Bitty takes it and says whether you
   count as away right now. Bitty's address must be `https://` (`http://`
   only to `127.0.0.1`): the token never crosses a network in the clear.
3. **Claude Code**: in Claude Code, `/plugin marketplace add avilabss/bitty.cool`,
   then `/plugin install bitty-agent@bitty`. By hand instead, in
   `~/.claude/settings.json`:

   ```json
   {
     "hooks": {
       "PermissionRequest": [
         { "matcher": "*", "hooks": [{ "type": "command", "command": "~/.local/bin/bitty-agent hook claude-code", "timeout": 3600 }] }
       ],
       "Stop": [
         { "hooks": [{ "type": "command", "command": "~/.local/bin/bitty-agent hook claude-code", "timeout": 30 }] }
       ]
     }
   }
   ```

4. **Codex**: `bitty-agent codex-hooks > ~/.codex/hooks.json` (merge it by
   hand if you have hooks there already). Codex runs a hook only once you
   trust it: start `codex` and pick **Trust all and continue** (or open
   `/hooks` and press `t` on each). A changed hook needs trusting again.

**Away** means the screen is locked or nobody touched the computer for two
minutes (on Linux, as the desktop tells logind; on macOS, the keyboard and
mouse's idle time; on a computer without a desktop, the last keystroke in the
terminal the agent runs in). Change it in `~/.config/bitty/agent.json`:
`"idle_seconds"`, or `"away": "always"` to have every prompt on the watch
too, or `"never"`.

What you'll see:

- **A tool's permission**: Allow (this one call, never "always"), Deny, or
  **On the computer**, which decides nothing and leaves it to the terminal.
  Claude Code keeps its own prompt up meanwhile, and whichever answers first
  wins; Codex shows its prompt once you answer On the computer, or come back
  to the computer (the hook looks every ten seconds). A command too long to
  show whole on the watch can only be denied there.
- **Claude Code's questions**: answered with a tap, several picked, or your
  own words; they reach Claude Code as if typed in its dialog.
- **A turn that ended** while you were away: its last words, to dismiss.

What it can't do:

- Reply into a session from the watch: a finished turn is only told.
- Answer Codex's questions (`request_user_input`, in Plan mode): Codex lets
  no hook answer them, so they stay in the terminal.
- Prompts that aren't a tool's permission: Codex's sandbox asking for
  network access doesn't run the hook, and `codex exec` rejects what no hook
  decided.
- Remember anything across a restart of Bitty's server: what waited goes, and
  the terminal asks.

If the watch can't be reached, Bitty's server is down or the hook fails, the
terminal asks as it always does. **Revoke** a computer on the console to shut
its token out at once.

## Home Assistant

"Turn off the kitchen light" goes to Home Assistant's own assistant, which
needs no model: about a second, for the devices you exposed to Assist in Home
Assistant. Make a long-lived access token (your profile, Security), put it in
`data/server/secrets/home_assistant_token`, and:

```sh
BITTY_HOME_ASSISTANT_URL=http://<home-assistant>:8123
BITTY_HOME_ASSISTANT_TOKEN_FILE=/data/secrets/home_assistant_token
```

Never expose locks, doors, garages, gates, valves or alarms to Assist: Bitty
also keeps sentences that mention them away from Home Assistant, but what's
exposed is what it can act on.

## Machines to wake

"Wake the desktop" and "is the NAS up" work without a model, from a list in
`data/server/machines.json`:

```json
{"machines": [
  {"name": "desktop", "address": "192.0.2.20", "mac": "aa:bb:cc:dd:ee:ff", "aliases": ["the big pc"]},
  {"name": "nas", "address": "192.0.2.5"}
]}
```

```sh
BITTY_MACHINES_FILE=/data/machines.json
```

A machine without a `mac` is only asked after. Use addresses that stay the
same (DHCP reservations): a name may stop resolving while the machine is off.
Waking uses Wake-on-LAN, so the server must be on the same network, which the
compose file's host networking gives it. The magic packet goes to
`255.255.255.255`; a machine whose network drops that can name its own
network's broadcast address instead (`"broadcast": "192.0.2.255"`).
