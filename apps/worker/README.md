# Bitty's worker

Bitty's GPU: hearing, speaking and the night's transcription, as a small HTTP
service on an NVIDIA card. Only Bitty's server talks to it, with a token of
their own. [docs/worker.md](../../docs/worker.md) says what it does and how to
run it; this page is its API and how to work on it.

- **Hearing** (`hear.py`): Whisper large-v3-turbo through faster-whisper,
  English, with Silero's voice detector and Whisper's own no-speech and
  confidence scores dropping what isn't speech. `BITTY_WORKER_VOCABULARY`
  (comma-separated) is given to Whisper as words to hear right. With
  `BITTY_WORKER_ASR_URL` and `BITTY_WORKER_ASR_MODEL` (and a key in
  `BITTY_WORKER_ASR_KEY_FILE`), an OpenAI-compatible transcription server
  hears instead, live and at night, and Whisper isn't loaded here: Silero runs
  here on the CPU and only the speech is sent, as FLAC, with the vocabulary as
  the prompt; segments are dropped by the same scores when the server gives
  them (`verbose_json`), and the night's words come with their times.
- **Speaking** (`speak.py`): Kokoro-82M: five English voices, and one or
  two for each second language (Hindi, Spanish, French, Italian, Portuguese:
  those Kokoro says with espeak-ng alone; a Hindi voice says Hindi in
  Devanagari mixed with English in Latin letters). English is loaded at the
  start, another language the first time it speaks.
- **The night** (`night.py`): one piece (up to ten minutes) at a time. The live ears
  hear the words, Sortformer splits the speakers in the piece (up to four at
  once), TitaNet voice prints tell who they are across pieces (`speakers.py`:
  a voice keeps up to eight prints, one for each way it's heard (a room, a
  distance; each presenter of what the user merged into the TV), and a
  speaker is as alike a voice as its nearest print, which learns from them
  when they're close and gets a new one beside it when they're not;
  a print is made from where no one else talks, a voice marked background is
  matched only when closer than anyone else would be, a match that can't tell
  two voices apart doesn't change either's prints, and someone heard less than
  five seconds who sounds like no one known gets no voice), and an AudioSet
  classifier hears music, which is left out of the words and noted as music
  (`media.py`). With a judge (`judge.py`, any OpenAI-compatible endpoint, which
  Bitty's server sends with each piece), a language model says which voices
  are played back. A new voice's five-second sample comes back with the words
  said in it. The night's models load on the
  first piece (or `prepare`) and free themselves after ten idle minutes.

The GPU does one thing at a time (a single thread), and only GPU work goes on
it: the night's models load beside it, and the judges and a transcription
server are waited on off it. While a piece is on it, hearing (with Whisper
here) and speaking answer 503 at once, and the watch does them itself.

## API

Every route but `/health` wants `Authorization: Bearer <token>`, the token in
`$BITTY_WORKER_TOKEN_FILE` (default `/data/token`).

- `POST /v1/hear`: 16 kHz mono signed 16-bit PCM, up to 35 s (it may stream in
  as the user speaks), or a short Ogg (`Content-Type: audio/ogg`), with
  `?languages=en,hi` (what the user speaks, English unless given: Whisper is
  held to them) and `names=` (her names, spelled as given, in any alphabet). Answers `{"text",
  "language", "seconds", "took"}`, `language` the one of those it was heard in.
- `POST /v1/say` with `{"text", "voice"}` (`voice` may be null: the first):
  24 kHz mono signed 16-bit PCM, `Content-Type: audio/L16`, `X-Sample-Rate`.
- `GET /v1/voices`: `[{"id", "name", "about", "language"}]`.
- `GET /v1/night`: `{"state": "unloaded" | "loading" | "ready" | "failed",
  "error"}`. `POST /v1/night/prepare` starts loading the night's
  models (downloading them the first time) and answers 202 at once.
- `POST /v1/night/piece`, multipart: `meta`, JSON `{"languages": ["en", …],
  "voices": {"voices": [{"id", "name", "prints": [{"print", "seconds"}],
  "print", "seconds", "background", "sample"}], "next": n}, "judges": [{"url",
  "model", "key"}]}` (the judges,
  in the order to try them; none: nothing is judged), and `audio`, the
  piece's Ogg. Answers `{"lines":
  [{"start", "end" (seconds into the piece), "voice" (or null), "text",
  "media"?, "music"?}], "voices": [{"id", "prints", "print", "seconds",
  "media_seconds", "new", "heard"}] (only the voices this piece heard), "next",
  "samples": {voice: {"audio" (Ogg, base64), "text"}}}`. 422 for audio that
  can't be read. Each print is the average of one way the voice is heard,
  with the seconds it learned from; `print` beside them is their average,
  weighted by those seconds, the one print a voice had before. The server
  and the worker are updated apart, so each side reads `prints` and falls
  back on `print`: a voice sent with only `print` (an older server) has it
  as its only print, learned from all its `seconds`, and the `print` in the
  answer is what such a server keeps. `heard` is what the voice learned
  from in the piece, in order: `[{"print" (the speaker's, of unit length;
  null when the match was unsure and taught nothing), "seconds"}]`, so the
  server can learn the same into a voice the user changed while the piece
  was here (merged another into it, say) instead of writing back prints
  made from the voice as it was sent.
- `POST /v1/judges/check` with `{"judges": [{"url", "model", "key"}]}`:
  whether each answers and lists its model, `{"judges": [{"answers", "model"
  (true, false, or null when it lists none), "error"?}]}`, for the console.
- `GET /health`: no token.

## Working on it

```sh
uv sync              # torch, NeMo and the rest: several GB
uv run pytest        # stand-ins for the models; no GPU needed
uv run ruff check
```

The image (`Dockerfile`, about 9 GB, nearly all of it torch's CUDA libraries)
needs the NVIDIA driver and container toolkit on the host, and a volume at
`/data` for the token and the models' cache (`/data/hf`).
