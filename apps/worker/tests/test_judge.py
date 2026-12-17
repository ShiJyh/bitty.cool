import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from bitty_worker import judge as judging
from bitty_worker.judge import Endpoint, Heard, Judge


@pytest.fixture
def endpoint():
    """A stand-in OpenAI-compatible endpoint: how it answers a chat, which
    models it lists, and what it was asked."""
    state = {"answer": {"played_back": ["voice-2"]}, "asked": [], "models": ["judge-model"], "redirect": None}

    class Handler(BaseHTTPRequestHandler):
        def _send(self, status, body):
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            state["asked"].append((self.path, self.headers.get("Authorization"), None))
            if state["redirect"]:
                self.send_response(302)
                self.send_header("Location", state["redirect"])
                self.end_headers()
                return
            if state["models"] is None:
                return self._send(404, {"error": "not here"})
            self._send(200, {"object": "list", "data": [{"id": m} for m in state["models"]]})

        def do_POST(self):
            state["asked"].append(
                (
                    self.path,
                    self.headers.get("Authorization"),
                    json.loads(self.rfile.read(int(self.headers["Content-Length"]))),
                )
            )
            if state["answer"] == "login page":
                data = b"<html>log in</html>"
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if state["answer"] is None:
                self.close_connection = True
                self.wfile.write(b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n{")
                return
            self._send(200, {"choices": [{"message": {"content": json.dumps(state["answer"])}}]})

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{server.server_port}/v1"
    yield state
    server.shutdown()


VOICES = {"voice-1": Heard("Sam", 0.0, ["coffee?"]), "voice-2": Heard(None, 0.8, ["breaking news"])}


DOWN = Endpoint("http://127.0.0.1:9/v1", "judge-model")


def test_it_asks_the_endpoint_with_its_key_and_reads_the_answer(endpoint):
    judge = Judge([Endpoint(endpoint["url"], "judge-model", "sk-test")], {})
    assert judge.played_back(VOICES) == {"voice-2"}
    path, auth, body = endpoint["asked"][0]
    assert path == "/v1/chat/completions"
    assert auth == "Bearer sk-test"
    assert body["model"] == "judge-model"
    assert body["response_format"]["type"] == "json_schema"


def test_a_failed_call_rests_that_judge_and_a_strange_answer_skips_only_its_piece(endpoint):
    judge = Judge([Endpoint(endpoint["url"], "judge-model")], {})
    endpoint["answer"] = {"played_back": None}
    assert judge.played_back(VOICES) == set()
    endpoint["answer"] = {"played_back": ["voice-2", "voice-9"]}
    # the next piece is judged; a voice it wasn't asked about isn't taken
    assert judge.played_back(VOICES) == {"voice-2"}
    endpoint["answer"] = None
    assert judge.played_back(VOICES) == set()
    endpoint["answer"] = {"played_back": ["voice-2"]}
    asked = len(endpoint["asked"])
    assert judge.played_back(VOICES) == set()
    assert len(endpoint["asked"]) == asked


def test_the_next_judge_is_asked_while_the_first_rests_from_piece_to_piece(endpoint, monkeypatch):
    resting = {}
    second = Endpoint(endpoint["url"], "judge-model")
    assert Judge([DOWN, second], resting).played_back(VOICES) == {"voice-2"}
    assert resting[DOWN.named] > 0 and all("sk" not in str(n) for n in resting)
    # the next piece doesn't wait on the one resting
    asked = len(endpoint["asked"])
    assert Judge([DOWN, second], resting).played_back(VOICES) == {"voice-2"}
    assert len(endpoint["asked"]) == asked + 1
    # once rested, it's asked first again, and the rest is forgotten
    rested = resting[DOWN.named] + 1
    monkeypatch.setattr(judging.time, "monotonic", lambda: rested)
    assert Judge([DOWN], resting).played_back(VOICES) == set()


def test_a_check_says_whether_it_answers_and_has_the_model(endpoint):
    found = judging.check(Endpoint(endpoint["url"], "judge-model", "sk-test"))
    assert found == {"answers": True, "model": True}
    assert endpoint["asked"][-1][:2] == ("/v1/models", "Bearer sk-test")
    assert judging.check(Endpoint(endpoint["url"], "other-model")) == {"answers": True, "model": False}
    endpoint["models"] = None
    assert judging.check(Endpoint(endpoint["url"], "judge-model")) == {"answers": True, "model": None}
    down = judging.check(DOWN)
    assert down["answers"] is False and down["error"]


def test_an_endpoint_is_read_as_the_server_sends_it():
    given = {"url": "http://192.0.2.5:8080/v1/", "model": "small", "key": None}
    assert Endpoint.read(given) == Endpoint("http://192.0.2.5:8080/v1", "small")
    for bad in ({"url": "file:///etc", "model": "m"}, {"url": "http://h/v1", "model": ""}, "http://h/v1"):
        with pytest.raises(TypeError):
            Endpoint.read(bad)


def test_a_judge_that_answers_with_a_page_rests_and_the_next_is_asked(endpoint):
    resting = {}
    first, second = Endpoint(endpoint["url"], "judge-model"), Endpoint(endpoint["url"], "other-model", "k")
    endpoint["answer"] = "login page"
    assert Judge([first, second], resting).played_back(VOICES) == set()
    assert set(resting) == {first.named, second.named}


def test_a_redirect_is_refused_so_the_key_goes_nowhere_else(endpoint):
    endpoint["redirect"] = endpoint["url"] + "/elsewhere"
    found = judging.check(Endpoint(endpoint["url"], "judge-model", "sk-test"))
    assert found["answers"] is False and "302" in found["error"]
    assert len(endpoint["asked"]) == 1
