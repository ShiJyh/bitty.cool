"""The watches paired with this server, and pairing a new one.

Each watch makes its own key and sends only its SHA-256: the key itself
never travels back, and the server keeps no secret it could leak. Pairing
is closed unless the user opens it from the console, for PAIRING_SECONDS:

1. The watch asks (`request`) with its name and the key's digest, and shows
   the 6-digit code it's given.
2. The user types that code in the console (`approve`), which sees each
   request's address and age, since its name is the asker's to choose.
3. The watch, polling with its key, finds itself paired.

Or, for a watch reached over adb, the console makes a one-time pass
(`adb_pass`) that pairs the watch presenting it without a code.

Kept as JSON in the state folder; a watch's key is checked by its digest.
"""

import copy
import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from pathlib import Path

from bitty_server.files import write_private

PAIRING_SECONDS = 10 * 60
MAX_PENDING = 10
PER_ADDRESS = 3
DIGEST = re.compile(r"[0-9a-f]{64}")
MAX_NAME = 60


class Closed(Exception):
    """Pairing isn't open: the console opens it."""


class Refused(ValueError):
    """A request that can't be taken, and why."""


def digest(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


class Watches:
    def __init__(self, path: Path, clock=time.time):
        self.path = path
        self.clock = clock
        self.lock = threading.Lock()
        # the file as last parsed, by its stat: every request of a watch
        # checks its key, and the file seldom changes
        self._parsed: tuple[tuple, dict] | None = None

    def _read(self) -> dict:
        try:
            stat = self.path.stat()
            mark = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
            if self._parsed is None or self._parsed[0] != mark:
                self._parsed = (mark, json.loads(self.path.read_text()))
            stored = copy.deepcopy(self._parsed[1])
        except FileNotFoundError:
            stored = {}
        stored.setdefault("watches", [])
        stored.setdefault("pending", [])
        stored.setdefault("passes", [])
        now = self.clock()
        stored["pending"] = [p for p in stored["pending"] if p["until"] > now]
        stored["passes"] = [p for p in stored["passes"] if p["until"] > now]
        return stored

    def _write(self, stored: dict) -> None:
        write_private(self.path, json.dumps(stored, indent=2) + "\n")

    # -- the watches --------------------------------------------------------------

    def listed(self, allowed=None) -> list[dict]:
        """The paired watches, for the console: never their keys or push
        registrations. `push` is "on" (registered for Web Push), "blocked"
        (registered on a push service `allowed`, push.on_allowed_host's
        question, says no to now), "update" (its app is older than Web Push:
        it registered a Firebase token) or None."""
        return [
            {k: w.get(k) for k in ("id", "name", "paired_at", "last_seen", "address")}
            | {"push": _push_state(w.get("push"), allowed)}
            for w in self._read()["watches"]
        ]

    def find(self, key: str) -> dict | None:
        """The paired watch whose key this is."""
        given = digest(key)
        return next(
            (w for w in self._read()["watches"] if hmac.compare_digest(w["key"], given)), None
        )

    def seen(self, found: dict, address: str) -> None:
        """When a watch (as `find` gave it) was last heard from, at most once
        a minute."""
        if self.clock() - found.get("last_seen", 0) <= 60:
            return
        watch = found["id"]
        with self.lock:
            stored = self._read()
            for w in stored["watches"]:
                if w["id"] == watch and self.clock() - w.get("last_seen", 0) > 60:
                    w["last_seen"], w["address"] = self.clock(), address
                    self._write(stored)

    def register_push(
        self, watch: str, registration: dict | str | None, sent: dict | None = None
    ) -> None:
        """Where a watch's push service reaches it and the keys to seal for it
        (push.subscription's), OUTDATED for an app older than Web Push, or None
        (it's gone). Replacing it clears what the service last refused.
        `sent`: only while the registration is still that one (what a push
        was sent to), so an answer to an old push never drops a new one."""
        with self.lock:
            stored = self._read()
            for w in stored["watches"]:
                if w["id"] == watch and (sent is None or w.get("push") == sent):
                    w["push"] = registration
                    w.pop("push_refused", None)
            self._write(stored)

    def push_registrations(self) -> dict[str, dict]:
        """Each watch registered for Web Push: its endpoint and keys."""
        return {
            w["id"]: w["push"] for w in self._read()["watches"] if isinstance(w.get("push"), dict)
        }

    def push_answered(self, watch: str, refused: int | None, sent: dict | None = None) -> None:
        """What the push service last answered for a watch: its status when
        it refused this server's key (401, 403), None when it took one.
        `sent`: kept only while the registration is still the one it was
        sent to."""
        found = next((w for w in self._read()["watches"] if w["id"] == watch), {})
        if found.get("push_refused") == refused or (sent is not None and found.get("push") != sent):
            return
        with self.lock:
            stored = self._read()
            for w in stored["watches"]:
                if w["id"] == watch and (sent is None or w.get("push") == sent):
                    if refused is None:
                        w.pop("push_refused", None)
                    else:
                        w["push_refused"] = refused
            self._write(stored)

    def push_summary(self, allowed=None) -> dict[str, int]:
        """How many watches are registered (where pushes go now: `allowed`,
        as in `listed`), registered on a push service no longer allowed
        (`blocked`), have an app to update, or were last refused by their
        push service (for doctor and the console)."""
        found = self._read()["watches"]
        states = [_push_state(w.get("push"), allowed) for w in found]
        return {
            "watches": len(found),
            "registered": states.count("on"),
            "blocked": states.count("blocked"),
            "update": states.count("update"),
            "refused": sum(bool(w.get("push_refused")) for w in found),
        }

    def forget(self, watch: str) -> bool:
        """Unpairs a watch: its key stops working at once."""
        with self.lock:
            stored = self._read()
            left = [w for w in stored["watches"] if w["id"] != watch]
            if len(left) == len(stored["watches"]):
                return False
            stored["watches"] = left
            self._write(stored)
            return True

    def rename(self, watch: str, name: str) -> bool:
        name = _name(name)
        with self.lock:
            stored = self._read()
            for w in stored["watches"]:
                if w["id"] == watch:
                    w["name"] = name
                    self._write(stored)
                    return True
            return False

    # -- pairing ------------------------------------------------------------------

    def window(self) -> dict:
        """Whether pairing is open, till when, and what waits."""
        stored = self._read()
        until = stored.get("open_until", 0)
        return {
            "open_until": until if until > self.clock() else None,
            "pending": [
                {k: p[k] for k in ("code", "name", "address", "asked_at")}
                for p in stored["pending"]
            ],
        }

    def open(self) -> float:
        with self.lock:
            stored = self._read()
            stored["open_until"] = self.clock() + PAIRING_SECONDS
            self._write(stored)
            return stored["open_until"]

    def close(self) -> None:
        with self.lock:
            stored = self._read()
            stored["open_until"] = 0
            stored["pending"] = []
            self._write(stored)

    def adb_pass(self) -> str:
        """A one-time pass that pairs the watch presenting it, for PAIRING_SECONDS."""
        token = secrets.token_urlsafe(18)
        with self.lock:
            stored = self._read()
            stored["passes"].append(
                {"digest": digest(token), "until": self.clock() + PAIRING_SECONDS}
            )
            self._write(stored)
        return token

    def request(
        self, name: object, key_digest: object, address: str, adb_pass: object = None
    ) -> dict:
        """A watch asks to pair: `{"code"}` to show, or `{"paired": True}`
        straight away for one with a valid adb pass."""
        if not isinstance(key_digest, str) or not DIGEST.fullmatch(key_digest):
            raise Refused("expected the key's SHA-256, in hex")
        name = _name(name)
        with self.lock:
            stored = self._read()
            if any(w["key"] == key_digest for w in stored["watches"]):
                return {"paired": True}
            if isinstance(adb_pass, str):
                held = next(
                    (
                        p
                        for p in stored["passes"]
                        if hmac.compare_digest(p["digest"], digest(adb_pass))
                    ),
                    None,
                )
                if held is None:
                    raise Refused("that pass is used or expired; make another in the console")
                stored["passes"].remove(held)
                self._pair(stored, name, key_digest, address)
                self._write(stored)
                return {"paired": True}
            if stored.get("open_until", 0) <= self.clock():
                raise Closed("pairing isn't open: open it in the console, under Settings → Watches")
            mine = next((p for p in stored["pending"] if p["key"] == key_digest), None)
            if mine is None:
                if len(stored["pending"]) >= MAX_PENDING:
                    raise Closed("too many watches are waiting to pair; close and reopen pairing")
                # pairing is open to anyone: one address can't take every place
                if sum(p["address"] == address for p in stored["pending"]) >= PER_ADDRESS:
                    raise Closed("too many watches from here are waiting to pair")
                taken = {p["code"] for p in stored["pending"]}
                code = next(
                    c
                    for c in iter(lambda: f"{secrets.randbelow(10**6):06d}", None)
                    if c not in taken
                )
                mine = {
                    "code": code,
                    "name": name,
                    "key": key_digest,
                    "address": address,
                    "asked_at": self.clock(),
                    "until": stored["open_until"],
                }
                stored["pending"].append(mine)
                self._write(stored)
            return {"code": mine["code"], "until": mine["until"]}

    def approve(self, code: object) -> dict:
        """The user's yes to the request showing `code`: that watch is paired."""
        if not isinstance(code, str) or not re.fullmatch(r"\d{6}", code.replace(" ", "")):
            raise Refused("expected the 6-digit code the watch shows")
        code = code.replace(" ", "")
        with self.lock:
            stored = self._read()
            found = next(
                (p for p in stored["pending"] if hmac.compare_digest(p["code"], code)), None
            )
            if found is None:
                raise Refused("no watch is waiting with that code")
            stored["pending"].remove(found)
            watch = self._pair(stored, found["name"], found["key"], found["address"])
            self._write(stored)
            return {k: watch[k] for k in ("id", "name")}

    def _pair(self, stored: dict, name: str, key_digest: str, address: str) -> dict:
        watch = {
            "id": f"watch-{secrets.token_hex(4)}",
            "name": name,
            "key": key_digest,
            "paired_at": self.clock(),
            "last_seen": self.clock(),
            "address": address,
            "push": None,
        }
        stored["watches"].append(watch)
        # the watch it was opened for is in: no one else asks in its wake
        # (another needs pairing opened again on the console)
        stored["open_until"] = 0
        return watch

    def pending(self, key: str) -> bool:
        """Whether the watch with this key is waiting for its code to be typed."""
        given = digest(key)
        return any(hmac.compare_digest(p["key"], given) for p in self._read()["pending"])


# what an app older than Web Push registered: a Firebase token, never kept
OUTDATED = "update"


def _push_state(registration: object, allowed=None) -> str | None:
    if isinstance(registration, dict):
        return "on" if allowed is None or allowed(registration) else "blocked"
    # a Firebase token (kept by an older server) or OUTDATED
    return "update" if isinstance(registration, str) else None


def _name(name: object) -> str:
    if not isinstance(name, str) or not name.strip():
        return "Watch"
    return "".join(c for c in name.strip() if c.isprintable())[:MAX_NAME] or "Watch"
