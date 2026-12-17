"""The night: what the watch recorded all day, one piece (up to ten
minutes of Opus, from the first voice) at a time, into lines with who said them. Bitty's server sends each
piece with the voices it knows; this answers with the piece's lines and what
it learned of the voices, and keeps nothing.

The ears hear the words (the live ears: Whisper here, or the transcription
server the worker is given, hear.py), Sortformer splits
the speakers in the piece, TitaNet voice prints tell who they are across
pieces and nights (speakers.py). An AudioSet classifier hears music, left
out of the transcript and noted as such, and the judge, when Bitty's server
sends one, says which voices are played back (media.py, judge.py).

The night's own models (all but the ears) load when the first piece comes,
or when the server asks ahead (`prepare`), and are freed after IDLE_SECONDS
without a piece, so the card is the live ears' and voice's again by day.
"""

import gc
import io
import logging
import tempfile
import threading
from dataclasses import dataclass

import av
import numpy as np
import soundfile

from bitty_worker import media
from bitty_worker.judge import Heard, Judge
from bitty_worker.speakers import Turn, Voices, Word, alone, average, sample_window, utterances

log = logging.getLogger("bitty-worker.night")

RATE = 16_000
# A speaker heard for less than this in a piece is too little to tell who it is.
MIN_SPEAKER_SECONDS = 2.0
# How much of each speaker a voice print is made from, at most.
PRINT_SECONDS = 30.0
# A print is made from what no one else talks over (a TV under the talk
# would pull the two prints together), unless there's less than this of it.
CLEAN_PRINT_SECONDS = 3.0
# A voice's sample, to put a name to: where no one else talks, if it can (speakers.sample_window).
SAMPLE_SECONDS = 5.0
# The judge hears a voice with at least this many lines in a piece, or one
# that sounds this played back.
JUDGE_LINES = 3
JUDGE_PLAYBACK = 0.5
IDLE_SECONDS = 10 * 60


class Unreadable(Exception):
    """A piece whose audio is malformed: no fault of the machine's."""


def decode(data: bytes) -> np.ndarray:
    """A piece's Ogg as 16 kHz mono floats."""
    try:
        with av.open(io.BytesIO(data)) as container:
            if not container.streams.audio:
                raise Unreadable("no audio in it")
            resampler = av.AudioResampler(format="flt", layout="mono", rate=RATE)
            chunks = [
                frame.to_ndarray().reshape(-1)
                for packet in container.decode(audio=0)
                for frame in resampler.resample(packet)
            ]
    # what FFmpeg says of garbage or a cut-off file; its memory errors are the machine's
    except (av.error.InvalidDataError, av.error.EOFError) as e:
        raise Unreadable(str(e)) from e
    return np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)


class Models:
    """The night's models on the GPU, beside the live ears."""

    def __init__(self, ears):
        import torch
        from nemo.collections.asr.models import EncDecSpeakerLabelModel, SortformerEncLabelModel
        from transformers import ASTFeatureExtractor, ASTForAudioClassification

        self.torch = torch
        self.ears = ears
        self.sortformer = (
            SortformerEncLabelModel.from_pretrained("nvidia/diar_streaming_sortformer_4spk-v2")
            .to("cuda")
            .eval()
        )
        self.titanet = (
            EncDecSpeakerLabelModel.from_pretrained("nvidia/speakerverification_en_titanet_large")
            .to("cuda")
            .eval()
        )
        self.features = ASTFeatureExtractor.from_pretrained(media.TAGGER)
        self.tagger = ASTForAudioClassification.from_pretrained(media.TAGGER).to("cuda").eval()
        labels = {name: index for index, name in self.tagger.config.id2label.items()}
        self.labels = {k: labels[k] for k in ("Music", "Speech", "Television", "Radio")}

    def free(self) -> None:
        """Gives the GPU back (the ears stay: they're the live ones)."""
        del self.sortformer, self.titanet, self.tagger
        gc.collect()
        self.torch.cuda.empty_cache()

    def tags(self, audio: np.ndarray) -> list[media.Window]:
        """What the classifier hears in each stretch of the piece."""
        step = int(media.WINDOW_SECONDS * RATE)
        starts = [s for s in range(0, len(audio), step) if len(audio) - s >= 2 * RATE]
        windows = []
        for batch in range(0, len(starts), 16):
            chunks = [audio[s : s + step] for s in starts[batch : batch + 16]]
            inputs = self.features(chunks, sampling_rate=RATE, return_tensors="pt").to("cuda")
            with self.torch.inference_mode():
                scores = self.torch.sigmoid(self.tagger(**inputs).logits).cpu().numpy()
            for s, chunk, p in zip(starts[batch : batch + 16], chunks, scores):
                at = self.labels
                windows.append(
                    media.Window(
                        s / RATE,
                        (s + len(chunk)) / RATE,
                        music=float(p[at["Music"]]),
                        speech=float(p[at["Speech"]]),
                        playback=float(max(p[at["Television"]], p[at["Radio"]])),
                    )
                )
        return windows

    def words(self, audio: np.ndarray, languages: tuple[str, ...]) -> list[Word]:
        return self.ears.words(audio, languages)

    def turns(self, audio: np.ndarray) -> list[Turn]:
        with tempfile.NamedTemporaryFile(suffix=".wav") as wav:
            soundfile.write(wav.name, audio, RATE)
            found = self.sortformer.diarize(audio=[wav.name], batch_size=1, verbose=False)[0]
        return [Turn(float(a), float(b), s) for a, b, s in (line.split() for line in found)]

    def voice_print(self, audio: np.ndarray) -> np.ndarray:
        with self.torch.inference_mode():
            embedding, _ = self.titanet.infer_segment(audio)
        return embedding.squeeze().cpu().numpy()


@dataclass
class Piece:
    """A piece transcribed: its lines (each with its voice id, None for music),
    how much each voice's turns sounded played back, how long each spoke,
    and a sample of each voice that had none yet."""

    lines: list[dict]
    playback: dict[str, float]
    seconds: dict[str, float]
    samples: dict[str, dict]


def transcribe(
    models, voices: Voices, audio: np.ndarray, languages: tuple[str, ...], words: list[Word] | None = None
) -> Piece:
    """The piece's utterances and its music (times in seconds into the
    piece); a sample of each voice that hasn't one yet, with its words.
    `words`, when given, were heard already (by a transcription server,
    off the GPU's thread)."""
    windows = models.tags(audio)
    music = media.music_spans(windows)
    # a line of its own kind, no voice's, which renaming a voice never touches
    music_lines = [
        {"start": a, "end": b, "voice": None, "text": "(music)", "media": True, "music": True}
        for a, b in music
    ]
    words = media.outside(models.words(audio, languages) if words is None else words, music)
    if not words:
        return Piece(music_lines, {}, {}, {})
    turns = media.without(models.turns(audio), music)
    said = utterances(words, turns)
    heard = {}
    # only someone who said something outside the music is a voice
    for speaker in {u.speaker for u in said} - {"unknown"}:
        theirs = [t for t in turns if t.speaker == speaker]
        seconds = sum(t.end - t.start for t in theirs)
        if seconds < MIN_SPEAKER_SECONDS:
            continue
        spans = alone(turns, speaker)
        if sum(b - a for a, b in spans) < CLEAN_PRINT_SECONDS:
            spans = [(t.start, t.end) for t in theirs]
        sound = np.concatenate([audio[int(a * RATE) : int(b * RATE)] for a, b in spans])
        heard[speaker] = (models.voice_print(sound[: int(PRINT_SECONDS * RATE)]), seconds)
    who = voices.match(heard)
    samples = {}
    for speaker, voice in who.items():
        if voices.has_sample(voice):
            continue
        start, end = sample_window(turns, speaker, SAMPLE_SECONDS)
        # the words heard in the sample itself, so what's shown is what plays
        text = "".join(w.text for w in words if start <= (w.start + w.end) / 2 <= end).strip()
        ogg = io.BytesIO()
        soundfile.write(ogg, audio[int(start * RATE) : int(end * RATE)], RATE, format="OGG", subtype="OPUS")
        samples[voice] = {"audio": ogg.getvalue(), "text": text}
        voices.sampled(voice)
    lines = [{"start": u.start, "end": u.end, "voice": who.get(u.speaker), "text": u.text} for u in said]
    playback = {
        voice: media.playback([t for t in turns if t.speaker == speaker], windows)
        for speaker, voice in who.items()
    }
    seconds = {voice: heard[speaker][1] for speaker, voice in who.items()}
    return Piece(sorted(lines + music_lines, key=lambda line: line["start"]), playback, seconds, samples)


def played_back(piece: Piece, voices: Voices, judge: Judge | None) -> set[str]:
    """The piece's voices the judge says are played back. One the user has
    marked either way, or named, isn't asked: their word is applied whenever
    the lines are read (Bitty's database), so it stays theirs to change, and
    the lines keep only what the night itself made of them."""
    marked = {
        voice: voices.background(voice)
        if voices.background(voice) is not None or not voices.name(voice)
        else False
        for voice in piece.playback
    }
    said = {voice: [line["text"] for line in piece.lines if line["voice"] == voice] for voice in marked}
    # a line or two is too little to tell from, unless it sounds plainly played back
    open_ = [
        voice
        for voice, mark in marked.items()
        if mark is None and (len(said[voice]) >= JUDGE_LINES or piece.playback[voice] >= JUDGE_PLAYBACK)
    ]
    if not judge or not open_:
        return set()
    return judge.played_back(
        {voice: Heard(voices.name(voice), piece.playback[voice], said[voice]) for voice in open_}
    )


@dataclass
class Listened:
    """A piece as the GPU left it, for the judge: the voices as they now
    stand, the ids known before it, and what it heard."""

    voices: Voices
    before: set[str]
    piece: Piece


def listen(
    models, known: dict, audio: np.ndarray, languages: tuple[str, ...], words: list[Word] | None = None
) -> Listened:
    """The GPU's part of a piece: everything but the judge."""
    # before Voices, which adds the speakers it finds to the very same list
    before = {v["id"] for v in known.get("voices", [])}
    voices = Voices(known)
    return Listened(voices, before, transcribe(models, voices, audio, languages, words))


def judged(listened: Listened, judge: Judge | None) -> dict:
    """What a piece gives Bitty's server: its lines, and of the voices only
    what this piece changed (each voice it heard, with its prints and seconds
    as they now stand, and how long of it was played back; `new` for one
    first heard here), so names and marks given meanwhile are never undone.
    With the prints, their average as `print`, for a server that keeps one,
    and what each learned from (`heard`), for a server whose voice changed
    meanwhile.
    Asks the judge, so it waits on the network: off the GPU's thread."""
    voices, before, piece = listened.voices, listened.before, listened.piece
    media_seconds = {}
    for voice in played_back(piece, voices, judge):
        for line in piece.lines:
            if line["voice"] == voice:
                line["media"] = True
        media_seconds[voice] = piece.seconds.get(voice, 0.0)
    changed = [
        {
            "id": v["id"],
            "prints": v["prints"],
            "print": average(v["prints"]),
            "seconds": v["seconds"],
            "media_seconds": media_seconds.get(v["id"], 0.0),
            "new": v["id"] not in before,
            "heard": voices.heard.get(v["id"], []),
        }
        for v in voices.known
        if v["id"] in piece.seconds
    ]
    return {
        "lines": piece.lines,
        "voices": changed,
        "next": voices.next,
        "samples": piece.samples,
    }


def answer(models, judge: Judge | None, known: dict, audio: np.ndarray, languages: tuple[str, ...]) -> dict:
    """A piece, listened to and judged in one go."""
    return judged(listen(models, known, audio, languages), judge)


class Night:
    """The night's models: loaded once asked for, freed when idle. Loaded
    on a thread of their own (the GPU's goes on hearing and speaking
    meanwhile), used and freed on the GPU's; `state` may be read from
    anywhere."""

    def __init__(self, load):
        self.load = load
        self.models = None
        self.state = "unloaded"  # loading, ready, failed
        self.error: str | None = None
        self.lock = threading.Lock()

    def ready(self):
        with self.lock:
            if self.models is None:
                self.state, self.error = "loading", None
                try:
                    self.models = self.load()
                except Exception as e:
                    self.state, self.error = "failed", f"{type(e).__name__}: {e}"[:300]
                    log.exception("the night's models didn't load")
                    raise
                self.state = "ready"
            return self.models

    def free(self) -> None:
        # still loading (on its own thread, `prepare`): it's wanted, and the
        # GPU's thread mustn't wait on it
        if not self.lock.acquire(blocking=False):
            return
        try:
            if self.models is not None:
                self.models.free()
                self.models = None
                self.state = "unloaded"
                log.info("the night's models are freed")
        finally:
            self.lock.release()
