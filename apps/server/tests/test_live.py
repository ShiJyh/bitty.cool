import asyncio
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from bitty_server.live import LiveFeed, watch_metrics


def message(msg, *, exp=None, kind=None):
    body = {"msg": msg}
    if exp is not None:
        body["exp"] = exp
    if kind is not None:
        body["kind"] = kind
    return json.dumps(body, separators=(",", ":")).encode()


class LiveFeedTests(unittest.IsolatedAsyncioTestCase):
    async def test_replay_after_restart_and_ack_only_when_next_poll(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "queue.sqlite3"
            feed = LiveFeed(state_path=path)
            first = feed.poll("watch-a", None)
            self.assertTrue(first["sync"])
            await feed.publish(message("before-reboot"), ["watch-a"])
            sent = feed.poll("watch-a", first["cursor"])
            self.assertEqual(sent["events"], [{"msg": "before-reboot"}])
            feed.store.close()

            restarted = LiveFeed(state_path=path)
            retry = restarted.poll("watch-a", first["cursor"])
            self.assertEqual(retry["events"], sent["events"])
            self.assertEqual(retry["cursor"], sent["cursor"])
            self.assertEqual(restarted.poll("watch-a", retry["cursor"])["events"], [])
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            restarted.store.close()

    async def test_wrong_or_future_cursor_cannot_skip_and_scope_isolated(self):
        feed = LiveFeed()
        a = feed.poll("a", None)
        await feed.publish(message("a-only"), ["a"])
        b = feed.poll("b", feed.cursor(0))  # paired now, not at publish
        self.assertTrue(b["sync"])
        self.assertEqual(b["events"], [])
        await feed.publish(message("both"), ["a", "b"])
        b_now = feed.poll("b", b["cursor"])
        self.assertEqual(b_now["events"], [{"msg": "both"}])
        # a has only been issued first cursor; cannot use b's future receipt.
        self.assertEqual(
            feed.poll("a", b_now["cursor"])["events"], [{"msg": "a-only"}, {"msg": "both"}]
        )
        a_now = feed.poll("a", a["cursor"])
        self.assertEqual(feed.poll("a", a_now["cursor"])["events"], [])
        feed.forget("b")
        self.assertEqual(feed.diagnostics(["b"])["watches"], {})
        # Fresh request after revocation must start after the private history;
        # the actual HTTP guard refuses the revoked watch entirely.
        self.assertEqual(feed.poll("b", b["cursor"])["events"], [])
        feed.store.close()

    async def test_expired_or_capacity_pruned_data_requests_sync_without_losing_retained(self):
        now = [10_000]
        feed = LiveFeed(replay=2, heartbeat=0.03, clock=lambda: now[0])
        first = feed.poll("watch", None)
        await feed.publish(message("old", exp=10_010))
        await feed.publish(message("still-here", exp=10_100))
        await feed.publish(message("also-here", exp=10_020))
        self.assertEqual(
            feed.poll("watch", first["cursor"])["events"],
            [{"msg": "still-here", "exp": 10_100}, {"msg": "also-here", "exp": 10_020}],
        )
        now[0] = 10_021
        found = feed.poll("watch", first["cursor"])
        self.assertTrue(found["sync"])
        self.assertEqual(found["events"], [{"msg": "still-here", "exp": 10_100}])

    async def test_bounded_batch_and_idempotent_publish(self):
        feed = LiveFeed(replay=400)
        first = feed.poll("watch", None)
        for n in range(130):
            await feed.publish(message(str(n)))
        await feed.publish(message("129"))
        part = feed.poll("watch", first["cursor"])
        self.assertEqual(len(part["events"]), 128)
        tail = feed.poll("watch", part["cursor"])
        self.assertEqual([item["msg"] for item in tail["events"]], ["128", "129"])
        self.assertEqual(feed.poll("watch", tail["cursor"])["events"], [])

    async def test_chamber_record_is_refresh_only_and_cannot_replay_sensitive_command(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "queue.sqlite3"
            feed = LiveFeed(state_path=path)
            first = feed.poll("watch", None)
            await feed.publish(b'{"msg":"c","kind":"chamber","id":1,"text":"PRIVATE-COMMAND"}')
            replay = feed.poll("watch", first["cursor"])
            self.assertTrue(replay["sync"])
            self.assertEqual(replay["events"], [])
            feed.store.close()
            self.assertNotIn(b"PRIVATE-COMMAND", path.read_bytes())

    async def test_metrics_bounded_history_and_forget(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "queue.sqlite3"
            now = [10000]
            feed = LiveFeed(state_path=path, clock=lambda: now[0])
            first = feed.poll(
                "watch",
                None,
                watch_metrics(
                    {
                        "battery_pct": "90",
                        "charging": "0",
                        "poll_ok": "4",
                        "poll_fail": "99999999999",
                    }
                ),
            )
            now[0] += 120
            later = feed.poll(
                "watch",
                first["cursor"],
                watch_metrics(
                    {"battery_pct": "89", "charging": "0", "poll_ok": "5", "poll_fail": "1"}
                ),
            )
            summary = feed.diagnostics(["watch"])["watches"]["watch"]
            self.assertEqual(summary["battery_pct"], 89)
            self.assertEqual(summary["poll_fail"], 1)
            self.assertEqual(len(summary["history"]), 1)
            self.assertEqual(summary["history"][0]["battery_pct"], 90)
            self.assertIsNone(summary["history"][0]["poll_fail"])
            now[0] += 300
            feed.poll(
                "watch",
                later["cursor"],
                watch_metrics(
                    {"battery_pct": "84", "charging": "0", "poll_ok": "9", "last_latency_ms": "123"}
                ),
            )
            self.assertEqual(len(feed.diagnostics(["watch"])["watches"]["watch"]["history"]), 2)
            feed.store.close()
            feed = LiveFeed(state_path=path, clock=lambda: now[0])
            self.assertEqual(feed.diagnostics(["watch"])["watches"]["watch"]["battery_pct"], 84)
            feed.forget("watch")
            self.assertEqual(feed.diagnostics(["watch"])["watches"], {})
            self.assertEqual(feed.diagnostics(["other"])["watches"], {})
            feed.store.close()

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
            self.assertTrue(await feed.publish(message("fresh")))
            self.assertIn(b'data: {"msg":"fresh"}', await event(response))
            authorized = False
            self.assertEqual(await asyncio.wait_for(response.content.read(), 1), b"")
            self.assertEqual(feed.connected, 0)

    async def test_poll_cursor_and_configurable_interval(self):
        with TemporaryDirectory() as directory:
            file = Path(directory) / "interval"
            feed = LiveFeed(poll_seconds=120, poll_seconds_file=file)
            await feed.publish(message("before-pairing"))
            first = feed.poll("watch", None)
            self.assertTrue(first["sync"])
            self.assertEqual(first["interval_seconds"], 120)
            self.assertEqual(first["events"], [])
            file.write_text("240")
            self.assertTrue(await feed.publish(message("new-notification")))
            later = feed.poll("watch", first["cursor"])
            self.assertEqual(later["interval_seconds"], 240)
            self.assertEqual(later["events"], [{"msg": "new-notification"}])
            self.assertFalse(later["sync"])
            self.assertEqual(feed.poll("watch", later["cursor"])["events"], [])
            file.write_text("1")
            self.assertEqual(feed.interval_seconds(), 60)
            file.write_text("invalid")
            self.assertEqual(feed.interval_seconds(), 120)
            feed.forget("watch")
            self.assertEqual(feed.diagnostics(["watch"])["watches"], {})

    async def test_attachment_limit_and_cleanup(self):
        feed = LiveFeed()
        async with feed.attach("watch"), feed.attach("watch"):
            with self.assertRaises(web.HTTPServiceUnavailable):
                async with feed.attach("watch"):
                    pass
        self.assertEqual(feed.connected, 0)
