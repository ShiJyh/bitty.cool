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
approval or execute commands automatically. Web Push is available as an alternative mode with a compatible ntfy distributor,
not needed for periodic checks. The optional SSE server route remains backward compatible;
this watch build never opens it. Failed network checks use longer backoff.

## Shared ntfy / UnifiedPush mode (Watch 6, cn.6)

In Settings → Watch & server, there are independent **Enable ntfy push** and **Enable polling / recovery** switches. The default remains polling, with Push off. Install the official [ntfy Android FOSS APK](https://github.com/binwiederhier/ntfy-android/releases)
on the watch once, select your own HTTPS ntfy server in ntfy's settings,
enable UnifiedPush and allow ntfy to receive messages in the background.
MyBitty selects the installed ntfy distributor (package `io.heckel.ntfy`),
not Google Play services; other UnifiedPush apps on the same watch can share
it. No new secret or push topic is typed into MyBitty.

The existing Bitty server publishes RFC 8291 encrypted Web Push, using its
own VAPID key and existing watch registration/authentication. Add **only**
the hostname of the intended private ntfy server to the existing
`BITTY_PUSH_HOSTS` allowlist and recreate the existing Bitty server container
as required for an environment change. No new Bitty build, API, port, key or
migration is needed for a server already on cn.5. Configure ntfy with HTTPS,
a private persistent auth database, default-deny ACLs, an authorized watch
subscriber, and appropriate write-only access to UnifiedPush topics per
[UnifiedPush's ntfy guide](https://unifiedpush.org/users/distributors/ntfy/).
Prefer exact generated topic ACLs when feasible; never make unrelated
private topics publicly readable or writable. Do not use public ntfy.sh
as an implicit fallback. Never publish watch credentials or plaintext
approval commands.

If polling/recovery is enabled, MyBitty keeps its ordinary polling fallback until ntfy is installed,
the Bitty server has accepted a registration, and the first valid encrypted
message actually arrives. Once verified, its own foreground notification
and short polling stop; the shared ntfy app may still require its own
foreground notification. A unique network-constrained 15-minute WorkManager
job (only if polling/recovery is enabled) attempts catch-up using the same authenticated durable feed, and
refreshes registration when due. Android can defer this job; it does not
promise a fifteen-minute delivery bound. Registration failures or missing
ntfy restore normal polling when the OS permits the foreground service to
start; opening MyBitty also reconciles the state. Silent loss of a previously
verified connection may only be discovered at recovery or next opening,
so keep polling selected until a real test has passed. With polling/recovery off, no periodic catch-up is scheduled, even if Push is not verified. Switching modes
preserves pairing and receipt position, resets local battery baseline,
and unregisters MyBitty's own push subscription when leaving Push mode.
It never shuts down ntfy or another app's subscription.

To verify, notify an idle watch, confirm an encrypted push verifies and the
MyBitty status card goes away, then send and reject a harmless Codex approval.
Test separately over watch Wi-Fi and Bluetooth-only phone network, and
with the screen off for 30+ minutes. Check app battery statistics for both
MyBitty and ntfy; compare matched time windows against polling. No Xiaomi
real-device compatibility or energy saving is implied by a passing build.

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
