"""Claude Code and Codex, answered from the wrist.

On each of the user's computers, a hook (apps/agent-hook, `bitty-agent`)
runs when Claude Code or Codex waits on the user while they're away from it:
a tool to allow or deny, a question to answer (Claude Code's
AskUserQuestion), or a turn that ended. It posts what waits here with the
computer's own token (`Computers`, made and revoked on the console; only its
digest is kept), and long-polls for the answer, each poll a heartbeat: an
item nobody polled for HEARTBEAT_SECONDS was given up by its hook (the user
answered in the terminal, or the hook was killed) and leaves the watch.

The items live in memory only, numbered on the board (board.py) with
OpenChamber's, so the watch lists and answers them the same way
(`/v1/chamber`). A computer can post and wait, never answer: only the
user, on the watch, does. Never `always`, a session's grant or a rule: an
allow is for this one call. "On the computer" (`laptop`) gives no decision,
and the terminal's own prompt asks.
"""

import asyncio
import hashlib
import hmac
import json
import logging
import re
import secrets
import shlex
import threading
import time
import unicodedata
from pathlib import Path, PurePosixPath, PureWindowsPath

from bitty_server.board import Board, Gone, Refused
from bitty_server.files import write_private

log = logging.getLogger("bitty-server.agents")

# the harnesses bitty-agent speaks for, by their names; any other agent may
# post too (docs/extending.md), named by its own `harness_name`
HARNESSES = {"claude-code": "Claude Code", "codex": "Codex"}
# a slug, as the harness ids above: 32 characters is room for any tool's name
HARNESS_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
# what a hook may say of itself and its computer on the card's one-line
# header ("Aider on Studio (studio)"), so the computer named on the console
# still shows on a round watch's 480 px screen
HARNESS_NAME = 24
# names the user knows as Bitty's own sources: another agent can't take one,
# so a card never claims to come from somewhere it doesn't
# (compared by letters and digits alone, so "Open-Chamber" is one too)
RESERVED_NAMES = {"openchamber", "opencode", "claudecode", "codex", "hermes", "openclaw", "bitty"}
KINDS = {"permission", "question", "finished", "failed"}
# a hook's poll lasts 25 s at most (bitty-agent: a 10 s wait, 15 s more for
# the request): two missed polls and it's gone
HEARTBEAT_SECONDS = 60
# an answer a hook may not have received (its poll cut off): given again.
# The hook tries again 3 s after a failed poll, so this covers several tries
# of 25 s; ours, not the harness's
ANSWER_KEPT_SECONDS = 120
# a turn's "Done" or "Failed" (no hook waits for it) stays on the watch for
# half a day unless dismissed or its session asks again: a day's work, not
# yesterday's. Ours, not the harness's
FINISHED_KEPT_SECONDS = 12 * 3600
# how often the sweep runs: an item leaves the watch at most this long after
# HEARTBEAT_SECONDS, and an answer after ANSWER_KEPT_SECONDS
SWEEP_SECONDS = 10
MAX_TEXT = 600
# a command is approved only when it's shown whole; a longer one is answered
# on the computer
MAX_COMMAND = 1500
# what one computer may have waiting at once: a hook gone wrong can't take
# every number
PER_COMPUTER = 20
# Claude Code's AskUserQuestion asks 1 to 4 questions of 2 to 4 options
# (its tool's schema): these are ours, with room, so a later Claude Code
# asking a few more still reaches the watch, while a card stays small
MAX_QUESTIONS = 6
MAX_OPTIONS = 12
MAX_NAME = 60
ACTIONS = {
    "once": "Allow",
    "reject": "Deny",
    "send": "Send",
    "laptop": "On the computer",
    "dismiss": "Dismiss",
}
DONE = {
    "once": "allowed",
    "reject": "denied",
    "send": "sent",
    "laptop": "left for the computer",
    "dismiss": "dismissed",
}


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Computers:
    """The computers whose hooks may post here, each with its own token, kept
    as its digest in the state folder: the token is shown once, when made."""

    def __init__(self, path: Path, clock=time.time):
        self.path = path
        self.clock = clock
        self.lock = threading.Lock()
        self._parsed: tuple[tuple, list] | None = None

    def _read(self) -> list[dict]:
        try:
            stat = self.path.stat()
        except FileNotFoundError:
            return []
        mark = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
        if self._parsed is None or self._parsed[0] != mark:
            self._parsed = (mark, json.loads(self.path.read_text()).get("computers", []))
        return [dict(c) for c in self._parsed[1]]

    def _write(self, computers: list[dict]) -> None:
        write_private(self.path, json.dumps({"computers": computers}, indent=2) + "\n")

    def any(self) -> bool:
        return bool(self._read())

    def listed(self) -> list[dict]:
        """For the console: never a token or its digest."""
        return [{k: c.get(k) for k in ("id", "name", "made_at", "last_seen")} for c in self._read()]

    def make(self, name: object) -> dict:
        """A new computer and its token, which is never shown again."""
        name = _name(name)
        token = "bat_" + secrets.token_urlsafe(32)
        computer = {
            "id": f"computer-{secrets.token_hex(4)}",
            "name": name,
            "digest": _digest(token),
            "made_at": self.clock(),
            "last_seen": None,
        }
        with self.lock:
            self._write(self._read() + [computer])
        return {"id": computer["id"], "name": name, "token": token}

    def find(self, token: str) -> dict | None:
        given = _digest(token)
        return next((c for c in self._read() if hmac.compare_digest(c["digest"], given)), None)

    def seen(self, computer: dict) -> None:
        """When a computer's hook was last heard from, at most once a minute."""
        if self.clock() - (computer.get("last_seen") or 0) <= 60:
            return
        with self.lock:
            stored = self._read()
            for c in stored:
                if c["id"] == computer["id"]:
                    c["last_seen"] = self.clock()
            self._write(stored)

    def forget(self, computer: str) -> bool:
        """Revokes a computer's token at once."""
        with self.lock:
            stored = self._read()
            left = [c for c in stored if c["id"] != computer]
            if len(left) == len(stored):
                return False
            self._write(left)
            return True

    def rename(self, computer: str, name: object) -> bool:
        name = _name(name)
        with self.lock:
            stored = self._read()
            for c in stored:
                if c["id"] == computer:
                    c["name"] = name
                    self._write(stored)
                    return True
            return False


def _name(name: object) -> str:
    if not isinstance(name, str) or not name.strip():
        raise Refused("name the computer")
    return "".join(c for c in name.strip() if c.isprintable())[:MAX_NAME] or "Computer"


class Agents:
    """What the computers' hooks wait on the user for, in memory only."""

    def __init__(self, computers: Computers, clock=time.monotonic):
        self.computers = computers
        self.clock = clock
        self.items: dict[str, dict] = {}
        # every ask still known, by its handle (the hook's ref), in one of
        # three states:
        # - waiting: `key` names its item on the board, `answer` is None;
        # - answered (a permission or a question): `answer` is set and `key`
        #   None, kept ANSWER_KEPT_SECONDS for a poll that was cut off;
        # - gone: neither (its hook gave up, or it was dropped from the board
        #   unanswered): a poll waiting then hears it's gone, and the next
        #   sweep forgets it (a poll after that hears the same: Gone).
        # A finished notice is waiting until it's dismissed (then forgotten
        # at once) or dropped (gone)
        self._asks: dict[str, dict] = {}
        Board().join(self)

    # --- what a hook posts --------------------------------------------------

    async def ask(self, computer: dict, body: dict) -> str:
        """Puts what a hook waits for on the board; its handle, for the hook
        to poll with. Refused when it doesn't fit; Busy when there's no room."""
        harness, kind = body.get("harness"), body.get("kind")
        if not isinstance(harness, str) or not HARNESS_ID.fullmatch(harness):
            raise Refused("harness is a short id: lowercase letters, digits and dashes")
        harness_name = HARNESSES.get(harness) or (
            _label(body.get("harness_name"), HARNESS_NAME) or _label(harness, HARNESS_NAME)
        )
        if harness not in HARNESSES and _plain(harness_name) in RESERVED_NAMES:
            raise Refused(f"{harness_name} is a name Bitty gives its own sources: use another")
        if kind not in KINDS:
            raise Refused(f"kind is one of {', '.join(sorted(KINDS))}")
        session = body.get("session") if isinstance(body.get("session"), dict) else {}
        # Claude Code's and Codex's session ids are UUIDs: 200 is our bound on
        # what a hook may make us keep, with room for another harness's
        session_id = str(session.get("id") or "")[:200]
        made = _item(kind, body)
        mine = [a for a in self._asks.values() if a["computer"] == computer["id"] and a["key"]]
        if len(mine) >= PER_COMPUTER:
            raise Busy("too many things wait from this computer already")
        # a session that asks again is working again: its last notice goes
        # (the same harness's: two agents on one computer may share a session id)
        await self._drop(
            a["key"]
            for a in mine
            if a["harness"] == harness
            and a["session"] == session_id
            and a["kind"] in ("finished", "failed")
        )
        number = self.board.number()
        if number is None:
            raise Busy("99 things wait on the user already")
        handle = secrets.token_urlsafe(18)
        key = f"agent:{handle}"
        host = _label(body.get("computer"), HARNESS_NAME)
        place = computer["name"]
        if host and host != place:
            place = f"{place} ({host})"
        cwd = str(session.get("cwd") or "")
        item = {
            "id": number,
            "ref": secrets.token_hex(4),
            "at": int(time.time() * 1000),
            "harness": harness_name,
            "computer": place,
            "session": {"id": session_id, "title": "", "project": _folder(cwd)},
            **made,
            "_key": key,
            "_handle": handle,
        }
        self.items[key] = item
        self._asks[handle] = {
            "key": key,
            "computer": computer["id"],
            "harness": harness,
            "kind": kind,
            "session": session_id,
            "polled": self.clock(),
            "polling": 0,
            "answer": None,
            "answered": None,
            "event": asyncio.Event(),
        }
        log.info(
            "a computer's %s waits: %s, %d fields",
            harness,
            kind,
            len(item["fields"]),
        )
        await self.board.tell(item)
        return handle

    async def wait(self, computer: dict, handle: str, seconds: float) -> dict | None:
        """The answer to `handle`, waiting up to `seconds` for it; None when
        none came. Gone when it isn't waiting (given up, or answered long ago)."""
        ask = self._asks.get(handle)
        if ask is None or ask["computer"] != computer["id"]:
            raise Gone("that isn't waiting any more")
        ask["polled"] = self.clock()
        if ask["answer"] is None and ask["key"] is not None:
            ask["polling"] += 1
            try:
                await asyncio.wait_for(ask["event"].wait(), seconds)
            except TimeoutError:
                pass
            finally:
                ask["polling"] -= 1
                ask["polled"] = self.clock()
        if ask["answer"] is not None:
            return ask["answer"]
        if ask["key"] is None:
            raise Gone("that isn't waiting any more")
        return None

    async def withdraw(self, computer: dict, handle: str) -> None:
        """The hook is done with it: answered in the terminal, or it ended."""
        ask = self._asks.get(handle)
        if ask is None or ask["computer"] != computer["id"]:
            return
        await self._drop([ask["key"]])  # a poll waiting on it hears it's gone
        del self._asks[handle]

    async def forget_computer(self, computer: str) -> None:
        """A computer's token was revoked: what it posted goes."""
        handles = [h for h, a in self._asks.items() if a["computer"] == computer]
        keys = [self._asks.pop(h)["key"] for h in handles]
        await self._drop(keys)

    # --- the user's answer ----------------------------------------------------

    async def answer(self, http, number: int, ref: str, action: str, values: dict) -> str:
        item = next((i for i in self.items.values() if i["id"] == number), None)
        if item is None or item["ref"] != ref:
            raise Gone("that isn't waiting any more")
        ask = self._asks.get(item["_handle"])
        if ask is None:
            raise Gone("that isn't waiting any more")
        if action not in {a["id"] for a in item["actions"]}:
            raise Refused(f"#{number} can't be answered with {action}")
        if ask["kind"] in ("permission", "question") and not self._alive(ask):
            # its hook gave up: an answer now would reach nothing
            await self._drop([item["_key"]])
            raise Gone("the computer stopped waiting for that")
        answered = {}
        if action == "send":
            answered = _answers(item, values)
        if ask["kind"] in ("permission", "question"):
            ask["answer"] = {"action": action, "values": answered}
            ask["answered"] = self.clock()
            # off the board: no longer one of the computer's PER_COMPUTER
            ask["key"] = None
            ask["event"].set()
        else:
            del self._asks[item["_handle"]]
        await self._drop([item["_key"]])
        log.info("answered a computer's #%d: %s", number, DONE[action])
        return DONE[action]

    # --- keeping it tidy ------------------------------------------------------

    def _alive(self, ask: dict) -> bool:
        return ask["polling"] > 0 or self.clock() - ask["polled"] < HEARTBEAT_SECONDS

    async def sweep(self) -> None:
        """Drops what no hook waits for any more, finished notices after a
        while, and answers kept long enough."""
        now = self.clock()
        gone = []
        for handle, ask in list(self._asks.items()):
            if ask["answer"] is not None:
                if now - ask["answered"] > ANSWER_KEPT_SECONDS:
                    del self._asks[handle]
            elif ask["key"] is None:
                # gone: nothing more comes of it
                del self._asks[handle]
            elif ask["kind"] in ("finished", "failed"):
                if now - ask["polled"] > FINISHED_KEPT_SECONDS:
                    gone.append(self._asks.pop(handle)["key"])
            elif not self._alive(ask):
                gone.append(ask["key"])
                ask["key"] = None
        if gone:
            log.info("no hook waits any more for %d of the computers' items", len(gone))
        await self._drop(gone)

    async def run(self) -> None:
        while True:
            await asyncio.sleep(SWEEP_SECONDS)
            try:
                await self.sweep()
            except Exception as e:  # noqa: BLE001 (one bad sweep mustn't end the loop)
                log.warning("tidying the computers' items failed: %s", e)

    async def _drop(self, keys) -> None:
        dropped = [self.items.pop(k) for k in list(keys) if k in self.items]
        for item in dropped:
            ask = self._asks.get(item["_handle"])
            if ask is not None and ask["answer"] is None:
                ask["key"] = None
                ask["event"].set()  # a poll waiting on it hears it's gone
        if dropped:
            await self.board.tell(None)


class Busy(Exception):
    """No room for another item now."""


def _item(kind: str, body: dict) -> dict:
    """The words, fields and buttons of what a hook posted."""
    tool = _clip(str(body.get("tool") or "a tool"), 60)
    if kind == "permission":
        command, about = _describe(body.get("input"))
        message = _clip(str(body.get("message") or ""), 300)
        if body.get("clipped") is True or _cut(body.get("input")):
            # part of the command was cut on the computer: what would run
            # isn't what's shown, so it's never allowed from the watch
            return {
                "kind": "permission",
                "title": f"Allow {tool}?",
                "text": "The command was too long to send whole: answer it on the computer.",
                "fields": [],
                "actions": _actions("reject", "laptop"),
            }
        if command is not None and len(command) > MAX_COMMAND:
            return {
                "kind": "permission",
                "title": f"Allow {tool}?",
                "text": "The command is too long to show here: answer it on the computer.",
                "fields": [],
                "actions": _actions("reject", "laptop"),
            }
        text = "\n".join(filter(None, [command, about, message]))
        return {
            "kind": "permission",
            "title": f"Allow {tool}?",
            "text": text,
            "fields": [],
            "actions": _actions("once", "reject", "laptop"),
        }
    if kind == "question":
        questions = body.get("questions")
        if not isinstance(questions, list) or not 1 <= len(questions) <= MAX_QUESTIONS:
            raise Refused(f"a question has 1 to {MAX_QUESTIONS} questions")
        fields = [_question(n, q) for n, q in enumerate(questions)]
        return {
            "kind": "question",
            "title": "A question" if len(fields) == 1 else "Questions",
            "text": "",
            "fields": fields,
            "actions": _actions("send", "laptop"),
        }
    message = _clip(_visible(str(body.get("message") or ""), keep=" \n"))
    return {
        "kind": kind,
        "title": "Done" if kind == "finished" else "Failed",
        "text": message,
        "fields": [],
        "actions": _actions("dismiss"),
    }


def _question(n: int, question: object) -> dict:
    if not isinstance(question, dict) or not isinstance(question.get("question"), str):
        raise Refused("each question has its words")
    options = question.get("options") or []
    if not isinstance(options, list) or len(options) > MAX_OPTIONS:
        raise Refused(f"a question has at most {MAX_OPTIONS} options")
    shown = []
    for option in options:
        if not isinstance(option, dict) or not isinstance(option.get("label"), str):
            raise Refused("each option has a label")
        label = _clip(option["label"], 200)
        about = _clip(str(option.get("description") or ""), 200)
        shown.append(
            {"value": label, "label": label} | ({"description": about} if about != label else {})
        )
    multi = question.get("multiSelect") is True
    return {
        "key": f"q{n}",
        "label": _clip(question["question"], 300),
        # Claude Code's own prompt takes an answer of the user's words too
        # (Other); a choice of several is only its options
        "type": "multi" if multi else "choice",
        "options": shown,
        "custom": not multi,
        "required": True,
    }


def _answers(item: dict, values: dict) -> dict:
    """The watch's values, checked against the item's fields: a string for a
    choice, a list for a choice of several."""
    answered = {}
    for field in item["fields"]:
        value = values.get(field["key"])
        if value in (None, "", []):
            raise Refused(f"{field['label']} needs an answer")
        if field["type"] == "multi":
            value = value if isinstance(value, list) else [value]
            labels = {o["value"] for o in field["options"]}
            if not all(isinstance(v, str) and v in labels for v in value):
                raise Refused(f"{field['label']}: pick from its options")
            answered[field["key"]] = value
        else:
            if not isinstance(value, str) or len(value) > 2000:
                raise Refused(f"{field['label']} needs words")
            answered[field["key"]] = value.strip()
    return answered


def _describe(given: object) -> tuple[str | None, str]:
    """A tool's input in words: the command (shown whole, control characters
    written out) or the path it touches, and the rest, clipped."""
    if not isinstance(given, dict):
        return None, _clip(_visible(str(given or "")))
    command = given.get("command") or given.get("cmd")
    if isinstance(command, list) and all(isinstance(c, str) for c in command):
        command = shlex.join(command)
    if isinstance(command, str) and command.strip():
        about = given.get("description") or given.get("justification") or ""
        return _visible(command, keep=" \n"), _clip(_visible(str(about)), 300)
    for name in ("file_path", "path", "url", "notebook_path"):
        if isinstance(given.get(name), str):
            rest = {k: v for k, v in given.items() if k != name}
            return _visible(given[name]), _clip(_visible(_compact(rest)))
    return None, _clip(_visible(_compact(given)))


def _cut(given: object) -> bool:
    """Whether a command looks cut by bitty-agent's clipping (a string, or an
    argument, ending in "…", or "…" for the arguments dropped), for a hook
    that didn't say so: a command that really ends so is answered on the
    computer, which costs nothing."""
    if not isinstance(given, dict):
        return False
    command = given.get("command") or given.get("cmd")
    parts = command if isinstance(command, list) else [command]
    return any(isinstance(p, str) and p.endswith("…") for p in parts)


def _compact(value: dict) -> str:
    if not value:
        return ""
    return json.dumps(value, ensure_ascii=False, separators=(", ", ": "))


def _actions(*ids: str) -> list[dict]:
    return [{"id": i, "label": ACTIONS[i]} for i in ids]


def _visible(text: str, keep: str = " ") -> str:
    """Control characters written out (\\n, \\x1b), so nothing in a command hides."""
    return "".join(c if c.isprintable() or c in keep else repr(c)[1:-1] for c in text)


def _label(text: object, limit: int) -> str:
    """A name a hook gives, as one line of what shows: control and invisible
    formatting characters (a zero-width space, a direction override) go,
    runs of whitespace become one space, cut to `limit`; '' for none."""
    if not isinstance(text, str):
        return ""
    shown = "".join(c for c in text if not unicodedata.category(c).startswith("C") or c.isspace())
    return _clip(re.sub(r"\s+", " ", shown), limit)


def _plain(name: str) -> str:
    """A name by its letters and digits alone, as RESERVED_NAMES are kept."""
    return "".join(c for c in unicodedata.normalize("NFKC", name).casefold() if c.isalnum())


def _clip(text: str, limit: int = MAX_TEXT) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _folder(cwd: str) -> str:
    """The working folder's name, from a Unix or a Windows path."""
    if not cwd:
        return ""
    path = PureWindowsPath(cwd) if "\\" in cwd else PurePosixPath(cwd)
    return _clip(path.name, 60)
