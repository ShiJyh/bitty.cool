# Bitty on the wrist

A Wear OS app that makes the watch a direct line to Bitty. Press and hold
the Home key: Bitty's face fills the screen and listens, thinks while Hermes
works, then answers out loud and in text under its face. It talks only to
the Bitty server it's paired with ([docs/install.md](../../docs/install.md)),
and offers only what's connected to it. Kotlin and Jetpack Compose for Wear
OS 5 and newer; made on a Galaxy Watch Ultra 2.

## How it talks

Four pages, swiped between like a music app's:

1. **Bitty**: her round face filling the screen, with a line under her eyes
   while she talks: what she hears, then what she says. While a coding
   agent waits on the user and she's quiet, she asks for them ("Agents: 2
   waiting →"). A long press of the Home key always comes back here.
2. **Chat**: the conversation as bubbles, newest at the bottom, kept on the
   watch (its last 100 lines). At the bottom edge, the microphone listens
   and the keyboard opens the watch's keyboard to type instead.
3. **Agents**: what the user's coding agents (OpenChamber, Claude Code,
   Codex) wait on them for, a stack (see "Agents" below).
4. **Settings**, as a phone's: a short list, each row saying where it
   stands and opening its own screen (`SettingsScreens.kt`; Back returns one
   screen at a time). *Conversation*: **Speak replies** (off: replies are
   only shown), **Follow-ups** (listen again after an answer, while the
   wrist is up; only with Hermes, as a follow-up goes only to it), **Clear
   chat**. *Languages & voices*: a **Second language** and, for English and
   for it, the worker's voice and the watch's. *Listening* (with a database
   or a worker): **Listen all day**, **Answer to her name** (its names are
   set on the console), **Only my voice** and **Learn my voice**. *Pages*:
   which of the chat and Agents show, and in what order. *Commands*.
   *Watch & server*: **Hear with it** and **Speak with it** for the worker,
   and the server, to forget it and pair again.

The chat and the Agents page sit between her face and Settings in the
order the user set (Settings → Pages here, dragged on the console); either
can be off, and Agents shows only when the server has OpenChamber or a
computer connected for Claude Code and Codex. With the Agents page off, what
the agents wait on doesn't buzz, notify or show on her face either. (Its
id was `openchamber` before Claude Code and Codex joined; a setting kept
with that id reads as `agents`.)

- **Listening**: once Bitty is on screen, the worker hears it
  (`voice/WorkerListener.kt`: the watch records, WebRTC's voice detector says
  when the user has finished, and the worker, through Bitty's server,
  says what was said), or the watch's own speech recognition
  (`SpeechRecognizer`, in English) when Settings says so or the worker
  doesn't answer. A tap on the face stops listening; a tap when she's done
  listens again.
- **Thinking**: a run on the assistant, Hermes or OpenClaw, through Bitty's
  server (`POST /v1/runs`, then its event stream, picked up where it was if it
  drops), in a conversation the assistant keeps under a session key of the
  watch's (`bitty-watch-…`). Without an assistant, Bitty runs only commands
  and says no assistant is connected. After half an hour without a word the next
  question starts a new one: a long conversation makes every answer slower
  to start, and Hermes remembers what matters through its memory, session
  search. The answer streams into the chat. A run goes on with
  the wrist down: a foreground service with an ongoing activity (its chip
  brings Bitty back), and the screen dims to her clock in LEDs instead of
  staying on. When the answer comes after a wait, the watch buzzes and wakes;
  off screen, it's a notification.
- **Listening all day** (Settings → Listening → Listen all day): Bitty listens in the
  background while the ongoing notification says so, and holds off while you
  talk to her. Silero's voice detector (`ambient/SpeechGate.kt`, the
  worker's own, in `assets/vad`) hears each moment, and she keeps only
  what's said: a piece starts at the first voice (with the second before it)
  and ends after half a minute of quiet, or at ten minutes. Quiet is neither
  encoded nor sent, which is most of a day and most of what listening costs
  the battery. Each finished piece goes home (`PUT
  /v1/ambient/<start>.ogg`, named for when it starts) and is deleted from the watch; overnight the
  worker transcribes it with who said what (`apps/worker`). The server keeps
  the audio as many days as the console says, to play and transcribe again,
  and a few seconds of each new voice, to put a name to it.
  Android lets it start only while Bitty is on screen, so it starts again
  whenever she opens (after a reboot, say). While it's on, her screen closes
  when it dims with nothing going on, so the watch face shows (the watch
  would otherwise bring her back on every wrist raise); her ongoing
  activity brings her back. `BittyService.kt`,
  `ambient/Recorder.kt`.
- **Her name** (Settings → Listening → Answer to her name): say "Bitty, turn off the
  light", "yo Bitty, can you…" or "I was wondering if…, Bitty can you check"
  with the watch on the watch face, and she answers. The background
  microphone (the same one as Listening all day, either or both) gives every
  phrase it hears to a keyword spotter on the watch (sherpa-onnx's
  open-vocabulary spotter, `wake/`), its level raised as a quiet voice (the
  wrist down) needs: any words, set on the console (**Her names**, up to
  five, "Bitty" unless changed), spoken English. Each name is spotted as it
  may sound too (t's as d's, its first i as an e: "Biddy", "Betty"), which
  is how the spotter hears it said. When it fires, what's said until the
  speaker pauses, or 8 s after her name at most (voices nearby may never
  pause), and up to 8 s before it, goes to the worker, and
  only its transcript decides, her name found by its sound in Latin or
  Devanagari (`wake/Sounds.kt`): first thing (after "hey", "yo", "arre"…),
  it's said to her (she buzzes, comes on screen and answers the rest, or
  listens for it after her name alone); later in a sentence, Hermes judges
  whether they're asking her or talking about her, and she comes up only if
  he answers; no name of hers at all, and nothing happens. The worker's ears
  are what confirm a call: without a worker, or with Hear with it off, it
  stays off. Off screen, she tries to come up and also posts a full-screen
  notification that opens her face, since Android may not let a background
  app come up by itself. Like listening all day, it starts only while she's
  on screen; after the watch restarts she asks to be opened. It costs about
  40 MB of memory while on, and the spotter about 40% of a core while
  someone talks (`wake/Utterances.kt`).
- **A second language** (Settings → Languages & voices, on the watch or the
  console): Hindi, Spanish, French, Italian or Portuguese, the ones both the
  worker (Whisper, Kokoro) and the watch (Google's recognizer and voices)
  hear and say (`Languages.kt`). The worker hears either language and says
  which; the watch's own recognizer hears India's Hindi (which hears Hindi
  and English mixed), or for another, English and that language, switching
  between them. She answers in the language she was spoken to in: Hermes
  is told so with each run (Hindi in Devanagari, English words in Latin
  letters), and that language's voice says it, each language with its own
  voice picked for the worker and for the watch (back to the defaults when
  the language changes). With Hindi, a question with any Devanagari in it is
  Hindi; with another, the ears say, and something typed is read by
  Android's own language detector. A reply's voice is fixed when it starts. Her names are still spotted
  in English sounds; they're found in a Hindi transcript by their sound.
- **Only my voice** (Settings → Listening): called by name or overhearing a follow-up,
  she answers only the user. Their voice is learned on the watch (Settings →
  Listening → Learn my voice: five sentences read aloud) as a voice print made on the
  watch (`voice/OwnVoice.kt`, sherpa-onnx's speaker embedding, in
  `assets/voice`), kept in the app's own files only, never sent anywhere.
  What's said from her name on (before it may be someone else) is checked
  before it goes to the worker; a
  follow-up, before it's heard. Taps and the Home key always count.
- **Commands**: a few things don't need a model. When what's said is
  exactly one of the phrases Bitty's server knows ("wake the desktop",
  "is the nas up"), the watch has the server do it and
  says what came of it in about a second (`Commands.kt`). One that starts
  like a home command ("turn off the bedroom light", "set …") goes first to
  Home Assistant's own assistant, which needs no model either, for the
  devices exposed to it; anything neither takes goes to Hermes. A follow-up
  always goes to Hermes, a command's phrase included: it may be said to
  someone else. The phrases are fetched while Bitty listens. When Bitty
  keeps running the same thing for the user, she proposes making it a command:
  they're told on the watch, and **Settings → Commands** shows its phrases and
  exactly what it runs, to approve or turn down (later, a tap on it there
  switches it off or on, edits its phrases or removes it). Nothing
  of hers runs until it's approved there.
- **Answering**: the first paragraph is said aloud and shown under
  her face, starting at its first full stop while the rest is still
  coming; the whole reply is in the chat. What Hermes says before it uses
  a tool ("let me check") is said too. A tap stops her. With follow-ups
  on, she listens again while she's on screen and the wrist is up
  (`Wrist.kt`: dropping the arm ends it, keeping what was already said). A
  follow-up reaches Hermes as overheard, and she answers it only if it
  clearly continues the conversation or speaks to her; any other (`∅`),
  doubtful ones included, passes without a word or a line in the chat,
  though Hermes's own conversation keeps it (`Overheard.kt`).
- **Approvals**: when the assistant wants an OK, Bitty shows her asking face, buzzes,
  says what it wants to do and shows the command, with **Allow once** and
  **Deny**; **Allow for this session** is behind **More**, and "always" is
  never offered from the watch (nor "this session" with OpenClaw, which has
  none). Unanswered, the assistant denies it when it times out.
- **Can't reach home**: the offline face, and Bitty says so.

The assistant is told how to answer a wrist through its own config, not by
the app: `platform_hints.api_server.append` in Hermes's `config.yaml`, or the
OpenClaw plugin's `watchStyle`, asks for one or two spoken sentences first
and details after a blank line.

Bitty reaches her server over HTTPS whichever way the watch is connected:
Wi-Fi, the phone or LTE.

### Her voice

Bitty speaks with the worker's voice (`voice/WorkerVoice.kt`: each
sentence made there, the next while this one plays), or the watch's own,
Google's natural network voices, when Settings says so or the
worker doesn't answer. **Settings → Languages & voices** picks each, for
English and for the second language, and she says hello in the one picked. She speaks as an assistant does:
through Bluetooth earbuds when they're connected, the wrist speaker
otherwise. **Settings → Conversation → Speak replies** turns it off. The voice starts up
while she listens, so her first words don't wait for it.

### Messages from Bitty

Hermes can start the conversation (its plugin's `bitty_watch_message`, or
anything with the connector's token) through Bitty's server, by standard Web
Push. The watch buzzes and the message lands in the chat, said aloud if
Bitty is on screen, a notification if not. After pairing, the watch registers
with the server's VAPID key (from `/v1/hello`) through UnifiedPush's
connector, whose embedded distributor gets a Web Push endpoint from Google
Play services (`server/Push.kt`); no Firebase project, nothing built in. It
gives the server that endpoint and the public keys the server seals each
message for it with, and registers again when the server's key changes (a
reset server). `BittyPush.kt` takes each push, opened by the connector: it
shows it first, then leaves what needs home (OpenChamber's list, the
settings) to expedited work (`PushWork.kt`).

### Agents

What the user's coding agents wait on them for comes through Bitty's server
(`apps/server`, `/v1/chamber`): OpenChamber's, read on its laptop, and Claude
Code's and Codex's, posted by a hook on each computer while the user is away
from it (`apps/agent-hook`). Each new item buzzes, and off screen is a
notification that opens it. The page (where Settings → Pages puts it) stacks
them, each headed with who asks and where ("#3 · Claude Code on Studio");
while something waits, Bitty's face asks for it ("Agents: 2 waiting →" under
her eyes). A lone question is answered with a tap on its option; a form has
its fields (options, ticks, typed or spoken words through the keyboard) and a
Send; a tool's permission has Allow and Deny (never "always"), and for Claude
Code and Codex **On the computer**, which decides nothing and leaves it to the
terminal; a finished OpenChamber session has Reply. An item answered elsewhere
(on the computer) clears from the watch too.

### Tile and complication

A tile with Bitty's face (tap to talk), and a complication for the watch
face: her face, her icon, or her icon and name. Both open her listening.

## Faces

The face isn't drawn here. `packages/face` exports its moods for a round
screen to `app/src/main/assets/face/` (`--round`: the 32-cell face filling a
circle, with no frame), and the app plays those frames as the site plays the
panel: each cell an LED with a dark gap around it, 15 px on the watch. Bitty listens, thinks, speaks,
asks and goes offline with moods made for the watch. A reply ends happy, in
love when you thanked her (`Thanks.kt`), surprised on trouble, and sleepy when
she heard nothing. At rest she's idle by day and sleepy at night (the hours
her clock is sleepy, from the export) or on a low battery (`face/Resting.kt`),
so a glance tells you. After changing the face, export it here as well as for
the site (see the root `AGENTS.md`). The launcher icon is made from the same
export at build time.

## Build and install

Needs JDK 21 and the Android SDK (`local.properties` with `sdk.dir`, or
`ANDROID_HOME`).

```sh
./gradlew assembleRelease        # app/build/outputs/apk/release/app-release.apk
./gradlew testDebugUnitTest lintRelease
```

On the watch: Settings → Developer options → Wireless debugging, then pair and
install from a computer on the same Wi-Fi:

```sh
adb pair <watch-ip>:<pairing-port>          # asks for the pairing code
adb connect <watch-ip>:<port>
out=app/build/outputs/apk/release
adb push $out/app-release.apk /data/local/tmp/base.apk
adb push $out/baselineProfiles/0/app-release.dm /data/local/tmp/base.dm
sid=$(adb shell pm install-create -r | sed -E 's/.*\[([0-9]+)\].*/\1/')
adb shell pm install-write $sid base.apk /data/local/tmp/base.apk
adb shell pm install-write $sid base.dm /data/local/tmp/base.dm
adb shell pm install-commit $sid && adb shell rm /data/local/tmp/base.apk /data/local/tmp/base.dm
```

(`adb install` fails over wireless debugging on this watch; pushing the APK
first works.) The `.dm` beside the APK is its baseline profile: installed
with it, the watch compiles the app ahead of time (`adb shell dumpsys package
cool.bitty.watch | grep status=` says `speed-profile`); without it, every
start runs interpreted until the watch gets round to compiling it while idle
and charging, which makes Bitty slow to open. When wireless debugging drops
(it does when the watch sleeps), turn it on again; `adb mdns services` gives
the new port. Wear the release build: Compose is slow unoptimized. It's signed
with the computer's debug key, and reinstalling keeps the app's data only
when the key is the same, so build updates on the same computer.

For work on the screens, a debug build may talk plain HTTP to a test server
on the emulator's host: run `bitty-server` there on, say, port 18650
(`BITTY_PORT`), and pair the emulator with it (an adb pass from that server's
console, and `--es url http://10.0.2.2:18650/`). Only debug builds accept that one
address (`src/debug`); the build to wear refuses anything but HTTPS. Name
the emulator in every adb command (`adb -s emulator-5554 …`): adb also
connects to a real watch over wireless debugging when one is on the network.
To type over adb, tap the keyboard's keys (`adb shell input tap …`): text
sent with `adb shell input text` stays in the keyboard's own preview and
never reaches the app's field, so ✓ finds it empty.

### Pairing

The app asks for its Bitty's address the first time (or after **Settings →
Paired with → Forget it**), makes its own key, sends only the key's SHA-256,
and shows a six-digit code to type in the console (Settings → Watches, with
pairing open). Over adb, the console's **Pair over adb** gives a one-time
pass instead (`server/ProvisionReceiver.kt`, which only the shell and the
system may call):

```sh
adb shell am broadcast -n cool.bitty.watch/.server.ProvisionReceiver \
    -a cool.bitty.watch.PAIR --es url https://bitty.example.com --es pass "$PASS"
```

`Broadcast completed: result=-1` means it's paired. The key is kept encrypted
with a key in the watch's Keystore, and the app is excluded from backups;
uninstalling the app forgets it. A server that no longer knows the key (the
watch was unpaired in the console) sends the watch back to pairing.

### Making it the assistant

Settings → Apps → Choose default apps → Digital assistant app → Bitty, then
Settings → Advanced features → Customize keys → Home key → Press and hold →
Assistant. Or over adb:

```sh
adb shell cmd role add-role-holder android.app.role.ASSISTANT cool.bitty.watch
adb shell settings put global setting_home_key_long_press googlevoiceassistant/googlevoiceassistant
```

Keep the Google Assistant package (`com.google.android.wearable.assistant`)
installed when debloating the watch. One UI Watch offers "Assistant" for the
Home key only while that package exists, and it checks again on every app
install or removal: without it, the key falls back to Bixby (or to the power
menu), and Bitty no longer opens. The digital assistant role still sends the
key to Bitty, so the Assistant itself never runs; force-stop it so it doesn't
use memory. To restore it after a debloat:

```sh
adb shell cmd package install-existing com.google.android.wearable.assistant
adb shell settings put global setting_home_key_long_press googlevoiceassistant/googlevoiceassistant
adb shell am force-stop com.google.android.wearable.assistant
```

## Layout

```
app/src/main/java/cool/bitty/watch/
  BittyApp.kt          the app, which makes Bitty once
  Bitty.kt             Bitty herself: an exchange at a time, approvals, the chat
  BittyActivity.kt     her screen: opens listening, dims to her clock, wakes for answers
  BittyScreen.kt       the four pages; ApprovalScreen.kt, VoicePicker.kt, CommandsPage.kt
  BittyService.kt      her one ongoing activity: listening all day, and a run
                       going on with the wrist down
  Alerts.kt            buzzes and notifications
  BittyPush.kt         pushes from Bitty, through UnifiedPush; PushWork.kt what
                       they leave to be done at home
  BittyTile.kt, BittyComplication.kt
  ChatStore.kt, ChatLog.kt   the chat: one ordered queue, kept on the watch
  Http.kt              OkHttp calls, read off the caller's thread
  Reply.kt             the part of a reply that is said, as it streams in
  Commands.kt          what Bitty's server does at once, without asking Hermes
  Chamber.kt, ChamberPage.kt   what the agents wait on (the Agents page), and answering it
  TypeIn.kt            typing, with the watch's keyboard
  Wrist.kt, Overheard.kt   follow-ups: the arm up, and asides Hermes lets pass
  face/                the exported face, played as LEDs; the clock; still pictures
  wake/                her name: the keyword spotter, how a name splits into its
                       pieces and sounds, the phrases around it, who it's said to
  hermes/              the API server client, the key and how it gets there
  voice/               speech recognition and the watch's voice
app/src/main/assets/face/   written by bitty-face-export, never by hand
app/src/main/assets/notices.txt   the models and libraries shipped, with their
                            licences (Settings → Watch & server → Notices)
app/src/main/assets/vad/    Silero's voice detector (Git LFS, MIT), from sherpa-onnx's releases
app/src/main/assets/voice/  the user's voice print model (Git LFS): WeSpeaker's CAM++
                            trained on VoxCeleb (wespeaker_en_voxceleb_CAM++.onnx, from
                            sherpa-onnx's speaker-recongition-models release); WeSpeaker
                            is Apache 2.0, VoxCeleb CC BY 4.0
app/src/main/assets/wake/   the spotter's model (Git LFS), from sherpa-onnx's
                            kws-zipformer-gigaspeech-3.3M-2024-01-01 (Apache 2.0):
                            its int8 encoder, decoder and joiner, tokens.txt, and
                            bpe.vocab, its SentencePiece model's pieces and scores
                            (piece, a tab, score), which wake/Wordpieces.kt reads
```
