# Extending Bitty

Bitty's server is the one thing the watch talks to, and everything else
reaches the watch through it. So adding something of your own (another
assistant, another coding agent, a script that should buzz your wrist, a GPU on
another machine) means talking to the server's API, or pointing the server at
an endpoint of yours. This page shows each way in. The exact shapes of every
route are in the [server's README](../apps/server/README.md).

Every request goes to Bitty's own address (`BITTY_PUBLIC_URL`), over HTTPS,
with a bearer token. Each kind of caller has its own token, and none can do
what only you may do: approve something, or give a secret.

## Send a message to the watch

Anything that holds the **connector's token** can tell you something: a
reminder, a finished backup, a door left open. The token is made at the
server's first start (`bitty-server connector-token` prints it). It can read
your recorded days too, so treat it like a password: keep it as a header in a
file only the sender can read, never in a command line (where every process
on the machine can see it), shell history or a repository.

On the server's machine, in Bitty's `deploy` folder, this writes that file
without the token ever being shown or typed:

```sh
mkdir -p ~/.config/bitty && (umask 077 &&
  docker compose exec -T server bitty-server connector-token |
  sed 's/^/Authorization: Bearer /' > ~/.config/bitty/connector.header)
```

On another machine, make the file the same way from a token you paste where
nothing echoes it or keeps it in history:

```sh
mkdir -p ~/.config/bitty && (umask 077 && printf 'Token: ' && read -rs token && echo &&
  printf 'Authorization: Bearer %s\n' "$token" > ~/.config/bitty/connector.header)
```

Then curl reads the header from that file:

```sh
curl -fsS https://bitty.example/v1/connector/notify \
  -H @"$HOME/.config/bitty/connector.header" \
  -H "Content-Type: application/json" \
  -d '{"title": "Backup", "text": "Tonight'"'"'s backup finished: 12 GB."}'
```

The watch buzzes and shows it in the chat, and says it aloud when Bitty is on
screen. The text is at most 2,400 bytes of UTF-8 (a 413 says when it's more):
the message is sealed for each watch and has to fit one push.

## Another assistant

Hermes and OpenClaw are the assistants Bitty talks to today
([connections.md](connections.md)). An assistant needs two things from Bitty:

1. **Answering the watch.** The watch speaks one contract for every assistant,
   Bitty's run contract (the [server's README](../apps/server/README.md#bittys-run-contract)):
   start a run, stream its events (the answer as it's written, approvals,
   completion), answer an approval once or deny it. Hermes's API server speaks
   it already, so the server passes it through; for OpenClaw, the server
   translates OpenClaw's gateway protocol into it (`apps/server/src/bitty_server/openclaw.py`).
   A new assistant gets an adapter of its own beside those two, behind
   `BITTY_ASSISTANT`.
2. **Reaching the watch, and Bitty's tools.** The assistant's plugin uses the
   connector's routes (`/v1/connector/`): send a message (above), propose a
   command to make instant, run the commands you approved where the assistant
   runs (`commands/next` is a long poll; `commands/{job}/done` gives back what
   it printed), read the days the watch heard and write a note on one, name a
   voice, and work with your coding agents. `apps/hermes` (Python) and
   `apps/openclaw` (TypeScript) are two plugins of the same 13 tools to start
   from; their skills (`apps/hermes/skills`) say how an assistant should use
   them.

The connector's token is the model's own: the server refuses it approvals and
secrets, whatever the model is told.

## Another coding agent

Claude Code and Codex reach the watch through `bitty-agent`, a hook script on
each computer ([connections.md](connections.md#claude-code-and-codex)). Any
other agent, or any tool that waits on you, can do the same with a
**computer's token** (made on the console under Settings, Computers, and shown
once): post what waits, then wait for your answer. Keep its token as a
header file too: `computer.header`, made as above from the token the console
shows (the `read -rs` way).

```sh
# what waits: a permission, a question, or a turn that finished or failed
curl -fsS https://bitty.example/v1/agent/ask \
  -H @"$HOME/.config/bitty/computer.header" \
  -H "Content-Type: application/json" \
  -d '{"harness": "my-agent", "harness_name": "My agent", "computer": "laptop",
       "kind": "permission", "session": {"id": "s-1", "cwd": "/home/me/code/site"},
       "tool": "Bash", "input": {"command": "npm publish"}}'
# → {"ref": "…"}

# your answer: poll with the ref (each poll waits up to 25 s; 204 means not yet)
curl -fsS "https://bitty.example/v1/agent/ask/<ref>?wait=25" \
  -H @"$HOME/.config/bitty/computer.header"
# → {"action": "once"} (Allow), {"action": "reject"} (Deny),
#   or {"action": "laptop"} (answer on the computer)
```

`harness` is a short id of your own (lowercase letters, digits and dashes) and
`harness_name` what the card's header shows, one line of at most 24
characters; the names of Bitty's own sources (OpenChamber, Claude Code, Codex,
Hermes, OpenClaw) are refused. Keep `session.id` your agent's own, so its
notices are told apart. Keep polling while you wait: an item nobody has polled
for a minute leaves the watch, as if its agent gave up. A computer's token can post and wait, never
answer, and an allow from the watch is for that one call: never "always", never
a rule. A command too long to show whole on the watch can only be denied
there. `apps/agent-hook/bitty-agent` is a complete client in one file of
standard-library Python, to read or copy.

## Workers and models on other machines

- **The worker on another machine**: a computer with an NVIDIA GPU runs the
  worker from its own folder, and the server reaches it at `BITTY_WORKER_URL`
  with the token in `BITTY_WORKER_TOKEN_FILE`
  ([connections.md](connections.md#a-worker-on-another-machine),
  [worker.md](worker.md#running-it)). Keep it on your home network or behind
  TLS: what travels there is speech.
- **A transcription server of your own**: the worker can hand the night's
  transcription to an OpenAI-compatible server, such as one serving Whisper
  for several apps ([worker.md](worker.md#a-transcription-server-of-your-own)).
- **The night's judges**: any OpenAI-compatible chat endpoint (llama.cpp's
  server, Ollama, a hosted model), listed on the console under Listening and
  tried in order, the next when one fails
  ([worker.md](worker.md#the-nights-judge)).
- **Push**: messages go by standard Web Push to the push service the watch
  registered with. To let watches use a UnifiedPush distributor of your own
  (a self-hosted ntfy, say), add its host to `BITTY_PUSH_HOSTS`
  ([configuration.md](configuration.md)).

## Reaching Bitty from outside

The watch and the console need Bitty's server at an `https://` address:
through Caddy on the same machine, a Cloudflare Tunnel, or a proxy of your own
([install.md](install.md)). The worker, the database and anything else stay
on your own network: only the server is meant to be reached from outside, and
every route on it but `/health`, the console's pages and asking to pair takes
a key or a token.
