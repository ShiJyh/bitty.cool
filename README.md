<p align="center">
  <img src="design/icons/png/neon-face-card.png" alt="Bitty's face: two bright eyes on violet glass" width="640">
</p>

# Bitty ⚡

Bitty is an assistant on your wrist, with a face made of LEDs. Hold the
watch's key and talk: she answers out loud, runs the commands you made instant
in about a second, brings your agents' permission prompts to your wrist, and
buzzes you when one has something to say. Turn on Listen all day and she keeps the day, with
who said what, for your assistant to make a note of.

Bitty is self-hosted and open source: her server runs on a machine of yours,
and what she hears is kept there. What leaves it is your choice: a hosted
model you connect sees what you ask it, and without a worker the watch's own
(Google's) speech recognition hears you. [bitty.cool](https://bitty.cool)
shows her face and the docs.

## What she does

- **Talk to her.** Hold the key, ask, and she answers aloud as your assistant
  writes, in English or a second language you set. She can answer to her name,
  and to your voice only.
- **Commands in a second.** "Wake the desktop", "is the NAS up", "lights off":
  the phrases you made instant run without a model. When you keep asking for
  the same thing, she offers to make it one; nothing runs until you approve it.
- **Approvals on your wrist.** When your assistant or a coding agent asks
  your OK to run something, she shows exactly what, and you tap Allow once or
  Deny.
  "Always" is never offered from the watch.
- **Your coding agents.** OpenChamber's sessions, and Claude Code's and Codex's
  permission prompts while you're away from the computer, wait on her Agents
  page.
- **Listen all day.** She records when someone talks nearby and her worker
  transcribes the day at night, with who said what. Name the voices; a TV,
  background noise or an AI agent folds away, and she knows them again.
- **Pause.** One switch turns her microphone and voice off, every other
  setting kept for when she's back.

## Works with

| For | What |
|---|---|
| The assistant you talk to | [Hermes Agent](https://github.com/NousResearch/hermes-agent) or [OpenClaw](https://github.com/openclaw/openclaw) |
| Coding agents | [OpenChamber](https://github.com/openchamber/openchamber) (OpenCode), Claude Code, Codex |
| Your home | Home Assistant, Wake-on-LAN |
| Hearing and speaking | Her worker on an NVIDIA GPU, or the watch's own recognizer and voice |
| The night's transcription | Her worker, with a model you choose as its judge (local or hosted) |

Anything else can reach the watch through her server's API:
[Extending Bitty](docs/extending.md).

## How it fits together

```text
   watch ──HTTPS──▶ Bitty's server ──▶ Hermes or OpenClaw      (the assistant)
 (Wear OS)            │    ▲      ──▶ the worker               (a GPU: hear, speak, the night)
 console ──HTTPS──▶   │    │      ──▶ OpenChamber, Home Assistant
 (browser)            │    ├────────── the assistant's plugin  (tools; runs approved commands)
                      ▼    └────────── bitty-agent             (Claude Code and Codex, on each computer)
              PostgreSQL          ──▶ Web Push ──▶ watch      (messages, sealed for each watch)
```

The watch talks only to her server; the server holds every other key and
talks to everything else. Messages reach the watch by standard Web Push,
sealed so the push service carries them without reading them: there's no
account or project to set up. [How Bitty fits together](docs/architecture.md)
says what each part keeps and is trusted with.

## Get started

You need a Wear OS 5 or newer watch, an always-on machine with Docker and an
`https://` address for it, and a computer with adb, once, to install the app.
An assistant, a GPU and the rest are optional.

1. [Install Bitty](docs/install.md): clone a release, run `./install.sh`, open
   the console.
2. Install the watch app from the [releases](https://github.com/avilabss/bitty.cool/releases)
   and pair it with the console.
3. [Connect what you have](docs/connections.md): your assistant, a worker,
   your coding agents, your home.

## Docs

- [Install](docs/install.md), [connections](docs/connections.md) and
  [configuration](docs/configuration.md)
- [The worker](docs/worker.md): hearing, speaking and the night
- [How Bitty fits together](docs/architecture.md), and who is trusted with what
- [Extending Bitty](docs/extending.md): messages, assistants, agents and
  endpoints of your own

## What's here

| Folder | What |
|---|---|
| [`apps/server`](apps/server) | Bitty's server, the hub the watch and the console talk to (Python) |
| [`apps/watch`](apps/watch) | The Wear OS app (Kotlin, Compose) |
| [`apps/console`](apps/console) | The console, her web pages, served by the server (SvelteKit) |
| [`apps/worker`](apps/worker) | The GPU worker: hearing, speaking and the night's transcription (Python) |
| [`apps/hermes`](apps/hermes), [`apps/openclaw`](apps/openclaw) | Her plugins for Hermes Agent and OpenClaw |
| [`apps/agent-hook`](apps/agent-hook) | `bitty-agent`, the hook for Claude Code and Codex |
| [`deploy`](deploy) | Docker Compose and `install.sh` |
| [`apps/web`](apps/web) | [bitty.cool](https://bitty.cool), her site |
| [`apps/panel`](apps/panel) | Her face on a 32×32 LED desk panel |
| [`packages/face`](packages/face) | Her face, moods and clock, shared by the panel, the site, the watch and the console |
| [`hardware/cad`](hardware/cad), [`design`](design) | The desk robot's model, and the artwork |

Each folder is self-contained, and its README says how to work on it.
[CONTRIBUTING.md](CONTRIBUTING.md) says how to help, and
[SECURITY.md](SECURITY.md) how to report a security problem.

Bitty is built by Avi ([avilabs.net](https://avilabs.net)) and released under
the [MIT License](LICENSE).
