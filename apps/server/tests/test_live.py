import asyncio
import unittest

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from bitty_server.live import LiveFeed


class LiveFeedTests(unittest.IsolatedAsyncioTestCase):
    async def test_replay_and_expired_cursor(self):
        feed = LiveFeed(replay=2, heartbeat=0.05)
        self.assertEqual(feed.start_at(None), (0, True))
        first = feed.cursor(0)
        await feed.publish(b'{"msg":"a"}')
        self.assertEqual(feed.start_at(first), (0, False))
        self.assertEqual(await feed.after(0), ([(1, b'{"msg":"a"}')], False))
        await feed.publish(b'{"msg":"b"}')
        await feed.publish(b'{"msg":"c"}')
        self.assertEqual(feed.start_at(first), (3, True))
        self.assertEqual(await feed.after(0), ([], True))
        self.assertEqual(await feed.after(3), ([], False))

    async def test_live_stream_authentication_and_revocation(self):
        feed = LiveFeed(heartbeat=0.04)
        authorized = True

        async def route(request):
            if request.headers.get("Authorization") != "Bearer test-watch" or not authorized:
                raise web.HTTPUnauthorized()
            return await feed.serve(request, "watch-one", lambda: authorized)

        async def event(response):
            lines = []
            while True:
                line = await asyncio.wait_for(response.content.readline(), 1)
                if not line or line == b"\n":
                    return b"".join(lines)
                lines.append(line)

        app = web.Application()
        app.router.add_get("/events", route)
        async with TestClient(TestServer(app)) as client:
            self.assertEqual((await client.get("/events")).status, 401)
            response = await client.get("/events", headers={"Authorization": "Bearer test-watch"})
            self.assertEqual(response.status, 200)
            self.assertIn(b"event: sync", await event(response))
            self.assertTrue(await feed.publish(b'{"msg":"fresh"}'))
            self.assertIn(b'data: {"msg":"fresh"}', await event(response))
            authorized = False
            self.assertEqual(await asyncio.wait_for(response.content.read(), 1), b"")
            self.assertEqual(feed.connected, 0)

    async def test_attachment_limit_and_cleanup(self):
        feed = LiveFeed()
        async with feed.attach("watch"):
            async with feed.attach("watch"):
                with self.assertRaises(web.HTTPServiceUnavailable):
                    async with feed.attach("watch"):
                        pass
        self.assertEqual(feed.connected, 0)
