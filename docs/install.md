# Install Bitty

This guide takes you from nothing to talking to Bitty on your watch. You run
Bitty's server on a machine of yours, give it HTTPS, install the watch app
and pair the watch. The assistant (Hermes or OpenClaw), a GPU worker,
OpenChamber and Home Assistant are optional and can be connected later
([connections.md](connections.md)).

It takes about half an hour, most of it on the watch.

## What you need

- **A machine that's always on**: Linux, x86-64 or ARM64, with
  [Docker Engine](https://docs.docker.com/engine/install/) and Docker Compose
  2.24 or newer, which your user may run without `sudo` (the `docker`
  group). A Raspberry Pi 4 or 5 is enough for the server itself. Docker
  Desktop on macOS or Windows won't do: the server uses the host's network.
- **HTTPS for it**, one of:
  - a domain whose DNS points at the machine, with ports 80 and 443 reaching
    it (Bitty's compose file runs Caddy, which gets the certificate);
  - a Cloudflare account and a domain on it, for a Cloudflare Tunnel: nothing
    to open on your router;
  - a reverse proxy you run already.

  The watch talks only HTTPS, so a plain `http://` address won't pair.
- **A Wear OS watch** on Wear OS 5 or newer (Android 14, API 34), and a
  computer with `adb` ([Android SDK Platform Tools](https://developer.android.com/tools/releases/platform-tools))
  on the same Wi-Fi, to install the app.
- **Optional**: [Hermes Agent](https://github.com/NousResearch/hermes-agent)
  or [OpenClaw](https://github.com/openclaw/openclaw), which makes Bitty an
  assistant you can ask anything. Without one the watch runs its commands and
  Home Assistant's, and says no assistant is connected for anything else.
- **Optional**: an NVIDIA GPU with 8 GB of memory on an x86-64 machine, for
  the worker: better hearing and speaking than the watch's own, and the
  transcription of what the watch hears all day ([worker.md](worker.md)).

## 1. Get Bitty

On the machine, check out the latest release (its tag is on the
[releases page](https://github.com/avilabss/bitty.cool/releases/latest);
`v1.0.1` here):

```sh
git clone --branch v1.0.1 https://github.com/avilabss/bitty.cool.git
cd bitty.cool/deploy
```

The checkout's release decides which of Bitty's images run, so the server
matches the watch app of the same release.

Everything Bitty keeps goes in `deploy/data/` and `deploy/.env`, both private
to the machine (install.sh makes them readable by you only).

## 2. Run install.sh

```sh
./install.sh
```

It asks for:

- **Bitty's address**, such as `https://bitty.example.com`: what your watch and
  your browser will use.
- **Your time zone**, such as `Europe/Berlin`: the days and the night's
  transcription follow it.
- **How HTTPS is done**:
  1. **Caddy**: your domain must already point at this machine, and ports 80
     and 443 must reach it.
  2. **Cloudflare Tunnel**: in Cloudflare Zero Trust, create a tunnel, copy its
     token for install.sh, and give it a public hostname for Bitty's address
     with the service `http://127.0.0.1:8650`.
  3. **Your own proxy**: send Bitty's address to this machine's port 8650. Turn
     off response buffering for it (a reply streams in as it's written) and
     allow request bodies of 25 MB. install.sh asks for your proxy's address,
     the only one Bitty believes about who's behind it.

  With Caddy or a tunnel, the server listens on this machine alone; with your
  own proxy, on every address, so keep port 8650 closed to anything but it.
- **A worker**: whether this machine has the GPU, or the address of a worker
  elsewhere ([worker.md](worker.md)).
- **The assistant**: Hermes's API server and its key, or OpenClaw's gateway
  and its token, which install.sh uses once to pair Bitty with OpenClaw: it
  prints an `openclaw devices approve <id>` to run on the gateway's machine,
  waits for it, and deletes the token once paired.
- **OpenChamber's addresses** and a client token made in it, and optionally
  SSH to its computer ([connections.md](connections.md#openchamber-coding-agents)).
- **The console's password**, 12 characters or more.

For a connection you don't have, press Enter (or type `none`): install.sh
remembers that and doesn't ask again.

Then it downloads Bitty's images, starts them and runs `bitty-server doctor`,
which says what's set up and whether each part answers:

```
ok   state folder: /data/state
ok   public address: https://bitty.example.com
ok   time zone: Europe/Berlin
ok   console password: /data/secrets/console_password
ok   database: schema 5
ok   push key: /data/state/push_key.pem
--   pushes: no watch paired yet (sending through fcm.googleapis.com)
--   assistant: none: the watch runs only its commands
--   Hermes: not connected
--   OpenClaw: not connected
--   worker: not connected
--   Home Assistant: not connected
--   OpenChamber: not connected

All set up parts answer.
```

`--` is a connection you didn't set up, which is fine. A `FAIL` line says what
to fix. After fixing it, run `./install.sh` again: it starts what changed,
restarts the server (which reads some files only as it starts) and asks the
doctor again.

Run `./install.sh` again any time: it keeps your answers and secrets and asks
only for what's missing. `./install.sh --again` asks everything again,
keeping the secrets.

## 3. Open the console

Go to `https://<your address>/console/` and log in with the console's
password. **Now** shows what's connected and what waits for you.

## 4. Install the watch app

Download `bitty-watch.apk` and `bitty-watch.dm` from the release you checked
out (the [latest release](https://github.com/avilabss/bitty.cool/releases/latest)).
The `.dm` is the app's baseline profile: installed with it, the watch compiles
Bitty ahead of time; without it, she's slow to open for days.

On the watch: **Settings → About watch → Software**, tap **Software version**
seven times to turn on developer options; then **Settings → Developer options
→ Wireless debugging** on. Under **Pair new device** it shows an address,
port and code. On the computer, on the same Wi-Fi:

```sh
adb pair <watch-ip>:<pairing-port>     # asks for the code the watch shows
adb connect <watch-ip>:<port>          # the port under Wireless debugging itself
adb install-multiple bitty-watch.apk bitty-watch.dm
```

On some watches `adb install-multiple` fails over wireless debugging; then
push both and install from the watch's side:

```sh
adb push bitty-watch.apk /data/local/tmp/base.apk
adb push bitty-watch.dm /data/local/tmp/base.dm
sid=$(adb shell pm install-create -r | sed -E 's/.*\[([0-9]+)\].*/\1/')
adb shell pm install-write $sid base.apk /data/local/tmp/base.apk
adb shell pm install-write $sid base.dm /data/local/tmp/base.dm
adb shell pm install-commit $sid && adb shell rm /data/local/tmp/base.apk /data/local/tmp/base.dm
```

To open Bitty by holding the watch's key, make it the assistant: **Settings →
Apps → Choose default apps → Digital assistant app → Bitty**. On Samsung
watches also set **Settings → Advanced features → Customize keys → Home key →
Press and hold → Assistant**, and keep the Google Assistant app installed if
you remove apps from the watch: One UI Watch offers "Assistant" for the key
only while it's there (it never runs; Bitty gets the key).

## 5. Pair the watch

1. In the console: **Settings → Watches → Pair a watch**. Pairing stays open
   for ten minutes.
2. On the watch, open Bitty: it asks to be paired. Tap **Its address**, type
   Bitty's address (`bitty.example.com` is enough), and tap Done.
3. The watch shows a six-digit code. The console lists the watch asking, with
   where it's asking from; type the code there and press **Pair**.

The watch shows Bitty's face. It made its own key, which never left it; the
server keeps only the key's fingerprint. To pair over adb instead (no typing
on the watch), press **Pair over adb** in the console and run the line it
shows.

Bitty asks for the microphone and notifications the first time she needs
them. Say something: with an assistant connected she answers; without one, try a
command ([connections.md](connections.md#machines-to-wake) adds machines to
wake).

## 6. Connect what you have

[connections.md](connections.md) connects Hermes or OpenClaw, a worker on another machine,
OpenChamber and Home Assistant.

## Updating

Check out the new release's tag and run install.sh, which downloads its
images and restarts what changed; then install that release's watch app as in
step 4 (it installs over the old one and keeps its pairing):

```sh
git fetch --tags && git checkout v1.0.1     # the new release's tag
./install.sh
```

## Backing up

Everything is in `deploy/.env` and `deploy/data/`: the secrets, the paired
watches and settings (`data/server/state`), the database (`data/database`)
and the recordings waiting for the night or kept to be played
(`data/server/ambient`). Back them up with Bitty stopped
(`docker compose stop`) and `sudo`, since the containers write some of them
as root. The recordings and the database are what people around you said:
keep them out of backups that leave your network. Never run `git clean -x` in
the checkout: `data/` and `.env` are ignored by Git, so it deletes them.

## Building it yourself

To run Bitty from the checkout rather than the released images (to work on
it, or on a machine the images aren't built for), add
`COMPOSE_FILE=compose.yml:compose.build.yml` to `deploy/.env` (before the
first run, a new `.env` with just that line will do) and run
`./install.sh`: it builds the server (and the worker, with its profile)
instead of downloading them. The worker's image is about 9 GB.

## When something's wrong

- **The watch says it can't reach the address**: open
  `https://<your address>/health` from a phone off your Wi-Fi. It should say
  `{"status": "ok"}`. If it doesn't, the HTTPS step isn't working:
  `docker compose logs caddy` or `docker compose logs tunnel`.
- **"Pairing isn't open"**: pairing closes after ten minutes, and when you
  close it. Open it again in the console.
- **No messages on the watch**: messages reach the watch by Web Push, through
  Google Play services on the watch; nothing to set up on the server. The
  console's Settings shows each watch with a lit LED once it's registered for
  messages; open Bitty on the watch once after pairing. `bitty-server doctor`
  says how many watches are registered, and names a watch whose app is older
  than the server (update it), whose push service refused the server's key
  (after the server's state folder was reset: open Bitty on the watch), or
  that registered on a push service no longer in `BITTY_PUSH_HOSTS` (add its
  host back, or nothing is sent to it).
- **The console won't log in**: it needs HTTPS (its cookie is secure-only).
  Five wrong passwords lock that address out for 15 minutes.
- **Logs**: `docker compose logs -f server`. Bitty never logs what's said.
