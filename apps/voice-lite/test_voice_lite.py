import io
import unittest
import wave

from aiohttp.test_utils import TestClient, TestServer
from voice_lite import create_app, wave_bytes, pcm24, RATE, SAY_RATE

TOKEN = "test-" + "x" * 40
AUTH = {"Authorization": "Bearer " + TOKEN, "Content-Type": "audio/L16; rate=16000"}


class FakeVoice:
    def voices(self):
        return [{"id": "zf_local", "name": "普通话", "about": "mock", "language": "zh"}]

    async def hear(self, pcm, languages):
        assert len(pcm) == RATE * 2
        return {"text": "你好", "language": "zh"}

    async def say(self, text, voice):
        assert text == "你好"
        return b"\x00\x00" * SAY_RATE


class VoiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = TestClient(TestServer(create_app(FakeVoice(), TOKEN)))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()

    async def test_credentials_and_pcm(self):
        body = b"\x00\x00" * RATE
        self.assertEqual((await self.client.post("/v1/hear", data=body)).status, 401)
        response = await self.client.post("/v1/hear?languages=en", headers=AUTH, data=body)
        self.assertEqual(response.status, 200)
        self.assertEqual(await response.json(), {"text": "你好", "language": "zh"})
        self.assertEqual((await self.client.post("/v1/hear", headers=AUTH, data=b"a")).status, 400)

    async def test_voices_and_sound(self):
        headers = {"Authorization": "Bearer " + TOKEN}
        response = await self.client.get("/v1/voices", headers=headers)
        self.assertEqual((await response.json())[0]["language"], "zh")
        response = await self.client.post("/v1/say", headers=headers, json={"voice": "zf_local", "text": "你好"})
        self.assertEqual(response.headers["X-Sample-Rate"], "24000")
        self.assertEqual(len(await response.read()), SAY_RATE * 2)

    def test_resampling(self):
        pcm = b"\x00\x00" * RATE
        with wave.open(io.BytesIO(wave_bytes(pcm)), "rb") as wav:
            self.assertEqual(wav.getframerate(), RATE)
            self.assertEqual(wav.readframes(RATE), pcm)
        self.assertEqual(len(pcm24(wave_bytes(pcm))), SAY_RATE * 2)
