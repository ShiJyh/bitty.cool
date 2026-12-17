"""What most tests share: a state folder, a watch paired with it, and the
connector's token."""

from pathlib import Path

import pytest

from bitty_server import app as server
from bitty_server.watches import Watches, digest

KEY = "a-watch-key-of-sixteen-chars"
AUTH = {"Authorization": f"Bearer {KEY}"}


def pair(watches: Watches, key: str = KEY, name: str = "Test watch") -> str:
    """Pairs a watch with `key` the way a user does; its id."""
    watches.open()
    code = watches.request(name, digest(key), "192.0.2.10")["code"]
    return watches.approve(code)["id"]


@pytest.fixture
def state(tmp_path: Path) -> Path:
    return tmp_path / "state"


@pytest.fixture
def watches(state: Path) -> Watches:
    found = Watches(state / "watches.json")
    pair(found)
    return found


@pytest.fixture
def make(aiohttp_client, state, watches):
    """A test client for the server made of `parts` (make_app's), with the
    paired watch."""

    async def made(**parts):
        return await aiohttp_client(server.make_app(state_dir=state, watches=watches, **parts))

    return made


def connector(state: Path) -> dict:
    """The connector's header; its token is made with the app."""
    return {"Authorization": f"Bearer {(state / 'connector_token').read_text().strip()}"}
