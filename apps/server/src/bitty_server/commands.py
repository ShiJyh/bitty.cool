"""Things Bitty does at once, without asking a model. The watch fetches the
phrases ([Commands.listed]) and, when the user says one of them, runs its
command here instead of waiting on Hermes.

Two kinds. Machines, from the deployment's JSON file (BITTY_MACHINES_FILE):
`{"machines": [{"name": "desktop", "address": "192.0.2.5", "mac":
"00:00:5e:00:53:01", "aliases": ["the big pc"]}]}`, each one woken ("wake
desktop", Wake-on-LAN, so this server must be on that network) and asked
after ("is desktop up"); one without a MAC is only asked after. And
commands Bitty proposed: a shell command for something the user keeps
asking, with the phrases for it. A proposal does nothing until the user
approves it on the watch or the console; then it runs where Hermes runs, by
Hermes's plugin, which collects it here ([Runner]), and what it prints is
what Bitty says. One turned down is kept, so the same command isn't proposed
again.
"""

import asyncio
import json
import logging
import re
import secrets
import socket
import time
from dataclasses import dataclass, field
from pathlib import Path

from bitty_server.files import write_private

log = logging.getLogger("bitty-server.commands")

PING_SECONDS = 1
RUN_SECONDS = 30
MAX_REPLY = 500
MAX_OUTPUT = 4096  # bytes kept of what a command prints; the rest is read and dropped
MAX_PHRASES = 10
MAX_COMMAND = 2000
# a plugin that asked for work this recently is there to run a command
CONNECTED_SECONDS = 60
STATES = {"proposed", "approved", "declined"}


@dataclass(frozen=True)
class Machine:
    name: str
    address: str
    mac: str | None = None
    aliases: tuple[str, ...] = field(default_factory=tuple)
    # where its magic packet goes: the network's broadcast address, when
    # the limited one doesn't reach it (another subnet, a VLAN)
    broadcast: str = "255.255.255.255"

    @property
    def called(self) -> tuple[str, ...]:
        return (self.name, *self.aliases)


# What the user says; {m} is the machine as they call it.
WAKE = (
    "wake {m}",
    "wake up {m}",
    "wake {m} up",
    "turn on {m}",
    "switch on {m}",
    "start {m}",
)
STATUS = (
    "is {m} up",
    "is {m} on",
    "is {m} awake",
    "is {m} online",
    "{m} status",
)


class Refused(ValueError):
    """A proposal that can't be taken, and why."""


class Unreadable(RuntimeError):
    """The store of Bitty's commands is damaged: hers are off until it's fixed."""


def load(path: Path | None) -> list[Machine]:
    """The machines in `path`; none without one."""
    if path is None:
        return []
    entries = json.loads(path.read_text())["machines"]
    return [
        Machine(
            e["name"],
            e["address"],
            e.get("mac"),
            tuple(e.get("aliases", ())),
            e.get("broadcast", "255.255.255.255"),
        )
        for e in entries
    ]


def said(text: str) -> str:
    """A phrase as compared, here and on the watch (Commands.said): lower
    case, letters and digits only, no spaces (speech recognition writes "PC
    2" for pc2), without "Bitty" before it or "please"."""
    phrase = re.sub(r"[\W_]+", "", text.lower())
    for before in ("heybitty", "okbitty", "bitty", "please"):
        phrase = phrase.removeprefix(before)
    return phrase.removesuffix("please")


class Commands:
    """The machines' commands and Bitty's, the proposed ones kept in `store`."""

    def __init__(self, machines: list[Machine], store: Path, runner: "Runner | None" = None):
        self.machines = machines
        self.store = store
        self.runner = runner or Runner()

    def listed(self) -> dict:
        """What the watch runs (each command's id and phrases) and what Bitty
        has proposed, for the user to approve."""
        try:
            custom = self._custom()
        except Unreadable:
            custom = []  # the machines' commands still work
        return {
            "commands": self._machine_commands()
            + [
                {"id": c["id"], "phrases": [said(p) for p in c["phrases"]], "enabled": True}
                | _shown(c)
                for c in custom
                if c["state"] == "approved" and c.get("enabled", True)
            ],
            # switched off: shown, never run
            "disabled": [
                {"id": c["id"], "enabled": False} | _shown(c)
                for c in custom
                if c["state"] == "approved" and not c.get("enabled", True)
            ],
            "proposals": [{"id": c["id"]} | _shown(c) for c in custom if c["state"] == "proposed"],
        }

    def propose(self, phrases: object, command: object, description: object) -> dict:
        """Keeps Bitty's proposal for the user to approve; Refused when it's not
        one that can be taken."""
        _check(phrases, command, description)
        custom = self._custom()
        if any(c["command"] == command for c in custom if c["state"] == "declined"):
            raise Refused("the user turned this command down")
        self._check_free(phrases, custom)
        proposal = {
            # its own, never reused: an approval is for the proposal the user saw
            "id": f"custom {secrets.token_hex(8)}",
            "phrases": phrases,
            "command": command,
            "description": description.strip(),
            "state": "proposed",
        }
        self._save(custom + [proposal])
        return proposal

    def enable(self, command: str, on: bool) -> bool:
        """Switches one of Bitty's approved commands on or off."""
        custom = self._custom()
        found = next((c for c in custom if c["id"] == command and c["state"] == "approved"), None)
        if found is None:
            return False
        found["enabled"] = on
        self._save(custom)
        return True

    def update(self, command: str, changes: dict) -> bool:
        """The user's edit of one of Bitty's commands, proposed or approved:
        `phrases`, `command` and `description`, any of them."""
        custom = self._custom()
        found = next((c for c in custom if c["id"] == command and c["state"] != "declined"), None)
        if found is None:
            return False
        edited = {k: changes.get(k, found[k]) for k in ("phrases", "command", "description")}
        _check(edited["phrases"], edited["command"], edited["description"])
        self._check_free(edited["phrases"], [c for c in custom if c is not found])
        found.update(edited, description=edited["description"].strip())
        self._save(custom)
        return True

    def _check_free(self, phrases: list[str], custom: list[dict]) -> None:
        taken = {p for c in self._machine_commands() for p in c["phrases"]}
        taken |= {said(p) for c in custom if c["state"] != "declined" for p in c["phrases"]}
        clash = [p for p in phrases if said(p) in taken]
        if clash:
            raise Refused(f"already a command: {', '.join(clash)}")

    def approve(self, command: str) -> bool:
        """The user's yes to a proposal; False when there's no such proposal."""
        return self._move(command, "proposed", "approved")

    def remove(self, command: str) -> bool:
        """The user's no to a proposal (kept, so it isn't proposed again), or an
        approved command dropped."""
        return self._move(command, "proposed", "declined") or self._move(
            command, "approved", "declined"
        )

    def _move(self, command: str, was: str, now: str) -> bool:
        custom = self._custom()
        found = next((c for c in custom if c["id"] == command and c["state"] == was), None)
        if found is None:
            return False
        found["state"] = now
        self._save(custom)
        return True

    async def run(self, command: str) -> str | None:
        """Runs `command` (an id from [listed]) and says what came of it; None
        for a command there isn't, or one not approved."""
        if command.startswith("custom "):
            try:
                custom = self._custom()
            except Unreadable:
                return None
            found = next(
                (
                    c
                    for c in custom
                    if c["id"] == command and c["state"] == "approved" and c.get("enabled", True)
                ),
                None,
            )
            return None if found is None else await self.runner.run(found["command"])
        kind, _, name = command.partition(" ")
        machine = next((m for m in self.machines if m.name == name), None)
        if machine is None:
            return None
        if kind == "wake" and machine.mac:
            wake(machine.mac, machine.broadcast)
            return f"Waking {machine.name}."
        if kind == "status":
            return (
                f"{machine.name} is up."
                if await up(machine.address)
                else f"{machine.name} isn't answering."
            )
        return None

    def _machine_commands(self) -> list[dict]:
        commands = []
        for machine in self.machines:
            kinds = [("status", STATUS)] + ([("wake", WAKE)] if machine.mac else [])
            for kind, templates in kinds:
                phrases = sorted({said(t.format(m=c)) for t in templates for c in machine.called})
                commands.append({"id": f"{kind} {machine.name}", "phrases": phrases})
        return commands

    def _custom(self) -> list[dict]:
        """Bitty's commands; Unreadable when the store is damaged, which is
        left as it is to be fixed by hand."""
        if not self.store.exists():
            return []
        try:
            custom = json.loads(self.store.read_text())["commands"]
            if isinstance(custom, list) and all(_valid(c) for c in custom):
                return custom
        except (ValueError, KeyError, TypeError):
            pass
        log.error("%s is damaged; Bitty's commands are off until it's fixed", self.store)
        raise Unreadable(f"{self.store} is damaged")

    def _save(self, custom: list[dict]) -> None:
        write_private(self.store, json.dumps({"commands": custom}, indent=2) + "\n")


def _check(phrases: object, command: object, description: object) -> None:
    if not isinstance(phrases, list) or not 1 <= len(phrases) <= MAX_PHRASES:
        raise Refused(f"expected 1 to {MAX_PHRASES} phrases")
    if not all(isinstance(p, str) and said(p) and len(p) <= 100 for p in phrases):
        raise Refused("each phrase is words, at most 100 characters")
    if len({said(p) for p in phrases}) != len(phrases):
        raise Refused("the same phrase twice")
    if not isinstance(command, str) or not command.strip() or len(command) > MAX_COMMAND:
        raise Refused(f"expected a command of at most {MAX_COMMAND} characters")
    if not isinstance(description, str) or not description.strip() or len(description) > 200:
        raise Refused("expected a description of at most 200 characters")


def _valid(command: object) -> bool:
    return (
        isinstance(command, dict)
        and isinstance(command.get("id"), str)
        and command["id"].startswith("custom ")
        and isinstance(command.get("phrases"), list)
        and all(isinstance(p, str) for p in command["phrases"])
        and isinstance(command.get("command"), str)
        and isinstance(command.get("description"), str)
        and command.get("state") in STATES
        and isinstance(command.get("enabled", True), bool)
    )


def _shown(command: dict) -> dict:
    """What the watch shows of one of Bitty's commands, in Settings."""
    return {
        "said_as": command["phrases"],
        "command": command["command"],
        "description": command["description"],
    }


def wake(mac: str, broadcast: str = "255.255.255.255") -> None:
    """Sends a Wake-on-LAN magic packet to the home network."""
    packet = b"\xff" * 6 + bytes.fromhex(re.sub(r"[^0-9a-fA-F]", "", mac)) * 16
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.sendto(packet, (broadcast, 9))


async def up(address: str) -> bool:
    """Whether `address` answers a ping within a second."""
    ping = await asyncio.create_subprocess_exec(
        "ping",
        "-c",
        "1",
        "-W",
        str(PING_SECONDS),
        address,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    return await ping.wait() == 0


class Runner:
    """Approved commands on their way to Hermes's plugin, which asks for the
    next (`next`, a long poll), runs it where Hermes runs, stopped after
    RUN_SECONDS, and gives back what came of it (`done`)."""

    def __init__(self):
        self.queue: asyncio.Queue[dict] = asyncio.Queue()
        self.waiting: dict[str, asyncio.Future] = {}
        self.polling = 0
        self.last_poll = float("-inf")

    @property
    def connected(self) -> bool:
        return self.polling > 0 or time.monotonic() - self.last_poll < CONNECTED_SECONDS

    async def run(self, command: str) -> str:
        """What to say of running `command`: what it printed, or why it didn't."""
        if not self.connected:
            return "Hermes's plugin isn't connected, so I can't run that now."
        job = {"id": secrets.token_hex(8), "command": command, "seconds": RUN_SECONDS}
        done = self.waiting[job["id"]] = asyncio.get_running_loop().create_future()
        await self.queue.put(job)
        try:
            result = await asyncio.wait_for(done, RUN_SECONDS + 15)
        except TimeoutError:
            return "I lost track of it, so I can't say whether it finished."
        finally:
            self.waiting.pop(job["id"], None)
        return said_of(result)

    async def next(self, wait: float) -> dict | None:
        """The next command to run, waiting up to `wait` seconds for one."""
        self.polling += 1
        try:
            while True:
                job = await asyncio.wait_for(self.queue.get(), wait)
                # one whose watch stopped waiting isn't run
                if job["id"] in self.waiting:
                    return job
        except TimeoutError:
            return None
        finally:
            self.polling -= 1
            self.last_poll = time.monotonic()

    def done(self, job: str, result: dict) -> bool:
        waiting = self.waiting.get(job)
        if waiting is None or waiting.done():
            return False
        waiting.set_result(result)
        return True


def said_of(result: dict) -> str:
    """What Bitty says of a command's `{"exit", "out", "err", "timed_out"}`."""
    if result.get("timed_out"):
        return f"That took longer than {RUN_SECONDS} seconds, so I stopped it."
    out, err = str(result.get("out", ""))[:MAX_OUTPUT], str(result.get("err", ""))[:MAX_OUTPUT]
    if result.get("exit") != 0:
        why = err.strip().splitlines()
        reason = why[-1] if why else f"exit {result.get('exit')}"
        return f"That didn't work: {reason}"[:MAX_REPLY]
    return out.strip()[:MAX_REPLY] or "Done."
