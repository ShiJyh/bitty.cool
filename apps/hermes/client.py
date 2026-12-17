"""Bitty's server, as the plugin reaches it: its connector routes, with the
connector's token. No Hermes imports, so it's tested on its own."""

from __future__ import annotations

import http.client
import ipaddress
import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """The connector's routes never redirect: one that does is refused, so
    the token never goes, and no command comes, from anywhere else."""

    def redirect_request(self, *args, **kwargs):
        return None


_opener = urllib.request.build_opener(_NoRedirects)


class ServerError(Exception):
    """Bitty's server refused or couldn't be reached; the message says why."""


class Server:
    def __init__(self, url: str, token: str):
        # what the server answers includes commands this plugin runs: only
        # over HTTPS, or to a server on this same machine
        found = urlparse(url)
        if found.scheme != "https" and not (found.scheme == "http" and _loopback(found.hostname)):
            raise ServerError(
                f"{url} isn't HTTPS: give Bitty's https:// address, or http:// only for a server on this machine"
            )
        self.url = url.rstrip("/") + "/v1/connector/"
        self.token = token

    @classmethod
    def from_env(cls) -> Server:
        """From BITTY_SERVER_URL and the token in BITTY_CONNECTOR_TOKEN_FILE
        (or BITTY_CONNECTOR_TOKEN)."""
        url = os.environ.get("BITTY_SERVER_URL", "").strip()
        token_file = os.environ.get("BITTY_CONNECTOR_TOKEN_FILE", "").strip()
        try:
            token = Path(token_file).read_text().strip() if token_file else os.environ.get("BITTY_CONNECTOR_TOKEN", "")
        except OSError as e:
            raise ServerError(f"can't read BITTY_CONNECTOR_TOKEN_FILE: {e.strerror or e}") from None
        if not url or not token:
            raise ServerError(
                "set BITTY_SERVER_URL and BITTY_CONNECTOR_TOKEN_FILE for Hermes "
                "(`bitty-server connector-token` prints the token)"
            )
        return cls(url, token.strip())

    def call(self, method: str, path: str, body: dict | None = None, timeout: float = 30) -> Any:
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Authorization": f"Bearer {self.token}"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.url + path, data=data, method=method, headers=headers)
        try:
            with _opener.open(request, timeout=timeout) as response:
                text = response.read().decode()
                return json.loads(text) if text else None
        except urllib.error.HTTPError as e:
            reason = e.read().decode(errors="replace")[:300] or e.reason
            raise ServerError(f"{e.code}: {reason}") from None
        except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as e:
            raise ServerError(f"Bitty's server can't be reached ({e!r})") from None
        except ValueError:
            # a page that isn't JSON: a proxy's or a login's in the way
            raise ServerError("Bitty's server answered with something that isn't JSON") from None


def _loopback(host: str | None) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host or "").is_loopback
    except ValueError:
        return False
