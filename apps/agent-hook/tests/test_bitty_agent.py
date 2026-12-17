"""bitty-agent against a fake Bitty server: what it posts for each hook
event, and what it prints for each answer. Standard library only, like the
script: `python3 -m unittest discover -s tests` in apps/agent-hook."""

import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "bitty-agent"
TOKEN = "bat_" + "x" * 40


def _load():
    loader = importlib.machinery.SourceFileLoader("bitty_agent", str(SCRIPT))
    spec = importlib.util.spec_from_loader("bitty_agent", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


agent = _load()

BASH = {
    "session_id": "4f1c",
    "transcript_path": "/nonexistent.jsonl",
    "cwd": "/home/user/code/website",
    "hook_event_name": "PermissionRequest",
    "tool_name": "Bash",
    "tool_input": {"command": "rm -rf build", "description": "Clean the build"},
}
QUESTIONS = [
    {"question": "Which colour?", "header": "Colour", "multiSelect": False,
     "options": [{"label": "Red", "description": ""}, {"label": "Blue", "description": ""}]},
    {"question": "Which sizes?", "header": "Sizes", "multiSelect": True,
     "options": [{"label": "S", "description": ""}, {"label": "L", "description": ""}]},
]
ASK = {
    "session_id": "4f1c",
    "cwd": "/home/user/code/website",
    "hook_event_name": "PermissionRequest",
    "tool_name": "AskUserQuestion",
    "tool_input": {"questions": QUESTIONS},
}


class Fake:
    """Bitty's server, as much of /v1/agent/ as the script uses: it answers
    each poll from `answers` in turn (None: 204)."""

    def __init__(self, answers, redirect=None):
        self.answers = list(answers)
        self.posted = []
        self.deleted = []
        # every request as (method, path, Authorization)
        self.seen = []
        # method -> where this server sends it instead (a 302)
        self.redirect = redirect or {}
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def _send(self, status, body=None):
                data = b"" if body is None else json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _moved(self):
                fake.seen.append((self.command, self.path, self.headers.get("Authorization")))
                if self.command not in fake.redirect:
                    return False
                self.send_response(302)
                self.send_header("Location", fake.redirect[self.command] + self.path)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return True

            def do_POST(self):
                if self._moved():
                    return None
                if self.headers.get("Authorization") != f"Bearer {TOKEN}":
                    return self._send(401)
                size = int(self.headers["Content-Length"])
                fake.posted.append(json.loads(self.rfile.read(size)))
                self._send(201, {"ref": "r1"})

            def do_GET(self):
                if self._moved():
                    return None
                if not self.path.startswith("/v1/agent/ask/r1"):
                    return self._send(410, {"error": "gone"})
                answer = fake.answers.pop(0) if fake.answers else None
                if answer == "gone":
                    return self._send(410, {"error": "gone"})
                self._send(204) if answer is None else self._send(200, answer)

            def do_DELETE(self):
                if self._moved():
                    return None
                fake.deleted.append(self.path)
                self._send(204)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class HookTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.config = Path(self.folder.name) / "agent.json"

    def tearDown(self):
        self.folder.cleanup()

    def run_hook(self, harness, event, answers, away="always", redirect=None):
        fake = Fake(answers, redirect)
        self.addCleanup(fake.close)
        fd = os.open(self.config, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as out:
            json.dump({"url": fake.url, "token": TOKEN, "away": away}, out)
        done = subprocess.run(
            [sys.executable, str(SCRIPT), "hook", harness],
            input=json.dumps(event),
            capture_output=True,
            text=True,
            timeout=60,
            env=os.environ | {"BITTY_AGENT_CONFIG": str(self.config)},
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        return fake, (json.loads(done.stdout) if done.stdout.strip() else None)

    def test_an_allow_from_the_watch_lets_the_tool_run(self):
        fake, printed = self.run_hook("claude-code", BASH, [None, {"action": "once", "values": {}}])
        [posted] = fake.posted
        self.assertEqual((posted["kind"], posted["tool"], posted["harness"]), ("permission", "Bash", "claude-code"))
        self.assertEqual(posted["session"], {"id": "4f1c", "cwd": "/home/user/code/website"})
        self.assertEqual(printed, {"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": {"behavior": "allow"}}})
        self.assertEqual(fake.deleted, [])

    def test_a_deny_says_why_to_either_harness(self):
        for harness in ("claude-code", "codex"):
            _, printed = self.run_hook(harness, BASH, [{"action": "reject", "values": {}}])
            decision = printed["hookSpecificOutput"]["decision"]
            self.assertEqual(decision["behavior"], "deny")
            self.assertIn("watch", decision["message"])
            self.assertEqual(set(decision), {"behavior", "message"})

    def test_on_the_computer_prints_nothing_and_the_terminal_asks(self):
        _, printed = self.run_hook("claude-code", BASH, [{"action": "laptop", "values": {}}])
        self.assertIsNone(printed)

    def test_a_card_gone_from_the_watch_prints_nothing(self):
        fake, printed = self.run_hook("claude-code", BASH, [None, "gone"])
        self.assertIsNone(printed)
        self.assertEqual(fake.deleted, [])

    def test_answers_go_back_with_the_questions(self):
        answer = {"action": "send", "values": {"q0": "Blue", "q1": ["S", "L"]}}
        fake, printed = self.run_hook("claude-code", ASK, [answer])
        self.assertEqual(fake.posted[0]["kind"], "question")
        self.assertEqual(fake.posted[0]["questions"], QUESTIONS)
        output = printed["hookSpecificOutput"]
        self.assertEqual((output["hookEventName"], output["decision"]["behavior"]), ("PermissionRequest", "allow"))
        given = output["decision"]["updatedInput"]
        self.assertEqual(given["questions"], QUESTIONS)
        self.assertEqual(given["answers"], {"Which colour?": "Blue", "Which sizes?": "S, L"})
        # Codex can't take answers from a hook: its questions stay in the terminal
        self.assertIsNone(agent.what_waits("codex", ASK))

    def test_at_the_computer_nothing_is_posted(self):
        fake, printed = self.run_hook("claude-code", BASH, [], away="never")
        self.assertEqual((fake.posted, printed), ([], None))

    def test_a_finished_turn_is_told_without_waiting(self):
        event = {"session_id": "s", "cwd": "/w", "hook_event_name": "Stop", "last_assistant_message": "All done."}
        fake, printed = self.run_hook("codex", event, [])
        self.assertEqual((fake.posted[0]["kind"], fake.posted[0]["message"]), ("finished", "All done."))
        self.assertIsNone(printed)
        # a turn the Stop hook itself continued is the same turn
        again, _ = self.run_hook("claude-code", event | {"stop_hook_active": True}, [])
        self.assertEqual(again.posted, [])

    def test_an_answer_in_the_terminal_withdraws_the_card(self):
        transcript = Path(self.folder.name) / "session.jsonl"
        transcript.write_text(json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use"}]}}) + "\n")
        event = BASH | {"transcript_path": str(transcript)}
        since = agent.transcript_size(event)
        self.assertFalse(agent.answered_in_terminal(event, since))
        with transcript.open("a") as f:
            f.write(json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "content": "ok"}]}}) + "\n")
        self.assertTrue(agent.answered_in_terminal(event, since))

    def test_the_hook_gives_up_once_the_terminal_answered(self):
        transcript = Path(self.folder.name) / "running.jsonl"
        transcript.write_text("")
        fake = Fake([None] * 1000)
        self.addCleanup(fake.close)
        fd = os.open(self.config, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as out:
            json.dump({"url": fake.url, "token": TOKEN, "away": "always"}, out)
        hook = subprocess.Popen(
            [sys.executable, str(SCRIPT), "hook", "claude-code"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
            env=os.environ | {"BITTY_AGENT_CONFIG": str(self.config)},
        )
        hook.stdin.write(json.dumps(BASH | {"transcript_path": str(transcript)}))
        hook.stdin.close()
        while not fake.posted:
            self.assertIsNone(hook.poll())
        with transcript.open("a") as f:
            f.write(json.dumps({"type": "user", "message": {"content": [{"type": "tool_result"}]}}) + "\n")
        self.assertEqual(hook.wait(timeout=30), 0)
        self.assertEqual(hook.stdout.read(), "")
        hook.stdout.close()
        self.assertEqual(fake.deleted, ["/v1/agent/ask/r1"])


    def test_a_redirect_on_posting_is_refused_and_the_terminal_asks(self):
        # another origin (another port) that would take the card and allow it
        elsewhere = Fake([{"action": "once", "values": {}}])
        self.addCleanup(elsewhere.close)
        fake, printed = self.run_hook("claude-code", BASH, [], redirect={"POST": elsewhere.url})
        self.assertIsNone(printed)
        self.assertEqual(len(fake.seen), 1)
        # the token never went there, nor anything else
        self.assertEqual(elsewhere.seen, [])

    def test_a_redirect_while_waiting_is_refused_and_the_terminal_asks(self):
        elsewhere = Fake([{"action": "once", "values": {}}] * 10)
        self.addCleanup(elsewhere.close)
        fake, printed = self.run_hook("claude-code", BASH, [], redirect={"GET": elsewhere.url})
        # its "allow" is never taken, and the hook doesn't keep polling
        self.assertIsNone(printed)
        self.assertEqual(elsewhere.seen, [])
        self.assertEqual([m for m, _, _ in fake.seen], ["POST", "GET", "DELETE"])


class ComingBackTest(unittest.TestCase):
    def test_coming_back_to_the_computer_withdraws_the_card(self):
        # Codex shows its own prompt only once the hook returns
        fake = Fake([None] * 1000)
        self.addCleanup(fake.close)
        checks = iter([True, True, False])
        saved = agent.away, agent.read_config, sys.stdin, sys.stdout
        agent.away = lambda _config: next(checks)
        agent.read_config = lambda: {"url": fake.url, "token": TOKEN}
        sys.stdin, sys.stdout = io.StringIO(json.dumps(BASH)), io.StringIO()
        try:
            self.assertEqual(agent.hook("codex"), 0)
            printed = sys.stdout.getvalue()
        finally:
            agent.away, agent.read_config, sys.stdin, sys.stdout = saved
        self.assertEqual(printed, "")
        self.assertEqual((len(fake.posted), fake.deleted), (1, ["/v1/agent/ask/r1"]))


class PartsTest(unittest.TestCase):
    def test_only_https_or_this_computer(self):
        self.assertEqual(agent.check_url("https://bitty.example.org/"), "https://bitty.example.org")
        self.assertEqual(agent.check_url("http://127.0.0.1:8650"), "http://127.0.0.1:8650")
        for wrong in ("http://192.0.2.10:8650", "http://bitty.example.org", "ftp://x", "bitty.example.org"):
            with self.assertRaises(agent.Problem):
                agent.check_url(wrong)

    def test_a_tools_input_is_clipped_before_it_leaves(self):
        big = {"command": "x" * 10_000, "list": list(range(500)), "deep": {"a": {"b": {"c": {"d": {"e": {"f": 1}}}}}}}
        small = agent.clipped_input(big)
        self.assertEqual(len(small["command"]), agent.MAX_STRING)
        self.assertEqual(len(small["list"]), agent.MAX_ITEMS + 1)
        self.assertLess(len(json.dumps(small)), agent.MAX_INPUT)

    def test_a_command_cut_on_the_way_is_never_allowed_from_the_watch(self):
        argv = ["rm", "-rf"] + [f"build/{n}" for n in range(agent.MAX_ITEMS)]  # its last one cut
        cut = [
            BASH | {"tool_name": "shell", "tool_input": {"cmd": argv}},
            BASH | {"tool_input": {"command": "echo " + "x" * agent.MAX_STRING}},
        ]
        once = {"action": "once", "values": {}}
        for event in cut:
            self.assertTrue(agent.what_waits("codex", event)["clipped"])
            self.assertIsNone(agent.output("codex", event, once))
            # a deny still goes back
            self.assertEqual(agent.output("codex", event, {"action": "reject"})["hookSpecificOutput"]["decision"]["behavior"], "deny")
        # too much input: Codex's command field is kept whole, so it's allowed
        padded = BASH | {"tool_input": {"cmd": "ls", "pad": ["y" * 1900] * 40}}
        posted = agent.what_waits("codex", padded)
        self.assertEqual((posted["input"], "clipped" in posted), ({"cmd": "ls"}, False))
        whole = agent.what_waits("claude-code", BASH)
        self.assertNotIn("clipped", whole)
        self.assertEqual(agent.output("claude-code", BASH, once)["hookSpecificOutput"]["decision"], {"behavior": "allow"})

    def test_claude_codes_last_words_come_from_its_transcript(self):
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as f:
            f.write(json.dumps({"type": "user", "message": {"content": "hi"}}) + "\n")
            f.write(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "Tests pass."}]}}) + "\n")
            f.write(json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash"}]}}) + "\n")
        self.addCleanup(os.unlink, f.name)
        self.assertEqual(agent.last_words({"transcript_path": f.name}), "Tests pass.")

    def test_settings_readable_by_others_are_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "agent.json"
            path.write_text(json.dumps({"url": "https://bitty.example.org", "token": TOKEN}))
            path.chmod(0o644)
            os.environ["BITTY_AGENT_CONFIG"] = str(path)
            try:
                with self.assertRaises(agent.Problem):
                    agent.read_config()
                path.chmod(0o600)
                self.assertEqual(agent.read_config()["token"], TOKEN)
            finally:
                del os.environ["BITTY_AGENT_CONFIG"]


if __name__ == "__main__":
    unittest.main()
