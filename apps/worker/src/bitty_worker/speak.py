"""Bitty's voice: Kokoro-82M, in English and the user's second language.
Small and fast: a reply's sentence is ready long before the last one
finishes playing.

A Hindi voice says Hindi mixed with English (Hindi in Devanagari, English
words in Latin letters) as it's spoken: heard back by Whisper, about 90% of
it came back right, against under half for an English voice and three
quarters for the mix written all in Latin letters."""

import numpy as np

RATE = 24_000  # Kokoro's own
# Kokoro's voices: the first letter of an id is its language's pipeline (a
# American and b British English, h Hindi, e Spanish, f French, i Italian, p
# Brazilian Portuguese), the second f or m. Each has the language it speaks
# (Whisper's code). Those languages need nothing but espeak beside Kokoro;
# its Japanese and Mandarin would need packages of their own.
REPO = "hexgrad/Kokoro-82M"
VOICES = [
    ("af_heart", "Heart", "American, warm", "en"),
    ("af_bella", "Bella", "American, bright", "en"),
    ("bf_emma", "Emma", "British", "en"),
    ("am_michael", "Michael", "American", "en"),
    ("bm_george", "George", "British", "en"),
    ("hf_alpha", "Alpha", "Hindi", "hi"),
    ("hm_omega", "Omega", "Hindi", "hi"),
    ("ef_dora", "Dora", "Spanish", "es"),
    ("em_alex", "Alex", "Spanish", "es"),
    ("ff_siwis", "Siwis", "French", "fr"),
    ("if_sara", "Sara", "Italian", "it"),
    ("im_nicola", "Nicola", "Italian", "it"),
    ("pf_dora", "Dora", "Brazilian Portuguese", "pt"),
    ("pm_alex", "Alex", "Brazilian Portuguese", "pt"),
]


class Mouth:
    def __init__(self, pipelines=None):
        # English's two are ready from the start, as most replies are in it;
        # another language's is made the first time a voice of it speaks
        self.pipelines = pipelines if pipelines is not None else {}
        self.model = None
        if pipelines is None:
            for accent in ("a", "b"):
                self._pipeline(accent)

    def _pipeline(self, accent: str):
        if accent not in self.pipelines:
            from kokoro import KModel, KPipeline

            # one model on the GPU for every language: a pipeline is only the
            # language's way from letters to sounds (Kokoro's own advice)
            if self.model is None:
                self.model = KModel(repo_id=REPO).to("cuda").eval()
            self.pipelines[accent] = KPipeline(lang_code=accent, repo_id=REPO, model=self.model)
        return self.pipelines[accent]

    def voices(self) -> list[dict]:
        return [{"id": v, "name": name, "about": about, "language": lang} for v, name, about, lang in VOICES]

    def voice_ids(self) -> set[str]:
        return {v for v, *_ in VOICES}

    def say(self, text: str, voice: str | None) -> bytes:
        """Signed 16-bit PCM at RATE; the first voice when none is named."""
        voice = voice or VOICES[0][0]
        pipeline = self._pipeline(voice[0])
        parts = [np.asarray(audio, dtype=np.float32) for _, _, audio in pipeline(text, voice=voice)]
        samples = np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)
        return (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()
