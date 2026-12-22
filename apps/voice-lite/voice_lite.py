"""A small live-voice-only Bitty Worker for CPU servers; no recording storage.

The Bitty server authenticates its watches and talks to this private worker
using its own bearer token. Only the explicitly configured ASR/TTS engines
receive audio/text. The default ASR is a local multilingual Whisper model.
"""
import asyncio
import hmac
import io
import logging
import os
from pathlib import Path
import wave

from aiohttp import ClientSession, ClientTimeout, FormData, web
import numpy as np

RATE = 16000
SAY_RATE = 24000
MAX_PCM = RATE * 2 * 35
MAX_TEXT = 1200
LOG = logging.getLogger("bitty-voice-lite")


def wave_bytes(pcm: bytes) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(RATE)
        wav.writeframes(pcm)
    return out.getvalue()


def pcm24(wav_bytes: bytes) -> bytes:
    with wave.open(io.BytesIO(wav_bytes), "rb") as wav:
        if wav.getnchannels() != 1 or wav.getsampwidth() != 2:
            raise ValueError("expected mono 16-bit TTS audio")
        rate = wav.getframerate()
        samples = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
    if not len(samples):
        return b""
    if rate == SAY_RATE:
        return samples.tobytes()
    size = round(len(samples) * SAY_RATE / rate)
    return np.interp(np.arange(size) * rate / SAY_RATE, np.arange(len(samples)), samples).astype("<i2").tobytes()


def piper_voice(model: str):
    # Piper renamed its Python module in newer releases.
    try:
        from piper_tts import PiperVoice
    except ImportError:
        from piper import PiperVoice
    return PiperVoice.load(model)


class VoiceEngine:
    def __init__(self):
        self.mode = os.environ.get("BITTY_LITE_ASR_URL", "").strip()
        self.language = os.environ.get("BITTY_LITE_LANGUAGE", "zh").strip()
        if self.language not in {"zh", "auto", "en"}:
            raise ValueError("BITTY_LITE_LANGUAGE must be zh, en or auto")
        self.tts = {}
        for lang in ("zh", "en"):
            path = os.environ.get(f"BITTY_LITE_PIPER_{lang.upper()}_MODEL", "").strip()
            if path:
                self.tts[lang] = piper_voice(path)
        self.asr_key = None
        if self.mode:
            self.model_name = os.environ["BITTY_LITE_ASR_MODEL"]
            key_file = os.environ.get("BITTY_LITE_ASR_KEY_FILE")
            if key_file:
                self.asr_key = Path(key_file).read_text().strip()
            self.model = None
        else:
            from faster_whisper import WhisperModel
            # Use a persistent pre-downloaded model directory or a multilingual model name.
            self.model_name = os.environ.get("BITTY_LITE_MODEL", "base")
            self.model = WhisperModel(self.model_name, device="cpu", compute_type="int8", cpu_threads=int(os.environ.get("BITTY_LITE_CPU_THREADS", "2")), num_workers=1)

    async def hear(self, pcm: bytes, languages: list[str]) -> dict:
        # Default Mandarin even when an upstream v1.0.1 server advertises only en.
        language = None if self.language == "auto" else self.language
        if self.mode:
            form = FormData()
            form.add_field("file", wave_bytes(pcm), filename="speech.wav", content_type="audio/wav")
            form.add_field("model", self.model_name)
            form.add_field("response_format", "json")
            if language:
                form.add_field("language", language)
            headers = {"Authorization": f"Bearer {self.asr_key}"} if self.asr_key else {}
            async with ClientSession(timeout=ClientTimeout(total=20)) as session:
                async with session.post(self.mode, data=form, headers=headers, allow_redirects=False) as answer:
                    if answer.status != 200:
                        raise RuntimeError(f"ASR HTTP {answer.status}")
                    result = await answer.json()
            if not isinstance(result, dict) or not isinstance(result.get("text"), str):
                raise ValueError("ASR returned no text")
            return {"text": result["text"].strip(), "language": language or result.get("language")}
        return await asyncio.to_thread(self._hear_cpu, pcm, language)

    def _hear_cpu(self, pcm: bytes, language: str | None) -> dict:
        audio = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
        parts, info = self.model.transcribe(audio, language=language, beam_size=1, vad_filter=True, condition_on_previous_text=False, initial_prompt="以下是简体中文对话。" if language == "zh" else None)
        return {"text": "".join(part.text for part in parts).strip(), "language": info.language}

    def voices(self) -> list[dict]:
        voices = []
        for lang, voice_id, name in (("zh", "zf_local", "普通话"), ("en", "af_local", "English")):
            if lang in self.tts:
                voices.append({"id": voice_id, "name": name, "about": "Local Piper voice", "language": lang})
        return voices

    async def say(self, text: str, voice: str | None) -> bytes:
        lang = "zh" if (voice or "").startswith("z") or any("\u3400" <= c <= "\u9fff" for c in text) else "en"
        model = self.tts.get(lang)
        if model is None:
            raise RuntimeError("Local TTS model not configured")
        def synthesize():
            out = io.BytesIO()
            with wave.open(out, "wb") as wav:
                model.synthesize_wav(text, wav)
            return pcm24(out.getvalue())
        return await asyncio.to_thread(synthesize)


def create_app(engine, token: str) -> web.Application:
    if len(token) < 32:
        raise ValueError("worker token must be at least 32 characters")
    gate = asyncio.Lock()

    @web.middleware
    async def auth(request, handler):
        if request.path.startswith("/v1/") and not hmac.compare_digest(request.headers.get("Authorization", ""), "Bearer " + token):
            raise web.HTTPUnauthorized()
        return await handler(request)

    async def health(request):
        return web.json_response({"status": "ok", "mode": "live-only", "voices": len(engine.voices())})

    async def voices(request):
        return web.json_response(engine.voices())

    async def hear(request):
        if request.content_type != "audio/l16":
            raise web.HTTPUnsupportedMediaType(text="expected 16 kHz signed 16-bit PCM")
        pcm = await request.read()
        if len(pcm) > MAX_PCM or len(pcm) % 2:
            raise web.HTTPBadRequest(text="invalid PCM length")
        if len(pcm) < RATE // 2:
            return web.json_response({"text": "", "language": None})
        if gate.locked():
            raise web.HTTPServiceUnavailable(text="voice worker is busy")
        async with gate:
            try:
                return web.json_response(await engine.hear(pcm, request.query.get("languages", "en").split(",")))
            except Exception as e:
                LOG.warning("transcription failed: %s", type(e).__name__)
                raise web.HTTPServiceUnavailable(text="speech recognition unavailable") from None

    async def say(request):
        try:
            data = await request.json()
            text = data.get("text")
            voice = data.get("voice")
        except (ValueError, AttributeError):
            raise web.HTTPBadRequest(text="expected text and voice") from None
        if not isinstance(text, str) or not 0 < len(text) <= MAX_TEXT or (voice is not None and not isinstance(voice, str)):
            raise web.HTTPBadRequest(text="invalid text or voice")
        if gate.locked():
            raise web.HTTPServiceUnavailable(text="voice worker is busy")
        async with gate:
            try:
                pcm = await engine.say(text, voice)
            except Exception as e:
                LOG.warning("speech synthesis failed: %s", type(e).__name__)
                raise web.HTTPServiceUnavailable(text="speech synthesis unavailable") from None
        return web.Response(body=pcm, content_type="audio/L16", headers={"X-Sample-Rate": str(SAY_RATE)})

    async def night(request):
        return web.json_response({"state": "unavailable", "error": "Live voice only; overnight transcription is not supported"})

    app = web.Application(client_max_size=MAX_PCM, middlewares=[auth])
    app.add_routes([web.get("/health", health), web.get("/v1/voices", voices), web.post("/v1/hear", hear), web.post("/v1/say", say), web.get("/v1/night", night)])
    return app


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    token = Path(os.environ["BITTY_LITE_TOKEN_FILE"]).read_text().strip()
    engine = VoiceEngine()
    # Do not expose raw voice routes on the public server. Bitty is the gateway.
    web.run_app(create_app(engine, token), host="127.0.0.1", port=int(os.environ.get("BITTY_LITE_PORT", "8661")), access_log=None)
