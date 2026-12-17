"""Bitty's ears: speech to text, live (in the languages the user speaks to
her: English, or English and a second language) and for the night's words.

Two kinds, the same to the rest of the worker:

- `Ears`, the default: Whisper large-v3-turbo (faster-whisper) on this GPU.
- `RemoteEars`, when BITTY_WORKER_ASR_URL is set: an OpenAI-compatible
  transcription server (`POST /audio/transcriptions`, such as Speaches),
  shared with other apps; Whisper is then never loaded here.

Either way what Bitty relies on holds: Silero's voice detector cuts what
isn't speech first (faster-whisper's, on the CPU for the remote kind), a
segment Whisper rates as likely no speech or barely sure of is dropped live,
the vocabulary is the prompt, the night's words come with their times for the
speaker split, and the night is held to the languages spoken around the user.
"""

import io
import json
import logging
import os
import urllib.request
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple

import numpy as np

from bitty_worker.speakers import Word

log = logging.getLogger("bitty-worker.hear")

MODEL = "large-v3-turbo"
RATE = 16_000
# the longest question heard: as much as Bitty's server passes on
MAX_SECONDS = 35
# a segment more likely than this to be no speech, or decoded with an average
# log-probability below UNSURE, is taken for noise
NO_SPEECH = 0.6
UNSURE = -1.0
# words the deployment wants heard right (names of its machines and apps),
# comma-separated, given to Whisper as its prompt
VOCABULARY = os.environ.get("BITTY_WORKER_VOCABULARY", "")
LIVE_TIMEOUT = 30
NIGHT_TIMEOUT = 600


class Heard(NamedTuple):
    """What was said, and in which of the user's languages (Whisper's code)."""

    text: str
    language: str


class Unavailable(Exception):
    """The transcription server failed or can't be reached."""


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """A redirect is refused, never followed: urllib would carry the key to
    wherever it points."""

    def redirect_request(self, *args, **kwargs):
        return None


_opener = urllib.request.build_opener(_NoRedirects)


def _prompt(vocabulary: str, names: tuple[str, ...] = ()) -> str:
    """Whisper's prompt: her names (the user's, or Bitty) and the deployment's words."""
    words = [*(names or ("Bitty",)), *vocabulary.split(",")]
    return ", ".join(dict.fromkeys(w.strip() for w in words if w.strip())) + "."


def _too_short(samples: np.ndarray) -> bool:
    return samples.size < RATE // 4


def _held(detected: str, likely, languages: tuple[str, ...]) -> str | None:
    """None when Whisper's `detected` language is one of `languages`; else
    the likeliest of them by `likely` (Whisper's `(code, probability)`
    pairs), the first when it rates none of them."""
    if detected in languages:
        return None
    allowed = [p for p in likely or () if p[0] in languages]
    return max(allowed, key=lambda p: p[1])[0] if allowed else languages[0]


def _kept(segments) -> str:
    """What's left of `segments` (each with `no_speech_prob`, `avg_logprob`
    and `text`) once noise is dropped."""
    kept = [s for s in segments if s.no_speech_prob < NO_SPEECH and s.avg_logprob > UNSURE]
    return " ".join(s.text.strip() for s in kept).strip()


class Ears:
    """Whisper on this GPU."""

    on_gpu = True

    def __init__(self, model=None, vocabulary: str = VOCABULARY):
        self.vocabulary = vocabulary
        self.prompt = _prompt(vocabulary)
        if model is None:
            # torch first: it loads the CUDA libraries CTranslate2 (faster-whisper) uses
            import torch  # noqa: F401
            from faster_whisper import WhisperModel

            model = WhisperModel(MODEL, device="cuda", compute_type="float16")
        self.model = model
        self.batched = None
        self.described = f"Whisper {MODEL} on this GPU"

    def hear(self, pcm: bytes, languages=("en",), names=()) -> "Heard":
        """16 kHz mono signed 16-bit PCM to text."""
        return self.hear_samples(
            np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0, languages, names
        )

    def hear_samples(self, samples: np.ndarray, languages=("en",), names=()) -> "Heard":
        """16 kHz mono floats to text, in one of `languages` (the first when
        it's one), her `names` spelled as given. faster-whisper hears past
        Whisper's 30 s window itself, so the start of a long question stays."""
        if _too_short(samples):
            return Heard("", languages[0])

        def transcribe(language):
            # Whisper makes words up for noise and near-silence ("Thank you."): Silero's
            # voice detector cuts what isn't speech first, and a segment Whisper
            # itself rates as likely no speech, or barely sure of, is dropped
            return self.model.transcribe(
                samples,
                language=language,
                beam_size=1,
                initial_prompt=_prompt(self.vocabulary, names),
                condition_on_previous_text=False,
                vad_filter=True,
            )

        # of several, the language is detected in the same pass (segments are
        # decoded only when read) and heard again only when it isn't theirs
        one = languages[0] if len(languages) == 1 else None
        segments, info = transcribe(one)
        language = one or info.language
        if not one and (again := _held(info.language, info.all_language_probs, languages)):
            language = again
            segments, _ = transcribe(again)
        return Heard(_kept(segments), language)

    def words(self, audio: np.ndarray, languages: tuple[str, ...]) -> list[Word]:
        """A piece's words with their times, in one of `languages`."""
        if self.batched is None:
            from faster_whisper import BatchedInferencePipeline

            self.batched = BatchedInferencePipeline(self.model)

        def transcribe(language):
            return self.batched.transcribe(
                audio, batch_size=16, word_timestamps=True, language=language, initial_prompt=self.prompt
            )

        # on a short or noisy piece Whisper may guess another language and
        # write nonsense in it, so it's held to the ones spoken around the
        # wearer: detected in the same pass, heard again only when it isn't theirs
        segments, info = transcribe(None)
        if again := _held(info.language, info.all_language_probs, languages):
            segments, _ = transcribe(again)
        return [Word(w.start, w.end, w.word) for s in segments for w in (s.words or [])]


class RemoteEars:
    """An OpenAI-compatible transcription server: `url` ends where
    /audio/transcriptions is added (http://host:8000/v1), `model` is the
    one it should use, and its key, if it wants one, is in `key_file`."""

    # its calls wait on the network, not this GPU
    on_gpu = False

    def __init__(self, url: str, model: str, key_file: Path | None = None, vocabulary: str = VOCABULARY):
        self.url, self.model_name, self.key_file = url.rstrip("/"), model, key_file
        self.vocabulary = vocabulary
        self.prompt = _prompt(vocabulary)
        self.described = f"{model} at {self.url}"

    def hear(self, pcm: bytes, languages=("en",), names=()) -> "Heard":
        return self.hear_samples(
            np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0, languages, names
        )

    def hear_samples(self, samples: np.ndarray, languages=("en",), names=()) -> "Heard":
        if _too_short(samples):
            return Heard("", languages[0])
        speech, _ = _speech(samples)
        if speech.size < RATE // 4:
            return Heard("", languages[0])
        prompt = _prompt(self.vocabulary, names)
        one = languages[0] if len(languages) == 1 else None
        answer = self._transcribe(
            speech, LIVE_TIMEOUT, language=one, granularities=("segment",), prompt=prompt
        )
        language = one or _language(answer.get("language"))
        if language not in languages:
            # heard as another language: again, in the likeliest of the user's
            language = _likeliest(answer, languages)
            answer = self._transcribe(
                speech,
                LIVE_TIMEOUT,
                language=language,
                granularities=("segment",),
                prompt=prompt,
            )
        segments = [_segment(s) for s in answer.get("segments") or []]
        if not segments:  # a server that gives no segments: only its text
            return Heard(str(answer.get("text", "")).strip(), language)
        return Heard(_kept(segments), language)

    def words(self, audio: np.ndarray, languages: tuple[str, ...]) -> list[Word]:
        speech, times = _speech(audio)
        if speech.size < RATE // 4:
            return []
        # what it detected stands if it's one of `languages`; otherwise the
        # piece is heard again in the likeliest of them, as Whisper here does
        answer = self._transcribe(speech, NIGHT_TIMEOUT, granularities=("word", "segment"))
        if _language(answer.get("language")) not in languages:
            answer = self._transcribe(
                speech,
                NIGHT_TIMEOUT,
                language=_likeliest(answer, languages),
                granularities=("word", "segment"),
            )
        segments = answer.get("segments") or []
        # each word with the segment it's from: Whisper's tokens are joined
        # only within one
        found = answer.get("words") or [
            w | {"segment": i} for i, s in enumerate(segments) for w in _anchored(s)
        ]
        text = str(answer["text"] or "".join(str(s.get("text", "")) for s in segments))
        # words without their times can't be given to the speakers: a piece
        # with any said but untimed stays, to be heard again
        untimed = not answer.get("words") and any(
            str(s.get("text", "")).strip() and not s.get("words") for s in segments
        )
        if untimed or (text.strip() and not found):
            raise Unavailable("the transcription server gave words without their times")
        words = []
        for said, start, end in _joined(found, text, _language(answer.get("language"))):
            chunk = times.get_chunk_index((start + end) / 2)
            words.append(
                Word(times.get_original_time(start, chunk), times.get_original_time(end, chunk), said)
            )
        return words

    def _transcribe(
        self,
        samples: np.ndarray,
        timeout: float,
        language: str | None = None,
        granularities=("segment",),
        prompt: str | None = None,
    ) -> dict:
        import soundfile

        flac = io.BytesIO()
        soundfile.write(flac, samples, RATE, format="FLAC")
        fields = [
            ("model", self.model_name),
            ("response_format", "verbose_json"),
            ("temperature", "0"),
            ("prompt", prompt or self.prompt),
            *(("timestamp_granularities[]", g) for g in granularities),
        ]
        if language:
            fields.append(("language", language))
        body, kind = _multipart(fields, flac.getvalue())
        headers = {"Content-Type": kind}
        if self.key_file is not None:
            headers["Authorization"] = f"Bearer {self.key_file.read_text().strip()}"
        request = urllib.request.Request(
            self.url + "/audio/transcriptions", data=body, headers=headers, method="POST"
        )
        try:
            with _opener.open(request, timeout=timeout) as response:
                answer = json.load(response)
        except (OSError, ValueError) as e:
            log.warning("the transcription server failed: %s", type(e).__name__)
            raise Unavailable(f"the transcription server failed: {type(e).__name__}") from None
        # an error, or anything else that isn't a transcription, fails as one
        if not isinstance(answer, dict) or "error" in answer or "text" not in answer:
            log.warning("the transcription server's answer isn't a transcription")
            raise Unavailable("the transcription server's answer isn't a transcription")
        return answer


def _segment(s: dict) -> SimpleNamespace:
    """A segment as a server gives it; one without Whisper's scores is kept."""
    return SimpleNamespace(
        text=str(s.get("text", "")),
        no_speech_prob=float(s.get("no_speech_prob", 0.0)),
        avg_logprob=float(s.get("avg_logprob", 0.0)),
    )


def _speech(samples: np.ndarray):
    """The speech in `samples`, Silero's voice detector's (faster-whisper's,
    on the CPU), joined, and the map back to times in `samples`."""
    from faster_whisper.vad import SpeechTimestampsMap, get_speech_timestamps

    chunks = get_speech_timestamps(samples)
    joined = (
        np.concatenate([samples[c["start"] : c["end"]] for c in chunks])
        if chunks
        else np.zeros(0, dtype=np.float32)
    )
    return joined, SpeechTimestampsMap(chunks, RATE)


# written without spaces between words: there a token without a space before
# it isn't the rest of a word, so each keeps its own time (as faster-whisper
# splits them)
UNSPACED = {"zh", "ja", "th", "lo", "my", "yue"}


def _joined(found: list[dict], text: str, language: str | None) -> list[tuple[str, float, float]]:
    """A server's timed words as the night joins them: each with the space
    before it and its start and end. Some servers give Whisper's tokens (a
    space before each word, none before the rest of one, such as "Bit",
    "ty"), which are joined into words within a segment, except in a
    language written without spaces, where each keeps its own time; others
    give words trimmed."""
    said = [str(w["word"]) for w in found]
    if language in UNSPACED or not any(s[:1].isspace() for s in said):
        return [(s, float(w["start"]), float(w["end"])) for w, s in zip(found, _spaced(said, text))]
    joined: list[tuple[str, float, float]] = []
    segment = None
    for w, s in zip(found, said):
        if joined and not s[:1].isspace() and w.get("segment") == segment:
            word, start, _ = joined[-1]
            joined[-1] = (word + s, start, float(w["end"]))
        else:
            joined.append((s, float(w["start"]), float(w["end"])))
        segment = w.get("segment")
    return joined


# how far a segment's words may start before it before they're put back in it
EARLY_SECONDS = 0.5


def _anchored(segment: dict) -> list[dict]:
    """A segment's words with their times inside it. whisper.cpp's server,
    with its own voice detection on, gives segments' times in the audio sent
    but words' times with the silences it cut taken out, so they drift ahead,
    seconds by the end of a piece; a segment whose words start early has them
    spread over it in proportion. Cutting silence only ever makes them early:
    words that don't are as given."""
    words = segment.get("words") or []
    start, end = segment.get("start"), segment.get("end")
    if not words or start is None or end is None:
        return words
    first, last = float(words[0]["start"]), float(words[-1]["end"])
    start, end = float(start), float(end)
    if first >= start - EARLY_SECONDS:
        return words
    scale = (end - start) / (last - first) if last > first else 1.0
    return [
        w
        | {
            "start": start + (float(w["start"]) - first) * scale,
            "end": start + (float(w["end"]) - first) * scale,
        }
        for w in words
    ]


def _likeliest(answer: dict, languages: tuple[str, ...]) -> str:
    """Which of `languages` the server found likeliest, by its
    `language_probabilities` (by code); the first of them without those."""
    found = answer.get("language_probabilities")
    if isinstance(found, dict):
        allowed = [
            (p, code) for code, p in found.items() if code in languages and isinstance(p, (int, float))
        ]
        if allowed:
            return max(allowed)[1]
    return languages[0]


def _spaced(words: list[str], text: str) -> list[str]:
    """`words` as the night joins them, each with the space before it that
    `text` has: some servers give words trimmed ("One", "two"), and a
    language written without spaces has none to give."""
    spaced, at = [], 0
    for word in words:
        if word[:1].isspace():
            spaced.append(word)
            continue
        found = text.find(word, at)
        if found < 0:
            spaced.append(word)
            continue
        spaced.append((" " if found > 0 and text[found - 1].isspace() else "") + word)
        at = found + len(word)
    return spaced


def _language(said: object) -> str | None:
    """A server's language as Whisper's code: some say "en", some "english"
    (or "lao", a name as short as a code)."""
    if not isinstance(said, str):
        return None
    said = said.strip().lower()
    from transformers.models.whisper.tokenization_whisper import LANGUAGES

    if said in LANGUAGES:
        return said
    return next((code for code, name in LANGUAGES.items() if name == said), said if len(said) <= 3 else None)


def _multipart(fields: list[tuple[str, str]], audio: bytes) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        for name, value in fields
    ]
    parts.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="audio.flac"\r\n'
        "Content-Type: audio/flac\r\n\r\n".encode()
        + audio
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def ears(vocabulary: str = VOCABULARY):
    """The ears the environment asks for: a transcription server when
    BITTY_WORKER_ASR_URL (with BITTY_WORKER_ASR_MODEL) is set, else Whisper
    on this GPU."""
    url, model = os.environ.get("BITTY_WORKER_ASR_URL"), os.environ.get("BITTY_WORKER_ASR_MODEL")
    if not url:
        return Ears(vocabulary=vocabulary)
    if not model:
        raise SystemExit("BITTY_WORKER_ASR_URL needs BITTY_WORKER_ASR_MODEL: the model the server should use")
    key = os.environ.get("BITTY_WORKER_ASR_KEY_FILE")
    return RemoteEars(url, model, Path(key) if key else None, vocabulary)
