"""The night's judges: OpenAI-compatible chat endpoints (llama.cpp's server,
Ollama, a hosted one) that the worker asks which voices in a piece are played
back, a TV or a video rather than people there (apps/worker judge.py). They
are tried in order, the next when one fails, so a second can stand in for
the first.

The environment gives the default (BITTY_JUDGE_URL, BITTY_JUDGE_MODEL and a
key in BITTY_JUDGE_KEY_FILE); a list set on the console replaces it. A key
typed on the console is kept in the state folder, readable by the server
alone, and never shown again. The worker keeps none of this: the judges, keys
included, go with each piece.
"""

import json
from pathlib import Path

from bitty_server.files import write_private
from bitty_server.settings import Settings

MAX_JUDGES = 5
MAX_URL = 500
MAX_MODEL = 200
MAX_KEY = 1000


class Refused(ValueError):
    """Judges that can't be taken, and why."""


class Judges:
    def __init__(
        self,
        settings: Settings,
        keys: Path,
        url: str | None = None,
        model: str | None = None,
        key_file: Path | None = None,
    ):
        self.settings, self.keys = settings, keys
        self.default = {"url": url.rstrip("/"), "model": model} if url and model else None
        self.default_key_file = key_file

    def _set(self) -> list[dict] | None:
        """The console's list, or None when it never set one."""
        return self.settings.read()["judges"]

    def _keys(self) -> dict[str, str | None]:
        """Keys typed on the console by address; None: forgotten there, so
        not the environment's either."""
        return json.loads(self.keys.read_text()) if self.keys.exists() else {}

    def _key(self, url: str, keys: dict[str, str | None]) -> str | None:
        if url in keys:
            return keys[url]
        if self.default and url == self.default["url"] and self.default_key_file is not None:
            return self.default_key_file.read_text().strip() or None
        return None

    def _current(self) -> list[dict]:
        found = self._set()
        if found is None:
            return [self.default] if self.default else []
        return found

    def listed(self) -> dict:
        """For the console: the judges in order, whether each has a key, and
        whether they're the console's or the environment's."""
        keys = self._keys()
        return {
            "judges": [j | {"key": self._key(j["url"], keys) is not None} for j in self._current()],
            "from": "environment" if self._set() is None else "console",
        }

    def for_worker(self) -> list[dict]:
        """The judges as the worker takes them, keys included."""
        keys = self._keys()
        return [j | {"key": self._key(j["url"], keys)} for j in self._current()]

    def change(self, given: object) -> dict:
        """The console's list: `[{"url", "model", "key"}]`, in order. A key
        given is kept for its address, "" drops it (the environment's too),
        and none (or null) keeps the one it had; keys of addresses no longer
        listed are dropped."""
        if not isinstance(given, list) or len(given) > MAX_JUDGES:
            raise Refused(f"expected a list of at most {MAX_JUDGES} judges")
        judges, keys = [], self._keys()
        typed: dict[str, str | None] = {}
        for judge in given:
            if not isinstance(judge, dict):
                raise Refused("each judge is {url, model, key}")
            url, model, key = judge.get("url"), judge.get("model"), judge.get("key")
            if (
                not isinstance(url, str)
                or not url.startswith(("http://", "https://"))
                or len(url) > MAX_URL
                or any(c.isspace() for c in url)
            ):
                raise Refused(
                    "a judge's address is http:// or https://, such as http://host:8080/v1"
                )
            if not isinstance(model, str) or not model.strip() or len(model) > MAX_MODEL:
                raise Refused("a judge needs the model to ask")
            if not isinstance(key, (str, type(None))) or (key and len(key) > MAX_KEY):
                raise Refused("a judge's key is text, or none")
            url = url.strip().rstrip("/")
            judges.append({"url": url, "model": model.strip()})
            if key is not None:
                typed[url] = key.strip() or None
        kept = {}
        for url in {j["url"] for j in judges}:
            if url in typed:
                kept[url] = typed[url]
            elif url in keys:
                kept[url] = keys[url]
        self._write_keys(kept)
        self.settings.set_judges(judges)
        return self.listed()

    def _write_keys(self, keys: dict[str, str]) -> None:
        write_private(self.keys, json.dumps(keys))
