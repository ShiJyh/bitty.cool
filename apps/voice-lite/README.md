# Bitty Voice Lite (CPU, live Mandarin)

This is a private worker implementing the existing Bitty 1.0.1 live speech
contract: `POST /v1/hear` (16 kHz mono little-endian PCM), `GET /v1/voices`,
`POST /v1/say` (24 kHz PCM). No change is required to the installed Bitty
server, database, public HTTPS address or paired watch for the worker API.
The Watch 6 China ROM has no Android `RecognitionService`; after connecting
this worker, the watch uses its ordinary microphone to capture speech, then
sends it to its existing Bitty server, not a third-party endpoint.

The default model is multilingual **faster-whisper base, CPU int8**, Mandarin
(`zh`). Use `tiny` if the host is small; use `auto` for automatic language
detection. A dedicated speech server (or an explicitly configured compatible
transcription API) can replace CPU inference if your Hermes host lacks RAM or
latency is too high. No GPU or Google framework is required. The first model
load needs model files from Hugging Face or a local staged model directory.
Estimate and verify RAM/disk/latency before enabling on a shared server.

## Configure (on the server, separate Python venv)

1. Verify Bitty v1.0.1, existing worker settings, free RAM/disk, and port 8661.
   If a working worker is already configured, do not overwrite it without
   permission. Back up the existing Bitty `.env` and Compose configuration.
2. Create a separate venv, install `requirements.txt`, and configure a new
   random token (at least 32 chars) in a mode-0600 file in Bitty's existing
   host `data/server/secrets/` directory. Never put tokens or keys in Git.
3. Start `python voice_lite.py` under a supervised systemd service (dedicated
   unprivileged service identity with read access to the token and models).
   Its environment: `BITTY_LITE_TOKEN_FILE=/absolute/host/token/path`,
   `BITTY_LITE_PORT=8661`, `BITTY_LITE_MODEL=base`,
   `BITTY_LITE_LANGUAGE=zh`, `BITTY_LITE_CPU_THREADS=2`. It binds only to
   `127.0.0.1`. For Docker Bitty server host-network mode, the same loopback
   is accessible to the server; if not host-network, use a private Docker
   network instead of exposing a public port. Use the server's existing
   model-download network configuration; no proxy needed on the watch.
4. Verify `GET http://127.0.0.1:8661/health`, then authenticate `/v1/voices`
   and exercise `/v1/hear` with an explicitly consented synthetic Mandarin
   16 kHz mono signed 16-bit PCM sample. Record latency and error status,
   not the audio or authorization token. A 25-second watch-side ASR timeout
   applies. If latency is too high, prefer a smaller CPU model or existing
   ASR API. **Do not send credentials or personal recordings in chat.**
5. If verification passes, set `BITTY_WORKER_URL=http://127.0.0.1:8661` and
   `BITTY_WORKER_TOKEN_FILE=/data/secrets/<token filename>` in the Bitty
   server configuration; recreate only its server container as required
   (short interruption). Do not change DB, Hermes gateway or reverse proxy.
   Verify Bitty `/health`, the console worker status and a new watch voice
   exchange. Revert the two worker variables and restart only Bitty server
   if the new backend causes trouble.
6. Under Watch Settings choose server recognition (auto also falls back to it
   when Android has no recognizer). On Chinese-system watches, Mandarin
   is automatically selected even if an older server has no shared `zh`
   option. A rebuilt fork server can explicitly select Mandarin in the
   console; rebuilding it is optional for the China ROM + live voice use.

## Optional speech synthesis (local, not required for ASR)

Install `piper-tts` in the separate venv, stage a licensed Mandarin voice
model (`.onnx` plus `.onnx.json`) and set `BITTY_LITE_PIPER_ZH_MODEL` to its
absolute local model file. For English optionally configure
`BITTY_LITE_PIPER_EN_MODEL`. The service loads the voice once and converts
its mono signed 16-bit WAV to Bitty's 24 kHz PCM. Test synthesis with a
synthetic Mandarin phrase; if no TTS model is configured Bitty remains
usable by text, or tries the watch's own Chinese TTS. Don't enable overnight
recording or transcription with this live-only worker; it has no such engine.

## Optional OpenAI-compatible ASR

Only if explicitly desired and the operator approves forwarding voice to the
configured provider, set `BITTY_LITE_ASR_URL` to the complete trusted
`/v1/audio/transcriptions` URL, `BITTY_LITE_ASR_MODEL` to its transcription
model, and `BITTY_LITE_ASR_KEY_FILE` to a separately protected API key file.
This uses WAV multipart uploads, no model weights locally. No API key is sent
to the watch. With `BITTY_LITE_LANGUAGE=auto`, ensure the provider returns a
language field or use an explicit `zh`. No remote provider is used by default.

## Tests

`python -m unittest -v test_voice_lite` tests auth, input validation,
transcription response, speech response and sample-rate conversion using
fake engines; it does not download models or send audio outside the test.
Actual ASR/TTS model performance and Watch 6 microphone capture require
physical/server verification.
