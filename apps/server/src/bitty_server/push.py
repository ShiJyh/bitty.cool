"""Messages from Bitty to the watches, by standard Web Push.

Each watch gives the endpoint its push service reaches it at, and the keys
to seal messages for it (`register`). This server signs each push with its
own VAPID key (RFC 8292), made at first start and used for nothing else, and
seals what it says for that watch alone (RFC 8291): the push service (on a
watch with Google Play services, Google's) sees the endpoint, when, how big
in steps of 256 bytes and how urgent, never what's said. Nothing to set up:
no project, account or relay.

Only the hosts in BITTY_PUSH_HOSTS are posted to, and redirects are never
followed, so a watch's key can't make this server post into the home network.
"""

import asyncio
import base64
import json
import logging
import math
import os
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import aiohttp
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from py_vapid import Vapid02

from bitty_server.files import write_private
from bitty_server.live import LiveFeed
from bitty_server.watches import Watches

log = logging.getLogger("bitty-server.push")

DEFAULT_HOSTS = ["fcm.googleapis.com"]
# what the watch is told, sealed: Google's Web Push takes 4,096 bytes of body,
# and the seal adds 103 (RFC 8291's 86-byte header, the delimiter, the tag),
# so up to 3,993 would do for Web Push alone. 2,900 is kept from when the
# design had room for a relay that wraps the sealed body in base64 in a
# 4,096-byte FCM data message (2,900 + 103 is 4,004 in base64). There is no
# relay now, but how FCM hands a Web Push body to an Android app hasn't been
# measured: raise it only once a push that size reaches a real watch.
MAX_PLAIN = 2900
# sealed sizes are steps of this, so the size says little of what's said
PAD_TO = 256
# a message's text, at most, in UTF-8 bytes: the rest of MAX_PLAIN is its title
# (100 characters at most) and the fields around it
MAX_TEXT = 2400
RECORD_SIZE = 4096
# who sends: RFC 8292 asks for a contact; the project's, never a deployment's
SUBJECT = "https://bitty.cool"
TOKEN_HOURS = 12
# a refused push is tried again at most this many times, waiting at most this
# long each time (the service's Retry-After, else a few seconds)
RETRIES = 2
MAX_WAIT = 20

MESSAGE_TTL = 86400  # a message still matters tomorrow
ITEM_TTL = 3600  # a new OpenChamber item: the list is fetched again when Bitty opens
NUDGE_TTL = 600  # settings changed, items cleared: Bitty asks again when opened anyway


class NotSetUp(Exception):
    """No watch has registered for messages."""


class TooLong(ValueError):
    """What's said doesn't fit in a push."""


class Refused(ValueError):
    """A registration this server won't post to."""


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64url(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class Key:
    """This server's VAPID key (P-256): made at first start in the state
    folder, written private from the start. A new key (the file deleted)
    means every watch registers again, as a reset server does."""

    def __init__(self, path: Path):
        if not path.exists():
            made = ec.generate_private_key(ec.SECP256R1())
            pem = made.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
            write_private(path, pem.decode())
            log.info("made a key to sign pushes with")
        loaded = serialization.load_pem_private_key(path.read_bytes(), password=None)
        if not isinstance(loaded, ec.EllipticCurvePrivateKey) or loaded.curve.name != "secp256r1":
            raise ValueError(f"{path} isn't a P-256 key: delete it, and a new one is made")
        self._vapid = Vapid02(loaded)
        self.public = b64url(
            loaded.public_key().public_bytes(
                serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
            )
        )

    def authorization(self, endpoint: str, now: float) -> str:
        """The Authorization header for a push to `endpoint` (RFC 8292)."""
        parts = urlsplit(endpoint)
        claims = {
            "aud": f"{parts.scheme}://{parts.netloc}",
            "exp": int(now) + TOKEN_HOURS * 3600,
            "sub": SUBJECT,
        }
        return self._vapid.sign(claims)["Authorization"]


def seal(
    plain: bytes,
    p256dh: bytes,
    auth: bytes,
    *,
    pad_to: int = PAD_TO,
    salt: bytes | None = None,
    sender: ec.EllipticCurvePrivateKey | None = None,
) -> bytes:
    """`plain` sealed for one watch (RFC 8291, aes128gcm, one record),
    padded to a step of `pad_to` bytes but never past MAX_PLAIN. Written here,
    not taken from http_ece, because that one can't pad an aes128gcm record."""
    if len(plain) > MAX_PLAIN:
        raise TooLong(f"{len(plain)} bytes, of {MAX_PLAIN} at most")
    sender = sender or ec.generate_private_key(ec.SECP256R1())
    salt = salt or os.urandom(16)
    watch = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), p256dh)
    ours = sender.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    shared = sender.exchange(ec.ECDH(), watch)
    ikm = _hkdf(auth, shared, b"WebPush: info\x00" + p256dh + ours, 32)
    key = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    padded = min(math.ceil(len(plain) / pad_to) * pad_to, MAX_PLAIN) if pad_to > 1 else len(plain)
    record = plain + b"\x02" + bytes(padded - len(plain))
    header = salt + RECORD_SIZE.to_bytes(4, "big") + bytes([len(ours)]) + ours
    return header + AESGCM(key).encrypt(nonce, record, None)


def _hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    return HKDF(hashes.SHA256(), length, salt, info).derive(ikm)


def allowed_hosts(hosts: list[str]) -> set[str]:
    return {h.strip().lower() for h in hosts if h.strip()} or set(DEFAULT_HOSTS)


def on_allowed_host(sub: dict, hosts: set[str]) -> bool:
    """Whether a kept registration's endpoint is on a host pushes go to now
    (BITTY_PUSH_HOSTS as it is, not as it was when the watch registered)."""
    endpoint = sub.get("endpoint")
    return isinstance(endpoint, str) and _host(endpoint) in hosts


def subscription(given: object, hosts: set[str]) -> dict:
    """A watch's registration (`{"endpoint", "keys": {"p256dh", "auth"}}`),
    checked: an https endpoint on an allowed host, a point on P-256 and a
    16-byte secret. Raises Refused."""
    if not isinstance(given, dict) or not isinstance(given.get("keys"), dict):
        raise Refused("expected endpoint and keys")
    endpoint, keys = given.get("endpoint"), given["keys"]
    if not isinstance(endpoint, str) or len(endpoint) > 2048:
        raise Refused("expected endpoint, an https address")
    parts = urlsplit(endpoint)
    # no host: none at all, or a port that isn't one
    host = _host(endpoint)
    if parts.scheme != "https" or host is None or parts.username or parts.password:
        raise Refused("expected endpoint, an https address")
    if host not in hosts:
        raise Refused(f"{host} isn't a push service this server sends to (BITTY_PUSH_HOSTS)")
    try:
        p256dh, auth = unb64url(keys["p256dh"]), unb64url(keys["auth"])
        if len(p256dh) != 65:
            raise ValueError
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), p256dh)
    except (KeyError, TypeError, ValueError):
        raise Refused("expected keys.p256dh, a P-256 point (base64url, 65 bytes)") from None
    if len(auth) != 16:
        raise Refused("expected keys.auth, 16 bytes (base64url)")
    return {"endpoint": endpoint, "p256dh": b64url(p256dh), "auth": b64url(auth)}


def _host(endpoint: str) -> str | None:
    """An endpoint's host as BITTY_PUSH_HOSTS names it (with its port unless
    443), or None when it has none."""
    parts = urlsplit(endpoint)
    try:
        port = parts.port
    except ValueError:
        return None
    if not parts.hostname:
        return None
    return parts.hostname.lower() if port in (None, 443) else f"{parts.hostname.lower()}:{port}"


def said(kind: str, ttl: int, now: float, fields: dict, fit: str | None = None) -> bytes:
    """What a push says, before it's sealed: UTF-8 JSON with a message id (the
    watch drops one it has seen) and when it stops mattering. `fit` names a
    field cut down until it all fits; without one, too long raises TooLong."""
    body = {"msg": secrets.token_hex(8), "exp": int(now) + ttl, "kind": kind} | fields
    encoded = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()
    while fit is not None and len(encoded) > MAX_PLAIN and body[fit]:
        over = len(encoded) - MAX_PLAIN
        cut = body[fit].encode()[: max(len(body[fit].encode()) - over, 0)]
        body[fit] = cut.decode(errors="ignore")
        encoded = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()
    if len(encoded) > MAX_PLAIN:
        raise TooLong(f"{len(encoded)} bytes as sent, of {MAX_PLAIN} at most")
    return encoded


@dataclass(frozen=True)
class Outgoing:
    """One push: what's said, and how the push service treats it."""

    plain: bytes
    ttl: int
    urgent: bool
    topic: str | None = None


class Push:
    def __init__(self, key: Key | None, watches: Watches, hosts: list[str] | None = None, *, poll_seconds: int = 120, poll_seconds_file: Path | None = None, state_path: Path | None = None):
        self.key = key
        self._watches = watches
        self.hosts = allowed_hosts(hosts or [])
        self.clock = time.time
        self.live = LiveFeed(poll_seconds=poll_seconds, poll_seconds_file=poll_seconds_file, state_path=state_path)
        # seconds before a retry the service didn't time, times the try
        self.backoff = 2.0

    @property
    def set_up(self) -> bool:
        return self.key is not None

    def message(self, title: str, text: str) -> bytes:
        """A message for the user: in the chat, said aloud when Bitty's on
        screen. Raises TooLong."""
        return said("message", MESSAGE_TTL, self.clock(), {"title": title, "text": text})

    async def send(self, session: aiohttp.ClientSession, title: str, text: str) -> None:
        plain = self.message(title, text)
        await self.send_push(session, Outgoing(plain, MESSAGE_TTL, urgent=True))

    async def send_settings(self, session: aiohttp.ClientSession) -> None:
        """Settings changed elsewhere: the watch fetches them. Collapsed by
        topic, so a run of changes waiting for a watch is one push."""
        plain = said("settings", NUDGE_TTL, self.clock(), {})
        await self.send_push(session, Outgoing(plain, NUDGE_TTL, urgent=False, topic="settings"))

    async def send_chamber(self, session: aiohttp.ClientSession, item: dict | None) -> None:
        """OpenChamber's list changed: an item that's new (`id`, `ref`,
        `title`, `text`) buzzes the watch; None says some went, to clear them."""
        if item is None:
            plain = said("chamber", NUDGE_TTL, self.clock(), {"cleared": True})
            await self.send_push(session, Outgoing(plain, NUDGE_TTL, urgent=False))
            return
        plain = said("chamber", ITEM_TTL, self.clock(), item, fit="text")
        await self.send_push(session, Outgoing(plain, ITEM_TTL, urgent=True))

    async def send_push(self, session: aiohttp.ClientSession, push: Outgoing) -> None:
        """Queue for paired polling watches and send Web Push where registered.

        Success may mean queued, not a device receipt."""
        watches = await asyncio.to_thread(self._watches.listed)
        live = await self.live.publish(push.plain, (watch["id"] for watch in watches))
        if self.key is None:
            if live:
                return
            raise NotSetUp("this server has no key to sign pushes with")
        registered = await asyncio.to_thread(self._watches.push_registrations)
        if not registered:
            if live:
                return
            raise NotSetUp("no watch has registered for messages yet")
        # checked again as BITTY_PUSH_HOSTS is now, not as it was when the
        # watch registered: a host taken off the list is never posted to
        allowed = {w: sub for w, sub in registered.items() if self.allowed(sub)}
        if len(allowed) < len(registered):
            log.warning(
                "%d watches are registered on a push service BITTY_PUSH_HOSTS no longer has",
                len(registered) - len(allowed),
            )
        if not allowed:
            if live:
                return
            raise NotSetUp("no watch is registered on a push service BITTY_PUSH_HOSTS has")
        registered = allowed
        results = await asyncio.gather(
            *(self._send(session, w, sub, push) for w, sub in registered.items()),
            return_exceptions=True,
        )
        failures = [r for r in results if isinstance(r, BaseException)]
        if len(failures) == len(results) and not live:
            raise failures[0]
        if failures:
            log.warning("%d of %d watches weren't reached", len(failures), len(results))

    def allowed(self, sub: dict) -> bool:
        return on_allowed_host(sub, self.hosts)

    async def _send(self, session, watch: str, sub: dict, push: Outgoing) -> None:
        body = seal(push.plain, unb64url(sub["p256dh"]), unb64url(sub["auth"]))
        headers = {
            "TTL": str(push.ttl),
            "Urgency": "high" if push.urgent else "normal",
            "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream",
        }
        if push.topic:
            headers["Topic"] = push.topic
        for attempt in range(RETRIES + 1):
            # signed per try: a retry may come after the token's start
            headers["Authorization"] = self.key.authorization(sub["endpoint"], self.clock())
            # never redirected: only the allowed host is ever posted to
            async with session.post(
                sub["endpoint"], data=body, headers=headers, allow_redirects=False
            ) as response:
                status = response.status
                retry_after = response.headers.get("Retry-After")
            # what the service says is of the registration this was sent to:
            # one the watch made meanwhile is left as it is
            if 200 <= status < 300:
                await asyncio.to_thread(self._watches.push_answered, watch, None, sub)
                return
            if status in (404, 410):
                # the watch unregistered, or the app was reinstalled: it
                # registers again when Bitty opens
                await asyncio.to_thread(self._watches.register_push, watch, None, sub)
                raise NotSetUp(
                    "a watch's registration is gone; it registers again when Bitty opens"
                )
            if (status == 429 or status >= 500) and attempt < RETRIES:
                await asyncio.sleep(_wait(retry_after, self.backoff * (attempt + 1)))
                continue
            if status in (401, 403):
                # the key doesn't match the watch's registration (a reset
                # server): bitty-server doctor shows it
                await asyncio.to_thread(self._watches.push_answered, watch, status, sub)
            log.warning("the push service answered %d for a watch", status)
            raise RuntimeError(f"the push service answered {status}")


def _wait(retry_after: str | None, otherwise: float) -> float:
    """Seconds to wait: the service's Retry-After when it gives seconds (a
    date is taken as no answer), bounded."""
    try:
        wanted = float(retry_after) if retry_after else otherwise
    except ValueError:
        wanted = otherwise
    return min(max(wanted, 0.0), MAX_WAIT)
