# The worker

The worker is Bitty's GPU: a small service on a machine with an NVIDIA card
that Bitty's server, and only it, talks to. It does three things:

- **Hearing**: what you say to the watch, with Whisper large-v3-turbo. The
  watch records until you stop talking and sends the sound through Bitty's
  server; the words come back in a fraction of a second.
- **Speaking**: Bitty's voice, with Kokoro (five English voices, and a few
  for each second language; Settings → Languages & voices on the watch or
  the console). A reply in the second language is said by its voice.
- **The night**: with Listen all day on, the watch records whenever someone
  talks nearby, in pieces of up to ten minutes. Each night, at the console's time (Listening → The night), Bitty's
  server sends the day's pieces to the worker one at a time. The worker
  writes down who said what (Whisper for the words, NVIDIA's Sortformer for
  the speakers in a piece, TitaNet voice prints to know them again across
  days, an AudioSet classifier to tell music apart), and the server keeps the
  lines in its database. It keeps the audio as long as the console says
  (Listening → Keeping, a week unless you change it), to play on a day's page
  and to transcribe again, and five seconds of each new voice, with the words
  said in them, to put a name to on the console.

Without a worker, the watch hears and speaks with its own (Google's speech
recognition and voices), and nothing is transcribed: what the watch records
waits on the server.

## What it needs

- An NVIDIA GPU with 8 GB of memory or more. On an RTX 3060 Ti, live hearing
  and speaking take about 3.5 GB, and with the night's models loaded beside
  them, about 4 GB.
- An x86-64 machine: the worker's image is built for it alone.
- The NVIDIA driver, 570 or newer (the worker's CUDA is 12.8, which RTX 30 to
  50 cards all run), and the
  [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html).
- About 10 GB of disk for the image and 5 GB for the models, downloaded from
  Hugging Face on first use into its data folder.

The models are other people's work, each under its own licence:
[Whisper large-v3-turbo](https://huggingface.co/openai/whisper-large-v3-turbo)
(MIT), [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) (Apache 2.0),
NVIDIA's [Sortformer](https://huggingface.co/nvidia/diar_streaming_sortformer_4spk-v2)
and [TitaNet](https://huggingface.co/nvidia/speakerverification_en_titanet_large)
(CC BY 4.0), the [AudioSet classifier](https://huggingface.co/MIT/ast-finetuned-audioset-10-10-0.4593)
(BSD 3-Clause) and Silero's voice detector (MIT).

The night's models load when the night starts and are freed after ten
minutes without a piece, so by day the card is the live hearing and
speaking's. While a piece is on the GPU (a few seconds each), the watch hears
and speaks on its own rather than wait.

## Running it

On the server's machine, install.sh's worker profile runs it. Elsewhere, see
[connections.md](connections.md#a-worker-on-another-machine). Either way it
reads its token from `/data/token`, the same token as the server's
`BITTY_WORKER_TOKEN_FILE`.

Its settings, all optional:

| Variable | What for |
|---|---|
| `BITTY_WORKER_VOCABULARY` | Words to hear right, comma-separated: names of your machines, apps and people, given to Whisper as a hint. |
| `BITTY_WORKER_ASR_URL`, `BITTY_WORKER_ASR_MODEL`, `BITTY_WORKER_ASR_KEY_FILE` | A transcription server to hear with instead of the worker's own Whisper ([below](#a-transcription-server-of-your-own)). |
| `BITTY_WORKER_PORT` | With install.sh's worker profile, the port it answers on, on the machine's own address `127.0.0.1` alone: 8660 unless set. Set it before install.sh asks about the worker, which puts it in `BITTY_WORKER_URL`. |

## A transcription server of your own

By default the worker hears with its own Whisper on its GPU. If you already
run a transcription server that other apps share, such as
[Speaches](https://speaches.ai), the worker can hear with it instead, live and
at night: set `BITTY_WORKER_ASR_URL` (its OpenAI-compatible address, such as
`http://host:8000/v1`) and `BITTY_WORKER_ASR_MODEL` (the Whisper model it
should use), and `BITTY_WORKER_ASR_KEY_FILE` if it wants a key. The worker then
doesn't load Whisper at all, and its GPU holds only the voice and the night's
other models.

What Bitty relies on still holds: the worker cuts out what isn't speech before
sending (Silero's voice detector, on its CPU), gives the vocabulary as the
prompt, drops segments the server rates as likely no speech or barely sure of
(when it says, as Speaches and OpenAI's `verbose_json` do), and keeps each
word's time for telling the speakers apart. Whisper's tokens, as whisper.cpp's
server gives them, are joined into words within a segment, except in a
language written without spaces (Chinese, Japanese, Thai and a few more), where
each keeps its own time. A night's piece the server hears in a language that
isn't one of yours is heard again in the likeliest of yours, when it says how
likely each is (`language_probabilities`), else in the first. For that, the
server must detect the language: whisper.cpp's assumes English unless started
with `--language auto`. Started with `--vad`, whisper.cpp gives words' times with the
silences it cut taken out; the worker puts them back in their segments, good
to about a second. Without it they're exact, and the worker cuts silence
itself before sending anyway.

While the server doesn't answer, the watch hears with its own, and the night
stops and tries again the next night.

## The night's judge

A language model can read what each voice in a piece said and say which are
played back (a TV, a video) rather than people there, so the day's summary
leaves them out. Without one, music is still told apart, and your marks on the
console (Voices) still count; with one, your marks still win.

The judge is any OpenAI-compatible chat endpoint that the worker can reach:
llama.cpp's server (`llama-server`, `http://host:8080/v1`), Ollama
(`http://host:11434/v1`), vLLM, or a hosted service. The easy choice is a
small instruct model on a GPU at home, such as a 4B model in llama.cpp's
server: if it's the worker's own card, mind its memory (the worker takes
about 4 GB during the night), and have the server unload the model when idle.

Set the judges on the console (Listening → The night's judge): one or more, in
the order the worker tries them, the next when one fails or doesn't answer
(one that failed rests for half an hour). The console shows whether each
answers the worker and lists its model. Until a list is saved there, the
server's `BITTY_JUDGE_URL` and `BITTY_JUDGE_MODEL` (and `BITTY_JUDGE_KEY_FILE`)
are the one judge. The server sends the judges, keys included, with each
piece; the worker keeps none.

A judge on a hosted service is sent what was said in the recordings. Keep it
on your own network unless you mean otherwise.

## The languages

Bitty's settings (Listening → The night) name the languages spoken around you,
as two-letter codes (`en`, `es`, `de`…). Whisper is held to them: on a short
or noisy piece it may otherwise guess another language and write nonsense in
it. Live hearing on the watch is English, and the second language when you
set one (Settings → Languages & voices, on the watch or the console: Hindi,
Spanish, French, Italian or Portuguese): Whisper is held to those two, says
which it heard so she answers in it, and writes Hindi in Devanagari. For the
second language at night too, add its code to the night's languages.

## Checking it

`docker compose exec server bitty-server doctor` says whether the worker
answers. The console's Listening page says how the last night went and can
run one now; the worker's log (`docker compose logs worker`, or
`docker logs bitty-worker`) says how long each piece took, never what was
said.

The worker's HTTP API, for reference, is in
[apps/worker/README.md](../apps/worker/README.md).
