# Watch 6 direct background messages

The optional direct message service is independent of the microphone, ambient
recording, wake words and active Hermes tasks. It uses the watch's existing
paired device key and HTTPS origin. The dedicated Watch 6 background test
APK enables the switch when paired; other builds default off. The switch is
in Settings → Connection → Keep message connection. The quiet foreground
notification shows whether it is connected, in legacy mode or reconnecting.
Disable the switch to cancel networking and stop that service. It does not
request new permissions, acquire a wake lock, send audio or auto-approve any
command. If an Android reboot permits, it restarts only the opted-in message
service; otherwise opening the app restarts it.

## Server

Rebuild the Bitty server from this fork (existing data and paired devices are
unchanged; keep `.env`, the database, `/data`, reverse proxy and Hermes config).
Use the existing source-build mechanism in `deploy/compose.build.yml`, check
which service/ports are actually deployed before any changes, and rebuild only
`server`. Do not enable the stock GPU Worker for this feature. The optional
CPU voice-lite Worker can continue separately. The new endpoint is
`GET /v1/watch/events`, protected by the same paired-watch bearer auth;
it returns `text/event-stream`. Keep HTTPS and allow this existing route's
streaming response through the reverse proxy (no buffering, timeout > 80s).
No additional public port is needed. Do not log Authorization headers or
message bodies. Turn off buffering for this route only if needed.

- Server heartbeat every 50 seconds (SSE comment, no message animation).
- Client read timeout 80s, reconnect backoff 2s to 120s plus jitter, no wakelock.
- Web Push and SSE share original message IDs, so duplicate delivery is filtered.
- Up to 128 in-memory events replayed after a reconnect in the same process;
  new streams and server restarts refresh the actual pending agent board.
  Expired messages are dropped; this is **not** a durable offline message queue.
- A forgotten watch's credentials are checked again for every event/heartbeat.
  Existing HTTPS and per-watch authorization are preserved. Never auto-approve.
- Older unchanged servers return 404: the app safely falls back to polling
  current agent approvals and completions every 2 minutes, retrying SSE after
  30 minutes. Arbitrary Hermes push messages are not recoverable through that
  legacy board. This mode trades immediacy for lower network activity.

## Verification

1. Install test APK (`cool.bitty.watch.watch6bg`), pair, verify background
   notification says direct connection (or legacy 2-minute checking if server
   not upgraded). Keep the app visible only for initial setup. Confirm
   microphone/all-day recording remains off.
2. Leave the app and turn off the display. From MBA run a harmless test
   permission card. Measure notification latency and return a reject decision.
   Repeat after 10 and 30 minutes idle, after Wi-Fi/cellular switch and after
   a brief network outage. Never execute a real command to test a card.
3. With the app enabled, record battery percentage and system battery usage
   over a fixed interval. Repeat on comparable network and usage with the
   switch disabled. This measures the actual Xiaomi ROM's behavior; the code
   cannot guarantee Android won't suspend the connection under battery saver.
4. Verify disabling the switch stops the foreground-message notification and
   persistent connection. Restore the previous server image/config if needed.

Supports the current Bitty server through legacy polling even before the new
server is deployed; realtime direct delivery needs the new SSE endpoint.

## Optional locally packaged personal face

A personal build may add a private 480×480 animated GIF as
`assets/personal_face.gif` in the APK. The app detects the optional asset;
when absent it continues using Bitty's original face assets. It stops the GIF
when offscreen, ambient or the app is paused. Personal images are **not**
part of the source checkout or public CI artifact. A personal packager can
insert the asset into the verified unsigned/re-signed package with the
app owner's separate signing key, zipalign and verify the final APK. Do not
mix public and personal APK signatures or uninstall a working app to handle
a signing mismatch without verifying the package and data.
