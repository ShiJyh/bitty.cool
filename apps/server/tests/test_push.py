"""Web Push: the seal (pinned to RFC 8291's example), the key, what a watch
may register, and how each answer of the push service is taken."""

import json
import stat

import pytest
from aiohttp import web
from conftest import AUTH, connector, pair
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from py_vapid import Vapid02

from bitty_server import app as server
from bitty_server import push
from bitty_server.push import Key, Push, b64url, seal, subscription, unb64url

# RFC 8291, appendix A
PLAIN = unb64url("V2hlbiBJIGdyb3cgdXAsIEkgd2FudCB0byBiZSBhIHdhdGVybWVsb24")
AS_PRIVATE = "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"
UA_PUBLIC = (
    "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
)
UA_PRIVATE = "q1dXpw3UpT5VOmu_cf_v6ih07Aems3njxI-JWgLcM94"
SALT = "DGv6ra1nlYgDCS1FRnbzlw"
AUTH_SECRET = "BTBZMqHH6r4Tts7J_aSIgg"
# the encrypted message of its section 5
SEALED = (
    "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27ml"
    "mlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPT"
    "pK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN"
)
FCM = "https://fcm.googleapis.com/fcm/send/an-example-token"


def private(raw: str) -> ec.EllipticCurvePrivateKey:
    return ec.derive_private_key(int.from_bytes(unb64url(raw)), ec.SECP256R1())


def opened(sealed: bytes, ua_private: ec.EllipticCurvePrivateKey, auth: bytes) -> bytes:
    """What the watch reads: RFC 8291 undone, padding and delimiter dropped."""
    salt, keyid_len = sealed[:16], sealed[20]
    theirs = sealed[21 : 21 + keyid_len]
    ours = ua_private.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    shared = ua_private.exchange(
        ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), theirs)
    )
    ikm = HKDF(SHA256(), 32, auth, b"WebPush: info\x00" + ours + theirs).derive(shared)
    key = HKDF(SHA256(), 16, salt, b"Content-Encoding: aes128gcm\x00").derive(ikm)
    nonce = HKDF(SHA256(), 12, salt, b"Content-Encoding: nonce\x00").derive(ikm)
    record = AESGCM(key).decrypt(nonce, sealed[21 + keyid_len :], None)
    return record.rstrip(b"\x00")[:-1]


def test_the_seal_is_rfc_8291s_own_example():
    sealed = seal(
        PLAIN,
        unb64url(UA_PUBLIC),
        unb64url(AUTH_SECRET),
        pad_to=1,
        salt=unb64url(SALT),
        sender=private(AS_PRIVATE),
    )
    assert b64url(sealed) == SEALED


def test_sealed_sizes_are_steps_of_256_bytes_and_open_to_what_was_said():
    ua = private(UA_PRIVATE)
    for size in (1, 255, 256, 1000, push.MAX_PLAIN):
        plain = "न".encode() * (size // 3) + b"x" * (size % 3)
        sealed = seal(plain, unb64url(UA_PUBLIC), unb64url(AUTH_SECRET))
        assert opened(sealed, ua, unb64url(AUTH_SECRET)) == plain
        record = len(sealed) - 86 - 16 - 1
        assert record == push.MAX_PLAIN or record % 256 == 0
        # within what Google's Web Push takes
        assert len(sealed) <= 4096
    with pytest.raises(push.TooLong):
        seal(b"x" * (push.MAX_PLAIN + 1), unb64url(UA_PUBLIC), unb64url(AUTH_SECRET))


def test_the_key_is_made_once_private_and_signs_for_the_endpoints_origin(tmp_path):
    path = tmp_path / "state" / "push_key.pem"
    key = Key(path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert Key(path).public == key.public and len(unb64url(key.public)) == 65
    header = key.authorization(FCM, 1_800_000_000)
    assert header.startswith("vapid t=") and header.endswith(f",k={key.public}")
    assert Vapid02.verify(header)
    claims = json.loads(unb64url(header.split("t=")[1].split(".")[1]))
    assert claims == {
        "aud": "https://fcm.googleapis.com",
        "exp": 1_800_000_000 + 12 * 3600,
        "sub": "https://bitty.cool",
    }


def registration(endpoint: str = FCM, **keys) -> dict:
    return {"endpoint": endpoint, "keys": {"p256dh": UA_PUBLIC, "auth": AUTH_SECRET} | keys}


def test_a_watch_may_register_only_an_https_endpoint_of_an_allowed_service():
    hosts = push.allowed_hosts([])
    assert subscription(registration(), hosts)["endpoint"] == FCM
    for endpoint in (
        "http://fcm.googleapis.com/fcm/send/x",  # not https
        "https://192.0.2.1/fcm/send/x",  # into the home network
        "https://fcm.googleapis.com.example.net/x",
        "https://user@fcm.googleapis.com/x",
        "https://fcm.googleapis.com:8443/x",
        "https://fcm.googleapis.com:notaport/x",
    ):
        with pytest.raises(push.Refused):
            subscription(registration(endpoint), hosts)
    # a self-hosted UnifiedPush distributor, once the user allowed it
    ntfy = "https://ntfy.example.org/upABC?up=1"
    assert subscription(registration(ntfy), push.allowed_hosts(["ntfy.example.org"]))
    with pytest.raises(push.Refused, match="p256dh"):
        subscription(registration(p256dh=b64url(b"\x04" + b"\x01" * 64)), hosts)  # off the curve
    with pytest.raises(push.Refused, match="p256dh"):
        subscription(registration(p256dh="!"), hosts)
    with pytest.raises(push.Refused, match="auth"):
        subscription(registration(auth=b64url(b"x" * 15)), hosts)
    with pytest.raises(push.Refused):
        subscription({"endpoint": FCM}, hosts)


def test_what_a_push_says_fits_or_is_refused():
    plain = push.said("message", 60, 1_800_000_000, {"title": "Bitty", "text": "नमस्ते"})
    told = json.loads(plain)
    assert told["kind"] == "message" and told["exp"] == 1_800_000_060
    assert len(told["msg"]) == 16 and "नमस्ते".encode() in plain  # never escaped
    with pytest.raises(push.TooLong):
        push.said("message", 60, 0, {"text": "न" * 1000})
    # an item's words are cut to fit, never inside a character
    cut = json.loads(push.said("chamber", 60, 0, {"id": 7, "text": "न" * 1000}, fit="text"))
    assert cut["id"] == 7 and set(cut["text"]) == {"न"}


@pytest.fixture
def service(aiohttp_server):
    """A push service: what it's sent, and what it answers each endpoint."""
    sent, answers = [], {}

    async def take(request: web.Request) -> web.Response:
        body = await request.read()
        sent.append({"path": request.path, "headers": request.headers, "body": body})
        queued = answers.get(request.path)
        answer = queued.pop(0) if queued else (201, {})
        # a callable: something that happens while the push is on its way
        status, headers = answer() if callable(answer) else answer
        if status == 307:
            headers = {"Location": "http://192.0.2.1/inside"}
        return web.Response(status=status, headers=headers)

    async def made():
        fake = web.Application()
        fake.router.add_post("/{path:.*}", take)
        found = await aiohttp_server(fake)
        return found, sent, answers

    return made


async def with_watches(make, service, state, watches, others: int = 0):
    """The app with a push service; each watch registered at its own path."""
    found, sent, answers = await service()
    base = str(found.make_url("")).rstrip("/")
    key = Key(state / "push_key.pem")
    pusher = Push(key, watches, [f"{found.host}:{found.port}"])
    pusher.backoff = 0
    ua = private(UA_PRIVATE)
    for i, watch in enumerate(w["id"] for w in watches.listed()):
        watches.register_push(
            watch, {"endpoint": f"{base}/w{i}", "p256dh": UA_PUBLIC, "auth": AUTH_SECRET}
        )
    client = await make(push=pusher)
    return client, sent, answers, ua


async def test_a_message_reaches_each_watch_sealed_and_urgent(make, service, state, watches):
    pair(watches, "another-watch-with-its-own-key", "Second watch")
    client, sent, _, ua = await with_watches(make, service, state, watches)
    note = {"json": {"text": "The backup finished.", "title": "Bitty"}, "headers": connector(state)}
    assert (await client.post("/v1/connector/notify", **note)).status == 200
    assert sorted(s["path"] for s in sent) == ["/w0", "/w1"]
    for s in sent:
        h = s["headers"]
        assert h["Urgency"] == "high" and h["TTL"] == "86400" and "Topic" not in h
        assert h["Content-Encoding"] == "aes128gcm" and h["Authorization"].startswith("vapid t=")
        assert b"backup" not in s["body"]
        told = json.loads(opened(s["body"], ua, unb64url(AUTH_SECRET)))
        assert told["kind"] == "message" and told["text"] == "The backup finished."


async def test_a_message_too_long_for_a_push_is_refused_by_its_bytes(make, service, state, watches):
    client, sent, _, _ = await with_watches(make, service, state, watches)
    # 1,000 characters, 3,000 bytes of UTF-8
    note = {"json": {"text": "न" * 1000}, "headers": connector(state)}
    response = await client.post("/v1/connector/notify", **note)
    assert response.status == 413 and "bytes" in await response.text()
    assert sent == []


async def test_settings_and_cleared_items_are_nudges_not_alarms(make, service, state, watches):
    client, sent, _, ua = await with_watches(make, service, state, watches)
    pusher = client.server.app[server.PUSH]
    session = client.server.app[server.SESSION]
    await pusher.send_settings(session)
    await pusher.send_chamber(session, None)
    await pusher.send_chamber(session, {"id": 3, "ref": "r", "title": "#3 Deploy", "text": "ok?"})
    settings, cleared, item = sent
    assert settings["headers"]["Urgency"] == "normal" and settings["headers"]["Topic"] == "settings"
    assert cleared["headers"]["Urgency"] == "normal" and "Topic" not in cleared["headers"]
    assert item["headers"]["Urgency"] == "high"
    assert json.loads(opened(cleared["body"], ua, unb64url(AUTH_SECRET)))["cleared"] is True
    assert json.loads(opened(item["body"], ua, unb64url(AUTH_SECRET)))["id"] == 3


async def test_each_answer_of_the_push_service(make, service, state, watches):
    client, sent, answers, _ = await with_watches(make, service, state, watches)
    pusher = client.server.app[server.PUSH]
    session = client.server.app[server.SESSION]
    [watch] = [w["id"] for w in watches.listed()]
    # busy, then taken: the same bytes again
    answers["/w0"] = [(429, {"Retry-After": "0"}), (503, {}), (201, {})]
    await pusher.send_settings(session)
    assert len(sent) == 3 and sent[0]["body"] == sent[2]["body"]
    # a redirect is never followed
    sent.clear()
    answers["/w0"] = [(307, {})]
    with pytest.raises(RuntimeError):
        await pusher.send_settings(session)
    assert len(sent) == 1
    # the key refused: kept for doctor to show
    answers["/w0"] = [(403, {})]
    with pytest.raises(RuntimeError):
        await pusher.send_settings(session)
    assert watches.push_summary()["refused"] == 1
    # gone: the registration is dropped
    answers["/w0"] = [(410, {})]
    with pytest.raises(push.NotSetUp):
        await pusher.send_settings(session)
    assert watches.push_registrations() == {}
    assert watches.listed()[0]["push"] is None and watch


async def test_a_host_taken_off_the_list_is_never_posted_to_again(make, service, state, watches):
    client, sent, _, _ = await with_watches(make, service, state, watches)
    pusher = client.server.app[server.PUSH]
    session = client.server.app[server.SESSION]
    # restarted with BITTY_PUSH_HOSTS no longer naming the watch's service
    pusher.hosts = push.allowed_hosts(["push.example.org"])
    with pytest.raises(push.NotSetUp):
        await pusher.send_settings(session)
    note = {"json": {"text": "Hello."}, "headers": connector(state)}
    assert (await client.post("/v1/connector/notify", **note)).status == 503
    assert sent == []
    # still kept, for when the host is allowed again
    assert len(watches.push_registrations()) == 1


async def test_a_registration_on_a_host_no_longer_allowed_is_shown_as_blocked(
    make, service, state, watches, tmp_path
):
    from types import SimpleNamespace

    from bitty_server import console, doctor

    found, _, _ = await service()
    base = str(found.make_url("")).rstrip("/")
    [watch] = [w["id"] for w in watches.listed()]
    kept = {"endpoint": f"{base}/w0", "p256dh": UA_PUBLIC, "auth": AUTH_SECRET}
    watches.register_push(watch, kept)
    # restarted with BITTY_PUSH_HOSTS no longer naming the watch's service
    pusher = Push(Key(state / "push_key.pem"), watches, ["push.example.org"])
    password = tmp_path / "console_password"
    password.write_text(console.hash_password("a long console password"))
    client = await make(push=pusher, sessions=console.Sessions(password))
    login = await client.post("/v1/console/login", json={"password": "a long console password"})
    cookies = {console.COOKIE: login.cookies[console.COOKIE].value}

    connected = await (await client.get("/v1/console/connected", cookies=cookies)).json()
    assert connected["push_watches"]["registered"] == 0
    assert connected["push_watches"]["blocked"] == 1
    listed = await (await client.get("/v1/console/watches", cookies=cookies)).json()
    assert [w["push"] for w in listed["watches"]] == ["blocked"]

    said = []
    config = SimpleNamespace(state_dir=state, push_hosts=["push.example.org"])
    doctor._registrations(lambda mark, what, detail="": said.append((mark, detail)), config)
    assert [mark for mark, _ in said] == [doctor.BAD]
    assert "BITTY_PUSH_HOSTS" in said[0][1]
    # allowed again: registered
    said.clear()
    config.push_hosts = [f"{found.host}:{found.port}"]
    doctor._registrations(lambda mark, what, detail="": said.append((mark, detail)), config)
    assert [mark for mark, _ in said] == [doctor.OK]


async def test_an_old_push_s_answer_leaves_a_new_registration_be(make, service, state, watches):
    client, _, answers, _ = await with_watches(make, service, state, watches)
    pusher = client.server.app[server.PUSH]
    session = client.server.app[server.SESSION]
    [watch] = [w["id"] for w in watches.listed()]
    [old] = watches.push_registrations().values()
    new = old | {"endpoint": old["endpoint"].replace("/w0", "/w0-new")}

    def registered_meanwhile(status):
        def answer():
            # the watch registers a new endpoint while the push to the old one is on its way
            watches.register_push(watch, new)
            return status, {}

        return answer

    answers["/w0"] = [registered_meanwhile(410)]
    with pytest.raises(push.NotSetUp):
        await pusher.send_settings(session)
    assert watches.push_registrations() == {watch: new}

    # and the old one's refusal isn't the new one's
    watches.register_push(watch, old)
    answers["/w0"] = [registered_meanwhile(403)]
    with pytest.raises(RuntimeError):
        await pusher.send_settings(session)
    assert watches.push_summary()["refused"] == 0
    assert watches.push_registrations() == {watch: new}


async def test_a_watch_registers_its_endpoint_and_the_key_is_in_hello(make, state, watches):
    client = await make(push=Push(Key(state / "push_key.pem"), watches))
    told = await (await client.get("/v1/hello", headers=AUTH)).json()
    assert told["push"] == {"vapid": Key(state / "push_key.pem").public}
    route = "/v1/push/register"
    assert (await client.post(route, json=registration())).status == 401
    bad = registration("https://192.0.2.1/x")
    assert (await client.post(route, json=bad, headers=AUTH)).status == 400
    assert (await client.post(route, json=registration(), headers=AUTH)).status == 200
    [found] = watches.push_registrations().values()
    assert found == {"endpoint": FCM, "p256dh": UA_PUBLIC, "auth": AUTH_SECRET}
    assert watches.listed()[0]["push"] == "on"
    # dropped by the watch (it forgot this server, or unregistered)
    assert (await client.post(route, json={"endpoint": None}, headers=AUTH)).status == 200
    assert watches.push_registrations() == {}


async def test_a_watch_app_from_before_web_push_is_told_to_update(make, state, watches):
    client = await make(push=Push(Key(state / "push_key.pem"), watches))
    # what an older app sends: its Firebase token
    old = {"token": "f" * 40}
    response = await client.post("/v1/push/register", json=old, headers=AUTH)
    assert response.status == 400
    assert watches.listed()[0]["push"] == "update"
    assert watches.push_registrations() == {}
