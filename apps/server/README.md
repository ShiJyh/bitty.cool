# Bitty's server

The hub Bitty's watches and console talk to, and through which they reach
what's connected: the assistant (Hermes or OpenClaw), the worker,
OpenChamber, Home Assistant. Python
3.12, aiohttp, PostgreSQL. [docs/architecture.md](../../docs/architecture.md)
explains how it fits; [docs/configuration.md](../../docs/configuration.md)
lists its settings; this page is its API and how to work on it.

## Who calls what

The guard (`app.py`) tells four callers apart:

- **A paired watch**, with its own key (`Authorization: Bearer <key>`): the
  watch's routes below. A route is a watch's unless it says otherwise.
- **The console**, with a session cookie, under `/v1/console/`; a change also
  needs `X-Bitty-Console: 1`. Its pages are `apps/console`'s build, served under
  `/console/`. Hermes's dashboard, with the dashboard's token (the state
  folder's `dashboard_token`) as `Authorization: Bearer`, is a console session
  too: the bitty plugin's proxy there shows the console in a tab, from the same
  console built for that path (`apps/console/build-hermes`, served under
  `/hermes/console/`, which the dashboard's own pages may frame).
- **The connector**, the assistant's plugin (Hermes's or OpenClaw's), with the
  connector's token (the state folder's `connector_token`), under
  `/v1/connector/`.
- **A computer's hook** for Claude Code and Codex (`apps/agent-hook`), with
  that computer's token (made on the console; the state folder's
  `computers.json` keeps its digest), under `/v1/agent/`.

Open to anyone: `/health`, the console's pages and login, her icons at the root
(`/favicon.ico`, `/apple-touch-icon.png`, from the console's build), and asking
to pair (closed unless the console opened it).

### Pairing (`watches.py`)

- `POST /v1/pair` with `{"name", "key_sha256"}` (and `"adb_pass"` with a pass
  the console made): `{"code"}` to show on the watch, or `{"paired": true}`. 403
  while pairing is closed.
- `GET /v1/pair/status` with the new key: `{"paired": true | false}`, or 404
  when the request expired or pairing closed.

### The watch's

- `GET /v1/hello`: `{"version", "protocols", "watch", "connected": {"hermes",
  "assistant", "openchamber", "agents", "home_assistant", "worker", "listening",
  "commands_runner"}, "push"}`, `push` being `{"vapid"}`, the server's VAPID
  public key (base64url, 65 bytes) the watch registers for Web Push with.
  `agents`: OpenChamber or a computer is connected, so the watch has its
  Agents page.
  `assistant` is `"hermes"`, `"openclaw"` or null; `hermes` is true while any
  assistant is connected (watches made before OpenClaw read only that).
- `POST /v1/push/register` `{"endpoint", "keys": {"p256dh", "auth"}}`: where
  the watch's push service reaches it (https, on a host in `BITTY_PUSH_HOSTS`)
  and its RFC 8291 keys; `{"endpoint": null}` drops it. 400 for anything else,
  including an older app's Firebase `{"token"}` (the console then says to
  update the watch app).
- `GET /v1/commands`: the commands' phrases, Bitty's proposals, and how a home
  command starts. `POST /v1/commands/run` `{"id"}` runs one and gives
  `{"reply"}`; `approve`, `remove`, `enable` and `update` (phrases only) change
  them; `POST /v1/commands/home` `{"text"}` asks Home Assistant's assistant (404:
  not a home command, ask Hermes).
- `POST /v1/runs`, `GET /v1/runs/{id}`, `GET /v1/runs/{id}/events`,
  `POST /v1/runs/{id}/approval`: the assistant's runs (`assistant.py`), in
  Bitty's run contract below; only sessions named `bitty-watch-…`, and never
  `always`.
- `POST /v1/voice/hear` (16 kHz PCM, streamed), `POST /v1/voice/say`
  `{"text", "voice"}`, `GET /v1/voice/voices`: the worker's ears and voice
  (`worker.py`), its answers passed through; the ears are held to English
  and the watch's second language, and told her names. 503 has the watch do
  it itself.
- `PUT /v1/ambient/<epoch ms>.ogg`: a piece recorded all day, kept until the
  night (`X-Bitty-Battery: <percent>[ charging]` logs what it cost, and
  `X-Bitty-Listening: heard=600 voice=40 kept=45 spotted=10 fired=1
  worker=0`, counts only, what listening did since the last piece, beside it
  in `battery.log`).
- `GET` / `PUT /v1/watch/settings`, `PUT /v1/watch/voices`: the watch's
  settings, shared with the console (`settings.py`).
- `GET /v1/chamber`, `POST /v1/chamber/answer`: what waits on the user, and
  their answer (`board.py`): OpenChamber's items (`chamber.py`) and the
  computers' (`agents.py`), numbered together, each with its `harness`
  ("OpenChamber", "Claude Code", "Codex") and `computer` (null for
  OpenChamber's). `{"id", "ref", "action", "values"}`; 410 when it's gone.

### A computer's (`/v1/agent/`, `agents.py`)

- `POST /v1/agent/ask` `{"harness": "claude-code"|"codex"|<any short id>,
  "harness_name"?, "computer",
  "kind": "permission"|"question"|"finished"|"failed", "session": {"id",
  "cwd"}, "tool", "input", "questions", "message"}`: `{"ref"}` (201) at once.
  A permission offers `once` (Allow), `reject` (Deny) and `laptop` (On the
  computer: no decision; the terminal asks), and only `reject` and `laptop`
  for a command too long to show whole; a question (Claude Code's
  AskUserQuestion's `questions`) `send` and `laptop`; a finished or failed
  turn `dismiss`. Any other agent may post as well, by a short id of its
  own (lowercase letters, digits and dashes) and the name its card shows
  (`harness_name`; [docs/extending.md](../../docs/extending.md)). 503 when
  there's no room (twenty from one computer, or 99
  in all).
- `GET /v1/agent/ask/{ref}?wait=25`: `{"action", "values"}` once the user
  answered (given again for two minutes, for a poll cut off on the way),
  204 after `wait` seconds (at most 50) without, 410 when it isn't waiting
  any more. Each poll keeps the item on the watch: one not polled for a
  minute goes.
- `DELETE /v1/agent/ask/{ref}`: the hook is done with it.

### The connector's (`/v1/connector/`)

`connected` (what's connected, as in the watch's hello: the plugin offers its
OpenChamber tools only when OpenChamber is), `notify` (a message to every
paired watch, at most 2,400 bytes of UTF-8: 413 past that), `commands/propose`,
`commands/next?wait=` (the next approved command to run, a long poll) and
`commands/{job}/done`, `voices/name`, `days`, `days/{day}`, `days/{day}/note`
(PUT), and `chamber/items`, `chamber/answer` (what waits, OpenChamber's and the
computers'), `chamber/sessions`,
`chamber/sessions/{id}`, `chamber/sessions/{id}/send`, `chamber/projects`. It
may not approve (`once`, `always`, `approve`, `run`) or give a secret.

### The console's (`/v1/console/`)

`login`, `logout`, `session` (sessions outlast a restart: the state folder's
`console_sessions.json` keeps their digests, never a cookie, and a new
password ends them at the next start); `connected` (with `computers`, how many are connected); `waiting`
(`{"unnamed", "proposals"}`, what the badge counts: voices to name as the
Voices page counts them, `null` without the database, and Bitty's
proposals); `watches` and `watches/pairing`
(`{"open": true|false}`, `{"approve": "<code>"}`, `{"adb": true}`),
`watches/{id}` (`{"name"}` or `{"forget": true}`); `computers` (POST
`{"name"}`: a computer for Claude Code and Codex, and its token, shown this
once) and `computers/{id}` (`{"name"}` or `{"forget": true}`: its token stops
working and what it posted goes); `voices` (each with who it
likely is, by voice print: `likely`; and the `kinds` of sound that aren't a
person), `voices/{id}/sample`,
`voices/{id}/{name|merge|kind|apart|resample|forget}` (`kind`: `{"kind": id}`,
`{"kind": "person"}` or `{"kind": null}`; `apart`:
`{"from": id}`, never suggested as one again; `resample`: a new sample at the
next night), `kinds` (`{"name"}`: a new kind) and `kinds/{id}` (`{"name"}`, or
`{"remove": true}`: its voices unmarked again), `voices/merge` (`{"pairs": [[id, into], …]}`, voices the user picked,
merged as they are; or `{"sure": [[id, into, kind], …]}`, the sure ones as shown,
each merged only while it still is); `listening` (and POST
`{"keep_days", "keep_audio_days"}`, either), `night` (`{"at", "languages"}`),
`night/run`; `days` (with days that have recordings only), `days/{day}` (its
lines, each with its `piece`, and its `recordings`), `days/again`
(`{"days": ["YYYY-MM-DD", …]}` or `{"all": true}`: the kept recordings go
back to the night, which replaces their lines), `recordings/{piece}.ogg`
(ranges, to seek); `commands` and its changes; `watch` (the watches' settings);
`worker`; `judges` (the night's judges, `{"judges": [{"url", "model",
"key"}]}`, a key never shown back) and `judges/check` (whether each answers
the worker).

## Bitty's run contract

What the watch reads of a run, whichever assistant runs it. Hermes's API
server speaks it already (`hermes.py` passes it through with Hermes's key);
`openclaw.py` makes it from OpenClaw's gateway. The watch's `HermesTest`
pins it.

- `POST /v1/runs` with `X-Hermes-Session-Key: bitty-watch-<id>` and
  `{"input", "instructions"?}` (`instructions`: this run's own, such as an
  overheard follow-up's): 202 `{"run_id"}`.
- `GET /v1/runs/{id}/events`: server-sent events, each `id: <n>` and
  `data: {"event", …}`; `Last-Event-ID` gives those after it. Comment lines
  (`: keepalive`) keep a quiet line open. The events:
  - `message.delta` `{"delta"}`: the answer's next words.
  - `message.interim`: the words so far were a message said before a tool
    ("Let me check."); the answer comes after.
  - `approval.request` `{"request_id"` (or `"prompt_id"`),
    `"execution_generation"?, "command", "description", "choices",
    "timeout_s"?}`: a yes or no wanted; `choices` among `once`, `session`,
    `deny`.
  - `approval.settled` or `approval.responded`: it was answered, here or
    elsewhere.
  - `run.completed` `{"output"}`, `run.failed`, `run.cancelled` or
    `run.interrupted` `{"error"}`: the end.
- `GET /v1/runs/{id}`: `{"status"}`: `completed` with `output`, `failed`,
  `cancelled` or `interrupted` with `error`, or still going.
- `POST /v1/runs/{id}/approval` `{"request_id", "execution_generation"?,
  "choice"}`: `once`, `session` or `deny`; `always` is refused here, whatever
  the assistant offers. OpenClaw takes `once` and `deny` only.

### OpenClaw (`openclaw.py`)

Its Gateway's WebSocket protocol, version 4, as an operator device with
`operator.read`, `operator.write` and `operator.approvals` (never admin), on
one connection kept open. `bitty-server openclaw-pair` signs in once with the
gateway's token and, after the owner runs `openclaw devices approve <id>`,
keeps the device token OpenClaw gives (`openclaw_device_token`, beside the
device's key `openclaw_device.pem`, both 0600). A run is the `agent` method;
its events and its outcome are kept here, so a watch's dropped stream and
this server's dropped line both pick up where they were (`agent.wait`,
`chat.history`'s `inFlightRun` and `exec.approval.list` after a reconnect).
Only approvals of runs this server started reach the watch. OpenClaw denies
an approval at once while no client that shows approvals is connected, so
one asked while this server's line is down is denied, never left waiting.
Checked against OpenClaw 2026.12.14.

## The night (`night.py`)

At the console's time, while a worker is set up and listening all day is on
(or pieces wait for it),
the server sends each piece waiting in the recordings folder to the worker
with the voices as they stand and the judges to ask (`judges.py`: the
console's list, or the environment's one), keeps the lines and what changed of the
voices in one transaction, and only then moves the piece on (`recordings.py`):
to `kept/`, played on the console and transcribed again from there, for as
many days as the console says, or deleted at 0; after the night (or at its
time when none runs) what's older goes. Pieces asked for again wait in `redo/`
and go the same way, their new lines replacing the old, and the voices left
as they were (they learned from the piece the first time). A piece the worker
can't read three nights running is set aside in `failed/`; any other failure
stops the night, keeps the rest for the next, and tells the watches. It also
asks the worker for the words of each sample kept without them. How the last
night went is kept in `last_night.json` beside the recordings.

Each voice goes to the worker (its `POST /v1/night/piece`, in
`apps/worker/README.md`) as its id, name, marks, `seconds` and `prints`: up
to `voices.MAX_PRINTS` (8), each `{"print", "seconds"}`, the average of one
way the voice is heard and the seconds it learned from. Only `prints` and
`seconds` come back, so names and marks given meanwhile stand; prints past
the most are made fewer as a merge makes them (`voices.fewest`). The server
and a worker on another machine are updated apart, so each side reads
`prints` and falls back on `print`, which both also send: the prints'
average, weighted by their seconds, the one print a voice had before. A
worker that sends only `print` (it learns one print) leaves the voice that
one print, learned from all its seconds, until a newer worker splits it
again. With them, each voice comes back with `heard`: what this piece alone
learned of it (the speaker's print, or none when the match was unsure, and
its seconds). A voice the user changed while the worker had the piece (a
merge, say) keeps its prints as they are now, and the piece is learned into
them again from `heard`, so neither side's prints are lost; an older worker
without `heard` adds only its seconds.

## Bitty's database (`db.py`)

Voices (each with its prints: rows of `prints`, the seconds each learned
from in `print_seconds`), the pieces and their lines, and Hermes's day notes. A line points at
its voice; what it's called and whether it's background follow from the voice
when it's read (`db.SPEAKER`, `db.MEDIA`), so naming or marking a voice changes
one row. A voice that isn't a person is of a kind the user keeps
(`voice_kinds`: a TV or video, background noise and an AI agent to begin
with); unnamed, its lines are called by its kind. The schema moves forward by `db.MIGRATIONS`, applied at start;
`schema_version` says how far a database has come.

## Working on it

```sh
uv sync
uv run pytest        # BITTY_TEST_DATABASE=<a superuser's postgresql:// URL> runs the database's tests too
uv run ruff check
uv run bitty-server  # with the environment of docs/configuration.md
uv run bitty-server openclaw-pair  # once, with OpenClaw as the assistant
```

A throwaway PostgreSQL for the tests:
`docker run -d --rm -e POSTGRES_PASSWORD=test -p 127.0.0.1:55432:5432 postgres:17-alpine`
and `BITTY_TEST_DATABASE=postgresql://postgres:test@127.0.0.1:55432/postgres`.

The image (`Dockerfile`) builds from the repository's root, with the console in it:
`docker build -f apps/server/Dockerfile .`

### Background watch notifications and diagnostics (MyBitty)

`GET /v1/watch/notifications` remains a short HTTPS request with the paired
watch's bearer credential. Send the last successfully processed
`Last-Event-ID` cursor; it acknowledges that batch, not that a person read
or approved anything. A missing/stale/future cursor or pruned event asks the
watch to refresh the active board and still replays retained, unacknowledged
ordinary notifications. The response remains
`{cursor, sync, events, interval_seconds}`. A full batch stops at the
128th retained event, so the next poll can continue. Delivery is
at-least-once (stable message IDs for watch deduplication), not guaranteed
exactly-once OS notification delivery.

The server now creates `watch_notifications.sqlite3` under the existing
private `BITTY_STATE_DIR` (file mode 0600). It uses SQLite from Python's
standard library, no new dependency, database service or network port.
Existing pairing, Web Push, voice worker and PostgreSQL transcript schema
are unchanged. It stores the feed epoch, sequence, per-watch audience floor
and last issued/acknowledged cursor, and a bounded event log. Only watches
paired at publication are eligible, and forgetting a watch removes its
receipt and metrics state. Entries expire by their original TTL (at most 24
hours) and only the newest 1,024 event sequence positions are retained.
A chamber entry is stored only as a refresh nudge, never the command text:
the live agent board remains authoritative and an approval invalidated by a
server restart is not revived. Ordinary retained messages can be replayed
after the server restarts. A connector's existing `sent: true` response can
mean accepted into this queue, not displayed on a watch.

The watch may attach bounded optional numeric query parameters to the same
request, without any extra radio wakeup:

- `battery_pct` (0–100), `charging` (0/1);
- `poll_ok`, `poll_fail` (nonnegative cumulative device-reported counters,
  up to 2,147,483,647; counters can reset on a watch restart);
- `last_latency_ms` (0–120,000, previous completed attempt).

Unknown/malformed or out-of-range values do not fail a notification check.
Latest values are tracked on valid polls; history is sampled at most once
every five minutes, capped at 2,048 samples per watch and seven days.
Only currently paired watch IDs are exposed, to the authenticated console,
at `GET /v1/console/watch-metrics` (cache disabled). It returns
`interval_seconds` and a `watches` object indexed by watch ID with name,
last poll, most recent metrics, receipt sequence, outstanding retained
events and up to 48 hours of samples. No bearer credentials, raw approval
commands, IP addresses or recordings are retained by this diagnostics DB.

The console's Settings → Background checks shows connection age, observed
battery trend, reported poll success/failure, previous latency and pending
receipt count. The battery and hourly drain figures are for the **whole
watch**, not attribution to MyBitty; use Android's package-specific
batterystats and an on/off comparison to measure the app's incremental drain.
The console reads server statistics, not the watch directly.

**Upgrade/rollback.** Back up the existing Bitty private state/paired watch
files and any PostgreSQL database first, preserving their permissions.
If the SQLite file already exists, stop the Bitty server or use SQLite's
backup API to copy a consistent DB; keep the backup private since ordinary
notification text can be retained. Preserve all state mounts, settings,
reverse-proxy TLS, Hermes, existing voice worker and tokens. Build/recreate
only the Bitty server image from the updated source (it builds its console
bundle as before), verify `/health`, paired watch polling and the console
metrics page. Same interval environment/file settings remain valid:
`BITTY_WATCH_POLL_SECONDS=120` and optional
`BITTY_WATCH_POLL_SECONDS_FILE`. One server process must own this state
volume; do not start competing replicas against the same queue.
Rolling back the old image leaves the additive SQLite file unused; no
destructive SQL migration was introduced. An old server has only its older
in-memory replay semantics, so no continuity of its cursor is promised
through rollback. Do not delete existing pairing/voice credentials.
