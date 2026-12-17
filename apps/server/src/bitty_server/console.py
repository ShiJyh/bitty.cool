"""Bitty's console: web pages for what's easier on a big screen than on a
wrist (voices, commands, listening, the days, the watches and their
settings), served by this server under /console/ with its own API under
/v1/console/.

It's on the internet, so it has a login: one password, kept only as a scrypt
hash in a file (`bitty-server password` sets it). A login gives a session
cookie (HttpOnly, Secure, SameSite=Strict, 30 days); changes also need the
X-Bitty-Console header, which a form on another site can't send. Failed
logins are limited per address (per /64 for IPv6, which one host holds
whole); no overall cap, so no one can lock the user out. The hashing runs
off the event loop, HASHING at a time, so guesses never hold up the watch.
"""

import asyncio
import hashlib
import hmac
import ipaddress
import json
import secrets
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from aiohttp import web
from psycopg_pool import ConnectionPool

from bitty_server.db import LINES, MEDIA, SPEAKER
from bitty_server.files import write_private

COOKIE = "bitty_console"
SESSION_SECONDS = 30 * 24 * 3600
HEADER = "X-Bitty-Console"
WINDOW = 15 * 60
PER_ADDRESS = 5  # failed logins from one address in WINDOW
HASHING = 2  # passwords hashed at once (each takes 32 MB and tens of ms)
BATTERY_HOURS = 48
# the last of battery.log read: two days of pieces, many times over
BATTERY_TAIL = 256 * 1024
# the console's pages, as apps/console builds them (`npm run build`), in this
# checkout of the repository
BUILT = Path(__file__).parents[3] / "console" / "build"
# the same console built for Hermes's dashboard, under the bitty plugin's path there
BUILT_FOR_HERMES = BUILT.parent / "build-hermes"


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    n, r, p = 2**15, 8, 1
    digest = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=64 * 1024 * 1024)
    return f"scrypt${n}${r}${p}${salt.hex()}${digest.hex()}"


def _matches(password: str, stored: str) -> bool:
    try:
        kind, n, r, p, salt, digest = stored.strip().split("$")
        if kind != "scrypt":
            return False
        given = hashlib.scrypt(
            password.encode(),
            salt=bytes.fromhex(salt),
            n=int(n),
            r=int(r),
            p=int(p),
            maxmem=64 * 1024 * 1024,
        )
        return hmac.compare_digest(given.hex(), digest)
    except (ValueError, TypeError):
        return False


class TooMany(Exception):
    """Too many failed logins for now."""


class Sessions:
    """The console's sessions, by their token's digest, with when each ends;
    kept in `store` (0600) when given, so a restart logs no one out, and a
    new password logs everyone out: each session belongs to the password it
    was made under. The token itself is only ever in the cookie."""

    def __init__(
        self,
        password_file: Path | None,
        proxies: list[str] = (),
        header: str = "X-Forwarded-For",
        store: Path | None = None,
    ):
        self.password_file = password_file
        # the reverse proxies in front of this server: only they may say
        # who's behind them, in `header`
        self.proxies = [ipaddress.ip_network(p) for p in proxies]
        self.header = header
        self.store = store
        # the password the sessions in `tokens` were made under (a digest of
        # its hash): when the file says another, they're all dropped before
        # one is accepted or kept ([_rotated])
        self.made_under = ""
        # the password file as last read: ((st_ino, st_mtime_ns, st_ctime_ns,
        # st_size), the digest of its bytes). Any of the four changing reads
        # it again: a new inode (set_password writes a new file and renames
        # it over), a write (mtime), a chmod, chown or rename (ctime), or
        # another length
        self._seen: tuple[tuple[int, int, int, int], str] | None = None
        self.tokens: dict[str, float] = self._load()
        self.failures: dict[str, list[float]] = {}
        self._hashing = asyncio.Semaphore(HASHING)

    def _password(self) -> str:
        """The password now (a digest of its hash), read again only when the
        file changed: this runs for each of the console's requests."""
        try:
            found = self.password_file.stat() if self.password_file else None
        except OSError:
            found = None
        if found is None:
            return ""
        seen = (found.st_ino, found.st_mtime_ns, found.st_ctime_ns, found.st_size)
        if self._seen is None or self._seen[0] != seen:
            self._seen = (seen, hashlib.sha256(self.password_file.read_bytes()).hexdigest())
        return self._seen[1]

    def _load(self) -> dict[str, float]:
        self.made_under = self._password()
        try:
            kept = json.loads(self.store.read_text()) if self.store else {}
            if kept.get("password") != self.made_under:
                return {}
            now = time.time()
            return {d: float(t) for d, t in kept.get("sessions", {}).items() if float(t) > now}
        except (OSError, ValueError, TypeError, AttributeError):
            return {}

    def _rotated(self) -> None:
        """A new password (`bitty-server password` while the server runs)
        logs everyone out: the sessions made under the last one are dropped,
        here and in the store, rather than carried over to the new one."""
        now = self._password()
        if now != self.made_under:
            self.tokens = {}
            self.made_under = now
            self._keep()

    def _keep(self) -> None:
        if self.store is None:
            return
        now = time.time()
        self.tokens = {d: until for d, until in self.tokens.items() if until > now}
        sessions = {"password": self.made_under, "sessions": self.tokens}
        write_private(self.store, json.dumps(sessions) + "\n")

    @property
    def set_up(self) -> bool:
        return bool(self.password_file and self.password_file.exists())

    async def login(self, address: str, password: str) -> str | None:
        """A new session's token, or None for a wrong password. TooMany when
        this address has failed too often lately."""
        now = time.monotonic()
        recent = {a: [t for t in ts if now - t < WINDOW] for a, ts in self.failures.items()}
        self.failures = {a: ts for a, ts in recent.items() if ts}
        who = _network(address)
        if len(self.failures.get(who, [])) >= PER_ADDRESS:
            raise TooMany()
        # counted before the hash, so guesses sent at once count as many
        self.failures.setdefault(who, []).append(now)
        try:
            stored = self.password_file.read_bytes() if self.password_file else None
        except OSError:
            stored = None
        if stored is None:
            return None
        async with self._hashing:
            right = await asyncio.to_thread(_matches, password, stored.decode(errors="replace"))
        if not right:
            return None
        self.failures.pop(who, None)
        self._rotated()
        # checked against the hash read above: one changed meanwhile (a new
        # password set while this one was hashed) gives no session under it
        if hashlib.sha256(stored).hexdigest() != self.made_under:
            return None
        self.tokens = {d: until for d, until in self.tokens.items() if until > time.time()}
        token = secrets.token_urlsafe(32)
        self.tokens[_digest(token)] = time.time() + SESSION_SECONDS
        self._keep()
        return token

    def valid(self, token: str | None) -> bool:
        if not token:
            return False
        self._rotated()
        expires = self.tokens.get(_digest(token))
        return expires is not None and expires >= time.time()

    def logout(self, token: str | None) -> None:
        self._rotated()
        if token and self.tokens.pop(_digest(token), None) is not None:
            self._keep()


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _network(address: str) -> str:
    """Whose failures an address counts with: its own (IPv4), or its /64's
    (IPv6), since one host is given a whole /64 to pick addresses from."""
    try:
        found = ipaddress.ip_address(address)
    except ValueError:
        return address
    if found.version == 4:
        return str(found)
    if found.ipv4_mapped is not None:
        return str(found.ipv4_mapped)
    return str(ipaddress.ip_network(f"{found}/64", strict=False))


def address(request: web.Request, sessions: Sessions) -> str:
    """Who's asking: as a trusted proxy says (the last address in its header,
    the one it added itself), or the connection itself for anyone else (no
    other client can pick its own address)."""
    remote = request.remote or "?"
    try:
        behind_proxy = any(ipaddress.ip_address(remote) in proxy for proxy in sessions.proxies)
    except ValueError:
        behind_proxy = False
    if not behind_proxy:
        return remote
    forwarded = request.headers.get(sessions.header, "").split(",")[-1]
    try:
        return str(ipaddress.ip_address(forwarded.strip()))
    except ValueError:
        return remote


def signed_in(request: web.Request, sessions: Sessions, dashboard: str) -> bool:
    """A console session (or Hermes's dashboard, which shows the console in a
    tab of its own: see `is_dashboard`), and for a change, the console's own
    header."""
    if not sessions.valid(request.cookies.get(COOKIE)) and not is_dashboard(request, dashboard):
        return False
    return request.method in ("GET", "HEAD") or request.headers.get(HEADER) == "1"


def is_dashboard(request: web.Request, dashboard: str) -> bool:
    """Hermes's dashboard, with its token: the bitty plugin's proxy there,
    behind the dashboard's own login, signs in for whoever it let in. The
    token is the dashboard's, never the connector's (the model's)."""
    given = request.headers.get("Authorization", "")
    if not given.startswith("Bearer "):
        return False
    return len(dashboard) >= 32 and hmac.compare_digest(
        given.encode(), f"Bearer {dashboard}".encode()
    )


# -- the day's listening: what's kept here, and Bitty's database ----------------


def battery_lines(log: Path) -> list[str]:
    """The last lines of battery.log (BATTERY_TAIL of it), whole ones only:
    it grows by a line a piece until the night trims it."""
    try:
        with log.open("rb") as file:
            size = file.seek(0, 2)
            file.seek(max(0, size - BATTERY_TAIL))
            tail = file.read().decode(errors="replace")
    except FileNotFoundError:
        return []
    lines = tail.splitlines()
    return lines[1:] if size > BATTERY_TAIL else lines


def listening(ambient: Path, keep_days: int, days: int) -> dict:
    """What's waiting for the night, the battery's last hours (both kept
    here), and how many days of transcripts the database holds (`days`)."""
    incoming = list((ambient / "incoming").glob("*/" + "[0-9]" * 13 + ".ogg"))
    battery = []
    since = datetime.now().astimezone() - timedelta(hours=BATTERY_HOURS)
    for line in battery_lines(ambient / "battery.log"):
        parts = line.split()
        if len(parts) < 3:
            continue
        try:
            at = datetime.fromisoformat(parts[0])
        except ValueError:
            continue
        if at >= since:
            battery.append(
                {"at": parts[0], "percent": int(parts[2]), "charging": "charging" in parts[3:]}
            )
    return {
        "waiting": len(incoming),
        "waiting_bytes": sum(p.stat().st_size for p in incoming),
        "last_piece": battery[-1] if battery else None,
        "battery": battery,
        "days": days,
        "keep_days": keep_days,
    }


def day_list(db: ConnectionPool) -> list[dict]:
    """Each day transcribed, newest first: how much people said, how much was
    background, who spoke most, whether Bitty wrote a note."""
    # the lines read once, counted by day, speaker and whether background
    with db.connection() as conn:
        counted = conn.execute(
            f"select l.day, {SPEAKER}, {MEDIA}, count(*) from {LINES} group by 1, 2, 3"
        ).fetchall()
        noted = {row[0] for row in conn.execute("select day from day_notes")}
    days: dict[date, dict] = {}
    for day, who, media, n in counted:
        found = days.setdefault(day, {"said": 0, "background": 0, "speakers": {}})
        if media:
            found["background"] += n
        else:
            found["said"] += n
            found["speakers"][who] = found["speakers"].get(who, 0) + n
    return [
        {
            "day": day.isoformat(),
            "utterances": found["said"],
            "background": found["background"],
            "speakers": sorted(found["speakers"], key=lambda who: (-found["speakers"][who], who)),
            "note": day in noted,
        }
        for day, found in sorted(days.items(), reverse=True)
    ]


def with_recordings(days: list[dict], audio: dict[date, dict]) -> list[dict]:
    """The days transcribed, and those with recordings only (not
    transcribed yet), newest first, each with how many recordings it has
    and how many of them are transcribed (recordings.days)."""
    none = {"recordings": 0, "transcribed": 0}
    listed = {day["day"]: day | audio.get(date.fromisoformat(day["day"]), none) for day in days}
    for day, counts in audio.items():
        listed.setdefault(
            day.isoformat(),
            {
                "day": day.isoformat(),
                "utterances": 0,
                "background": 0,
                "speakers": [],
                "note": False,
            }
            | counts,
        )
    return sorted(listed.values(), key=lambda day: day["day"], reverse=True)


def day(db: ConnectionPool, which: str) -> dict | None:
    """A day's lines, in order, as they're called now, and Bitty's note on it."""
    try:
        when = date.fromisoformat(which)
    except ValueError:
        return None
    with db.connection() as conn:
        rows = conn.execute(
            f"""select l.start_at, l.end_at, {SPEAKER}, l.text, {MEDIA}, l.piece from {LINES}
                where l.day = %s order by l.start_at, l.id""",
            (when,),
        ).fetchall()
        note = conn.execute("select text from day_notes where day = %s", (when,)).fetchone()
    if not rows:
        return None
    return {
        "day": which,
        "said": [
            {
                "start": a.isoformat(),
                "end": b.isoformat(),
                "speaker": who,
                "text": text,
                "piece": piece,
            }
            | ({"media": True} if media else {})
            for a, b, who, text, media, piece in rows
        ],
        "note": note[0] if note else None,
    }


def built_file(built: Path, name: str) -> Path | None:
    """One of the built console's own files, never anything beside them."""
    root = built.resolve()
    path = (root / name).resolve()
    return path if path.is_relative_to(root) and path.is_file() else None


def set_password(path: Path, password: str) -> None:
    """Keeps only the password's hash, in `path`."""
    if len(password) < 12:
        raise ValueError("use at least 12 characters")
    write_private(path, hash_password(password) + "\n")
