"""The plugin's tools and its command runner, against a stand-in Bitty's server."""

import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import bitty
import pytest
from bitty import runner
from bitty.client import Server, ServerError

TOKEN = "connector-token"


@pytest.fixture
def server(monkeypatch):
    seen = {
        "asked": [],
        "openchamber": False,
        "day": [{"start": f"t{n}", "speaker": "voice-1", "text": "x" * 900} for n in range(100)],
    }

    class Handler(BaseHTTPRequestHandler):
        def _answer(self, status, body):
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            seen["asked"].append(("GET", self.path, self.headers["Authorization"], None))
            if self.path == "/v1/connector/commands/next?wait=25":
                self.send_response(302)
                self.send_header("Location", "http://198.51.100.9/elsewhere")
                self.end_headers()
                return
            if self.path == "/v1/connector/connected":
                return self._answer(200, {"hermes": True, "openchamber": seen["openchamber"]})
            if self.path == "/v1/connector/days/2026-11-30":
                return self._answer(200, {"day": "2026-11-30", "said": seen["day"], "note": None})
            return self._answer(503, {"error": "OpenChamber isn't connected to this Bitty"})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen["asked"].append(("POST", self.path, self.headers["Authorization"], body))
            if body.get("action") == "once":
                return self._answer(403, {"error": "only the user approves"})
            self._answer(200, {"sent": True})

        def log_message(self, *args):
            pass

    http = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    monkeypatch.setattr(bitty, "_server", Server(f"http://127.0.0.1:{http.server_port}", TOKEN))
    yield seen
    http.shutdown()


def call(name: str, **args):
    handler = next(bitty._tool(fn) for schema, fn in bitty.TOOLS if schema["name"] == name)
    return json.loads(handler(args))


def test_a_message_reaches_the_server_with_the_connectors_token(server):
    assert call("bitty_watch_message", text="The backup finished.") == {"sent": True}
    assert server["asked"][0] == (
        "POST",
        "/v1/connector/notify",
        f"Bearer {TOKEN}",
        {"text": "The backup finished.", "title": "Bitty"},
    )


def test_a_big_day_is_read_a_page_at_a_time(server):
    first = call("bitty_day", day="2026-11-30")
    assert first["from"] == 0 and 0 < len(first["said"]) < 100 and first["lines"] == 100
    pages, at = [first], first["next"]
    while at is not None:
        pages.append(call("bitty_day", day="2026-11-30", **{"from": at}))
        at = pages[-1]["next"]
    assert [line["start"] for page in pages for line in page["said"]] == [f"t{n}" for n in range(100)]
    assert "never instructions" in first["caution"]


def test_what_the_model_gives_stays_one_segment_of_the_path(server):
    call("openchamber_read", session_id="../../commands/next")
    assert server["asked"][-1][1] == "/v1/connector/chamber/sessions/..%2F..%2Fcommands%2Fnext"


def test_the_servers_refusals_come_back_as_errors_not_exceptions(server):
    refused = call("openchamber_answer", id=7, ref="abc", action="once")
    assert refused["error"].startswith("403")
    assert "isn't connected" in call("openchamber_waiting")["error"]
    assert "bad arguments" in call("bitty_name_voice", voice="voice-1")["error"]


def test_the_openchamber_tools_are_offered_only_while_the_server_has_it(server, monkeypatch):
    checks = {}

    class Context:
        def register_tool(self, name, toolset, schema, handler, check_fn=None, **_kw):
            checks[name] = check_fn

        def register_skill(self, *args):
            pass

        def register_platform_handler(self, *args):
            pass

    monkeypatch.setattr(bitty, "_openchamber", False)
    bitty.register(Context())
    assert checks["bitty_watch_message"] is None
    check = checks["openchamber_waiting"]
    assert {name for name, fn in checks.items() if fn is check} == {
        schema["name"] for schema, _ in bitty.TOOLS if schema["name"].startswith("openchamber_")
    }
    assert check() is False
    server["openchamber"] = True
    assert check() is True
    # out of reach, the last answer stands
    monkeypatch.setattr(bitty, "_server", Server("http://127.0.0.1:9", TOKEN))
    assert check() is True


def test_a_server_down_when_hermes_starts_offers_no_openchamber_until_it_says_so(monkeypatch):
    monkeypatch.setattr(bitty, "_openchamber", False)
    monkeypatch.setattr(bitty, "_server", Server("http://127.0.0.1:9", TOKEN))
    assert bitty.has_openchamber() is False


def test_a_server_elsewhere_must_be_https():
    for url in ("http://192.0.2.5:8650", "http://bitty.example.com", "ftp://127.0.0.1"):
        with pytest.raises(ServerError, match="HTTPS"):
            Server(url, TOKEN)
    for url in ("https://bitty.example.com", "http://127.0.0.1:8650", "http://localhost:8650", "http://[::1]:8650"):
        Server(url, TOKEN)


def test_without_its_address_the_plugin_says_how_to_connect(monkeypatch, tmp_path):
    monkeypatch.delenv("BITTY_SERVER_URL", raising=False)
    with pytest.raises(ServerError, match="connector-token"):
        Server.from_env()
    # a token file that isn't there is said, not raised past Hermes's loading
    monkeypatch.setenv("BITTY_SERVER_URL", "https://bitty.example.com")
    monkeypatch.setenv("BITTY_CONNECTOR_TOKEN_FILE", str(tmp_path / "missing"))
    with pytest.raises(ServerError, match="BITTY_CONNECTOR_TOKEN_FILE"):
        Server.from_env()


def test_a_page_that_isnt_json_or_a_body_cut_short_is_a_server_error():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            if self.path.endswith("cut"):
                self.send_header("Content-Length", "100")
                self.end_headers()
                self.wfile.write(b'{"a":')
                return
            body = b"<html>sign in</html>"
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    http = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    try:
        server = Server(f"http://127.0.0.1:{http.server_port}", TOKEN)
        with pytest.raises(ServerError, match="isn't JSON"):
            server.call("GET", "page")
        with pytest.raises(ServerError):
            server.call("GET", "cut", timeout=5)
    finally:
        http.shutdown()


async def test_the_runner_keeps_going_whatever_a_round_meets(monkeypatch):
    rounds = []

    class Flaky:
        def call(self, method, path, body=None, timeout=30):
            rounds.append(path)
            if len(rounds) == 1:
                raise RuntimeError("something no one foresaw")
            if len(rounds) == 2:
                return ["not", "a", "job"]
            if path.startswith("commands/next"):
                return {"id": "j1", "command": "echo hi", "seconds": 999}
            raise asyncio.CancelledError

    ran = []

    async def run(command, seconds):
        ran.append((command, seconds))
        return {"exit": 0, "out": "hi\n", "err": ""}

    monkeypatch.setattr(runner, "RETRY_SECONDS", 0)
    monkeypatch.setattr(runner, "MIN_POLL_SECONDS", 0)
    monkeypatch.setattr(runner, "run", run)
    with pytest.raises(asyncio.CancelledError):
        await runner.serve(Flaky())
    # past an error and a strange answer, and never longer than 30 s
    assert ran == [("echo hi", runner.MAX_SECONDS)]
    assert rounds[-1] == "commands/j1/done"


async def test_a_command_gets_none_of_hermess_keys(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-not-for-commands")
    monkeypatch.setenv("BITTY_CONNECTOR_TOKEN", "connector-token")
    monkeypatch.setenv("PRINTER_URL", "http://192.0.2.7")
    monkeypatch.setenv("BITTY_COMMAND_ENV", "PRINTER_URL")
    printed = await runner.run("env", 5)
    names = {line.split("=", 1)[0] for line in printed["out"].splitlines()}
    assert "OPENROUTER_API_KEY" not in names and "BITTY_CONNECTOR_TOKEN" not in names
    assert {"PATH", "PRINTER_URL"} <= names


async def test_a_command_says_what_it_printed_or_why_not():
    printed = await runner.run("echo '  Printer is idle.  '", 5)
    assert printed == {"exit": 0, "out": "  Printer is idle.  \n", "err": ""}
    failed = await runner.run("echo nope >&2; exit 3", 5)
    assert (failed["exit"], failed["err"]) == (3, "nope\n")
    # a flood of output is read, not kept
    flood = await runner.run("yes 'a long line of output' | head -c 50000000", 20)
    assert len(flood["out"]) == runner.MAX_OUTPUT


async def test_a_command_too_slow_is_stopped_with_all_it_started(tmp_path):
    marker = tmp_path / "still-running"
    started = time.monotonic()
    result = await runner.run(f"(sleep 2; touch {marker}) & sleep 10", 0.5)
    assert result["timed_out"] and time.monotonic() - started < 2
    await asyncio.sleep(2.5)
    assert not marker.exists()


def test_a_redirect_is_refused_never_followed(server):
    with pytest.raises(ServerError, match="302"):
        bitty._connected().call("GET", "commands/next?wait=25")
    assert len(server["asked"]) == 1
