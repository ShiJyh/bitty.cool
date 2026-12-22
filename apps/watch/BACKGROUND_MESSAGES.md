# Watch 6 background notification checks

The optional background notification service is independent of the microphone,
ambient recording, wake words and active Hermes tasks. It uses paired-device
HTTPS and checks for new notifications **every two minutes by default**, with
no persistent socket, TCP heartbeat or wake lock. The Watch 6 personal/test
APK enables it when paired; other builds default off. Settings → Connection →
Background notification checks can stop it at any time. The quiet foreground
notification displays the server interval or legacy status. In Connection,
open the background status notification settings to hide that channel if your
watch supports it; leave the separate messages and approvals channel enabled.
Android can still display or manage foreground services independently. Android Doze and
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

With a compatible upgraded server, polling can use a durable cursor and a
bounded, expiring event history. The watch advances the cursor only after
processing events and any requested board resync; an unsuccessful board check
is retried without acknowledging the new cursor. Legacy servers still use the
in-memory replay/board fallback. Approval decisions always require the active
board item and a user tap; persisted notifications never recreate an expired
approval or execute commands automatically. Web Push remains
available if a compatible distributor is installed but is not required for
periodic checks. The optional SSE server route remains backward compatible;
this watch build never opens it. Failed network checks use longer backoff.

## Connection and battery diagnostics

Connection shows the last successful check, completed checks (success/failure),
last duration, most recent battery level, and whole-watch percent/hour estimate
after at least 30 minutes off the charger. Changes are sampled during existing
polls (and when the screen is opened), with no extra scheduled wakeups.
Charging, a rising level, clock going backward, or a 24-hour window resets the
discharge baseline. Do not mistake this for app-specific energy: compare Android
`dumpsys batterystats --charged cool.bitty.watch.watch6bg` and controlled on/off
trials. The counters are local to the pairing and measured per completed check
cycle, not per HTTP request.

The optional metrics switch sends only battery percentage, charging status,
completed check counts and last latency in the existing authenticated poll. No
voice, location or separate endpoint is sent; turning it off keeps measurements
local. Older servers may ignore these fields. The private web console can show
them on a compatible server. Doze can postpone same-device measurements.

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
   Roll back the Bitty server image/config if necessary, keeping data. To roll back the watch without erasing pairing, rebuild the previous source using the same signature and a higher versionCode; uninstalling or installing a differently signed build loses access to existing app data.

## Locally packaged personal face

The personal APK optionally contains a private 480×480 animated GIF at
`assets/personal_face.gif`. It replaces the main face only; the MyBitty robot launcher is separate
and ambient clock is unchanged. It stops animation when offscreen, ambient
or the Activity is not resumed. The source tree and public CI artifact do
not contain the personal image. The private packager inserts it locally,
zipaligns and signs with the user's separate protected test key, then verifies
the final package. Do not replace an installed differently signed APK.
