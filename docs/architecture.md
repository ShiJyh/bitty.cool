# How Bitty fits together

Bitty is a watch app and the server it talks to, plus whatever you connect to
that server. This page explains who talks to whom, what each part keeps, and
what each one is trusted with.

```text
   watch ──HTTPS──▶ Bitty's server ──▶ Hermes or OpenClaw      (the assistant)
 (Wear OS)            │    ▲      ──▶ the worker               (a GPU: hear, speak, the night)
 console ──HTTPS──▶   │    │      ──▶ OpenChamber              (coding agents)
 (browser)            │    │      ──▶ Home Assistant           (home commands)
                      │    ├────────── the assistant's plugin  (tools; runs approved commands)
                      ▼    └────────── bitty-agent             (Claude Code and Codex, on each computer)
              PostgreSQL          ──▶ Web Push service ──▶ watch (messages, sealed)
```

## The server is the hub

The watch and the console talk only to Bitty's server (`apps/server`); the
server talks to everything else. That's what lets the watch stay simple and
the connections stay optional: the watch asks the server what's connected
(`GET /v1/hello`) and offers only that. The assistant's credential (Hermes's
key, or the device token OpenClaw gave the server), OpenChamber's token and
the worker's token stay on the server; the watch never holds them.

When you speak to the watch (opening Bitty, or, with Answer to her name on,
saying her name anywhere in what you say: a keyword spotter on the watch
listens for it, and the worker's transcript of it decides whether it was said
to her; with Only my voice on, the watch first checks it's your voice, against
a voice print made and kept on the watch):

1. The watch records until you stop and sends the sound to the server, which
   passes it to the worker with the languages you speak to her (English, and
   a second language if you set one) and her names; the words come back, with
   the language they were in. Without a worker,
   the watch's own speech recognition hears.
2. If the words are exactly one of a command's phrases ("wake the desktop"),
   the server runs it and the watch says what came of it, in about a second. A
   sentence that starts like a home command goes to Home Assistant's own
   assistant. Neither needs a model.
3. Anything else becomes a run on the assistant, through the server, told
   (when you have a second language) to answer in the language you spoke. The
   answer streams back as it's written; the watch speaks each sentence as it
   arrives, with the worker's voice or its own, that language's.
4. If the assistant wants your OK for something, the watch shows it and you
   tap Allow or Deny.

When the assistant wants to tell you something (a reminder, a finished
job), its plugin asks the server, and the server sends it to every paired watch by
standard Web Push: each watch registers an endpoint with its push service
(Google's, through Play services on the watch) and keys of its own, and the
server seals each message for that watch and signs it with a key it made for
this alone. OpenChamber's new items and a settings change on the console reach
the watch the same way. There's no project or account to set up, and no relay
of Bitty's in between.

## The assistant: Hermes or OpenClaw

One at a time. What the watch reads of a run is Bitty's run contract (the
server's README): Hermes's API server speaks it, so the server passes Hermes's
runs through; for OpenClaw, the server speaks OpenClaw's gateway protocol over
one WebSocket, as one of its paired devices, and makes the same events from
it. The server keeps each OpenClaw run's events and outcome for a while, so
the watch's dropped stream picks up where it was, and so does the server's
own line to the gateway. Only approvals of runs the watch started reach the
watch.

## The assistant's plugin

The assistant reaches Bitty through its plugin (`apps/hermes` for Hermes,
`apps/openclaw` for OpenClaw: the same tools and skills), with the
connector's token: it can message your watches, propose instant commands,
read the days the watch heard and keep notes on them, name a voice on your
word, and work with OpenChamber when the server has it (the plugin asks the
server what's connected, as the watch does). When you say a command you
approved, the server hands it to the plugin, which runs it where the
assistant runs and gives back what it printed.

## Claude Code and Codex

On each computer you connect, a hook (`apps/agent-hook`, `bitty-agent`) runs
when Claude Code or Codex waits on you: a tool to allow, one of Claude Code's
questions, a turn that ended. While you're at the computer it does nothing
and the terminal asks. While you're away (the screen locked, or the computer
untouched for two minutes), it posts what waits to the server with that
computer's own token and waits for your answer, polling every 25 seconds.
The server shows it on the watch's Agents page beside OpenChamber's items,
numbered with them, headed with the harness and the computer. Your answer
goes back on the hook's next poll, and Claude Code or Codex acts on it; "On
the computer" leaves it to the terminal. If the hook stops polling (you
answered in the terminal, or it was ended), the card leaves the watch within
a minute. Nothing of it is kept on disk: a restart of the server forgets
what waited, and the terminal asks.

## The night

With Listen all day on, the watch records whenever someone talks nearby (its
voice detector hears each moment; quiet isn't kept), in pieces of up to ten
minutes, and sends each finished one to the server, which keeps it in a folder of that watch's. At
night the server sends the pieces, one at a time, to the worker, with the
voices it knows. The worker answers with the lines (who said what, when) and
what the piece taught it about the voices; it keeps nothing. The server keeps
each piece's lines in one database transaction, and only then moves its audio
on: kept as many days as the console says (a week unless you change it, never
longer than the day's transcript), so a day's page can play it and Days can
have it transcribed again with the voices as they are now, then deleted. Voices are `voice-N` until you name them on the console (or tell
Hermes); a name changes every line kept, past and future, because lines point
at the voice rather than copying its name. A voice that isn't a person can be
marked as what it is instead: a TV or video, background noise, an AI agent
speaking, or a kind of your own (add, rename and remove them on the console).
Its lines fold away as background, and since its voice prints stay, the night
knows it again the next time it's heard. A voice keeps up to eight prints, one
for each way it's heard (near and across the room, on a call; each presenter
of a TV you merged into one voice), and is as alike someone as its nearest
print: one average of them all would match none of them well. A merge keeps
the prints of both. The console compares each unnamed voice's prints with
everyone named (and with the background voices) and suggests who it likely
is; the ones as alike as the night's own match can be merged in one go.

## What's kept where

| Where | What |
|---|---|
| The watch | Its key (encrypted with a key in the watch's Keystore; the app is excluded from backups), the private keys its pushes are sealed for (in the Keystore), the chat's last lines, recordings not yet sent, and with Only my voice, your voice print (never sent anywhere). |
| The server's state folder | Paired watches (each key's SHA-256, never the key, and each watch's push endpoint and public keys), settings, commands, the connector's token, the key it signs pushes with. |
| The server's recordings folder | Pieces waiting for the night (`incoming/`, `redo/` for those asked to be transcribed again), pieces transcribed and kept to be played (`kept/`, as many days as the console says), each voice's five-second sample. |
| PostgreSQL | Voices (their voice prints, a name, your marks), the lines heard, Hermes's day notes. Kept as many days as the console says. |
| The worker | Its models. Nothing heard. |

## Who is trusted with what

- **A watch** proves itself with its own key, made on the watch at pairing.
  The server keeps only the key's SHA-256. Unpairing a watch on the console
  ends its key at once. A watch can run commands you approved, but never change
  what a command runs: only the console can.
- **Pairing** is closed until you open it on the console, for ten minutes.
  The code the watch shows proves the watch in front of you is the one
  asking; the console shows each request's address, since its name is the
  asker's to choose.
- **The console** has one password (kept as a scrypt hash), a session cookie
  that's HTTP-only, secure-only and same-site, and a header on every change
  that another site's form can't send. Failed logins are limited per address.
- **The assistant's plugin** can do what the assistant may do for you, never
  what only you may: the server refuses it approvals (a tool's, a workflow's,
  a command's) and secrets, whatever the assistant is told. The day's
  transcript can hold anything anyone near you said, a TV included; that's
  why.
- **The assistant's approvals** from the watch are once or for the session
  (once only, with OpenClaw), never always.
- **OpenClaw** knows Bitty's server as a paired device you approved, allowed
  to read, write and answer approvals, never to administer the gateway. The
  gateway's own token is used only to pair, then deleted.
- **Secrets OpenChamber asks for** are typed on the watch and go to OpenChamber
  only over HTTPS or SSH, never plain HTTP, and are never logged.
- **A computer's token** (for Claude Code and Codex) can post what waits on
  you and wait for your answer, nothing else: it can't answer, read the
  watch's list or reach any other route. The server keeps only its digest;
  the console shows it once. Revoking it on the console shuts it out at
  once. An allow from the watch is for that one tool call, never a rule or a
  session's grant, and a command too long to show whole on the watch can
  only be denied there. The hook sends a tool's input clipped, and only over
  HTTPS (or to the same computer).
- **The push service** (Google's, unless you set up another) carries each
  message to the watch but can't read it: it's sealed for that watch alone
  (RFC 8291). It sees the watch's endpoint, when a message goes, its size to
  the nearest 256 bytes, and whether it's urgent (a message or a new item is;
  a settings change isn't). The server posts only to the push services you
  allow (`BITTY_PUSH_HOSTS`), never following a redirect.
- **Logs** never hold what was said, keys, tokens or push endpoints.

Report security problems as [SECURITY.md](../SECURITY.md) says.
