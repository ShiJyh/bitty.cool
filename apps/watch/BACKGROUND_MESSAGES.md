# Watch 6 background notification checks

The optional background notification service is independent of the microphone,
ambient recording, wake words and active Hermes tasks. It uses paired-device
HTTPS and checks for new notifications **every two minutes by default**, with
no persistent socket, TCP heartbeat or wake lock. The Watch 6 personal/test
APK enables it when paired; other builds default off. Settings → Connection →
Background notification checks can stop it at any time. The quiet foreground
notification displays the server interval or legacy status. Android Doze and
Xiaomi battery management can delay checks; two minutes is the requested
interval, not a guaranteed worst-case notification latency.

## Server setup and configurable interval

Rebuild **only the Bitty server** from this fork; keep all existing data,
paired watches, `.env`, `/data`, database, reverse proxy, Hermes config and
voice-lite worker. The new endpoint `GET /v1/watch/notifications` uses the
existing paired-watch bearer auth, short JSON response and `Last-Event-ID`
cursor. No new port, certificate, SSE settings or Google service needed.
Use a safe source checkout with LFS assets, preflight free disk and build the
image separately, then update/recreate only the existing `server` container
with `--no-deps` after backup. Smoke-test `/health` and a paired-watch poll.

Configure `BITTY_WATCH_POLL_SECONDS=120` in the server environment (60–3600
seconds; recreate server after changes). Optional **live tuning**, without
restart: set `BITTY_WATCH_POLL_SECONDS_FILE=/data/settings/watch_poll_seconds`
(or a file under the existing private `/data` volume) and write e.g. `120`
into it. The server reads it on each check, falling back to the environment
value if absent/invalid, and clamps to 60–3600 seconds. The watch obeys the
returned interval and shows it in Settings. Old servers without the new
endpoint fall back to the existing pending-agent list every 120 seconds;
after a few checks they probe for the new API again. Legacy mode recovers
pending approvals/completions, not arbitrary Hermes push notifications.

Notifications use a bounded replay ring (128 events; memory only). A reconnect
or server restart resyncs the current approval board. Expired push events are
ignored; no command is approved or executed automatically. Web Push remains
available if a compatible distributor is installed but is not required for
periodic checks. The optional SSE server route remains backward compatible;
this watch build never opens it. Failed network checks use longer backoff.

## Verification on the watch

1. Install the private test APK (`cool.bitty.watch.watch6bg`), pair, verify
   Settings status shows “every 120 seconds” or old-server fallback. Confirm
   microphone/all-day listening is disabled unless explicitly turned on.
2. Exit the UI and turn off the screen. Submit a harmless test permission
   card from MBA; check that the notification appears **before reopening**
   Bitty, then reject it and verify MBA receives the refusal. Repeat after
   10 and 30 minutes idle, after switching network, and after brief outage.
3. Compare battery change over a fixed 2-hour interval with the switch on
   and off at comparable network and usage. Actual Xiaomi power management
   is unverified; the service never holds a wake lock for periodic checks.
4. Verify toggling off removes the foreground notification and stops checks.
   Roll back only the Bitty server image/config if necessary, keeping data.

## Locally packaged personal face

The personal APK optionally contains a private 480×480 animated GIF at
`assets/personal_face.gif`. It replaces the main face only; the stock launcher
and ambient clock are unchanged. It stops animation when offscreen, ambient
or the Activity is not resumed. The source tree and public CI artifact do
not contain the personal image. The private packager inserts it locally,
zipaligns and signs with the user's separate protected test key, then verifies
the final package. Do not replace an installed differently signed APK.
