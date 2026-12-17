"""Bitty's tab in Hermes's dashboard: the proxy to Bitty's server, against a stand-in."""

import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

HERE = Path(__file__).parents[1] / "dashboard"
TOKEN = "d" * 43


def _api():
    # imported by itself, as Hermes's dashboard imports it
    spec = importlib.util.spec_from_file_location("hermes_dashboard_plugin_bitty", HERE / "plugin_api.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def bitty(monkeypatch, tmp_path):
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def _answer(self):
            length = int(self.headers.get("Content-Length") or 0)
            seen.append((self.command, self.path, dict(self.headers), self.rfile.read(length)))
            body = json.dumps({"in": self.headers.get("Authorization") == f"Bearer {TOKEN}"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("X-Frame-Options", "SAMEORIGIN")
            self.send_header("Set-Cookie", "bitty_console=from-bitty; Path=/")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_POST = _answer

        def log_message(self, *args):
            pass

    http = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    settings = tmp_path / "bitty.json"
    settings.write_text(json.dumps({"url": f"http://127.0.0.1:{http.server_port}", "token": TOKEN}))
    monkeypatch.setenv("BITTY_DASHBOARD_FILE", str(settings))
    # a proxy from the environment is never used: the token goes straight
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    app = FastAPI()
    # the dashboard with its sign-in (gated), as when reachable from elsewhere
    app.state.auth_required = True
    app.include_router(_api().router, prefix="/api/plugins/bitty")
    yield TestClient(app), seen, settings
    http.shutdown()


def test_the_console_comes_from_bitty_unsigned_with_only_its_own_headers(bitty):
    client, seen, _ = bitty
    page = client.get("/api/plugins/bitty/console/voices", headers={"Cookie": "hermes_session=secret"})
    assert page.status_code == 200 and page.headers["X-Frame-Options"] == "SAMEORIGIN"
    assert "set-cookie" not in page.headers
    method, path, headers, _ = seen[0]
    assert (method, path) == ("GET", "/hermes/console/voices")
    assert "Authorization" not in headers and "Cookie" not in headers


def test_its_api_is_signed_with_the_dashboards_token_and_keeps_the_consoles_header(bitty):
    client, seen, _ = bitty
    answer = client.post(
        "/api/plugins/bitty/v1/console/voices/voice-1/name?x=1",
        json={"name": "Sam"},
        headers={"X-Bitty-Console": "1", "Cookie": "hermes_session=secret"},
    )
    assert answer.json() == {"in": True}
    method, path, headers, body = seen[0]
    assert (method, path) == ("POST", "/v1/console/voices/voice-1/name?x=1")
    assert headers["Authorization"] == f"Bearer {TOKEN}" and headers["X-Bitty-Console"] == "1"
    assert "Cookie" not in headers and json.loads(body) == {"name": "Sam"}


def test_without_a_token_it_asks_unsigned_and_the_console_says_so(bitty):
    client, seen, settings = bitty
    found = json.loads(settings.read_text())
    settings.write_text(json.dumps({"url": found["url"]}))
    assert client.get("/api/plugins/bitty/v1/console/session").json() == {"in": False}
    assert "Authorization" not in seen[0][2]


def test_without_the_dashboards_sign_in_nothing_is_signed(bitty):
    # loopback mode: any program here could reach the route, so no token goes
    client, seen, _ = bitty
    client.app.state.auth_required = False
    assert client.get("/api/plugins/bitty/v1/console/session").json() == {"in": False}
    assert "Authorization" not in seen[0][2]


def test_the_token_goes_only_over_https_or_to_this_machine(bitty):
    client, seen, settings = bitty
    settings.write_text(json.dumps({"url": "http://192.0.2.5:8650", "token": TOKEN}))
    assert client.get("/api/plugins/bitty/v1/console/session").status_code == 503
    assert seen == []


def test_dot_segments_never_reach_past_the_consoles_routes(bitty):
    client, seen, _ = bitty
    for path in ("v1/console/%2e%2e/%2e%2e/v1/watches", "v1/console/.%2e/x", "console/%2E%2E/v1/console/session"):
        assert client.get(f"/api/plugins/bitty/{path}").status_code == 404
    assert seen == []
