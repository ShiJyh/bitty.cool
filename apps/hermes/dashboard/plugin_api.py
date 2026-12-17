"""Bitty's tab in Hermes's dashboard: Bitty's console, signed in by the
dashboard.

The dashboard mounts this router under /api/plugins/bitty/, behind its own
login, and its Bitty tab (dist/index.js) frames /api/plugins/bitty/console/,
so the console is the dashboard's own origin and needs no cookie of Bitty's.
This proxies to Bitty's server:

- console/<path>: the console built for this path (Bitty's /hermes/console/);
- v1/console/<path>: the console's API, with the dashboard's token, which
  signs in on Bitty's server for whoever the dashboard let in, and only when
  the dashboard has a sign-in (in its loopback mode, any local program could
  use this route).

Bitty's address and the token come together from one file of the
dashboard's (BITTY_DASHBOARD_FILE: {"url", "token"}), kept out of Hermes's
.env, which the agent can write and which overrides the dashboard's own
environment: pointed at another file, the proxy could only send that file's
token to that file's address. Whoever can change this plugin's code, or that
file, can use the token: on a host where the agent has a shell, so can it.

Only what the console needs passes, each way: no cookie of the dashboard's
goes to Bitty's server, and none of Bitty's comes back. A change still needs
the console's own header (X-Bitty-Console), which only its page sends.

Standalone: Hermes imports this file by itself, not as part of the plugin.
"""

from __future__ import annotations

import ipaddress
import json
import os
from pathlib import Path
from urllib.parse import quote, urlparse

import httpx
from fastapi import APIRouter, Request, Response

router = APIRouter()

TIMEOUT_SECONDS = 30
# what goes to Bitty's server, and what comes back from it
# (ranges, so a recording on the console seeks)
ASKED = ("Accept", "Content-Type", "X-Bitty-Console", "Range")
ANSWERED = (
    "Content-Type",
    "Accept-Ranges",
    "Content-Range",
    "Cache-Control",
    "X-Frame-Options",
    "X-Content-Type-Options",
    "Referrer-Policy",
)


def _settings() -> tuple[str, str]:
    """Bitty's address and the dashboard's token, from the dashboard's file;
    the address HTTPS, or HTTP to this machine only, since the token goes
    with every request. Read each time: a new token needs no restart."""
    name = os.environ.get("BITTY_DASHBOARD_FILE", "").strip()
    try:
        found = json.loads(Path(name).read_text()) if name else {}
    except (OSError, ValueError):
        return "", ""
    url = str(found.get("url") or "").strip().rstrip("/")
    token = str(found.get("token") or "").strip()
    where = urlparse(url)
    if where.scheme == "https" or (where.scheme == "http" and _loopback(where.hostname)):
        return url, token
    return "", ""


def _loopback(host: str | None) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host or "").is_loopback
    except ValueError:
        return False


async def _pass(request: Request, path: str, signed: bool) -> Response:
    # httpx resolves "." and ".." (sent as %2e%2e, they arrive decoded):
    # they'd carry the token past the console's routes
    if any(segment in (".", "..") for segment in path.split("/")):
        return Response(status_code=404)
    server, token = _settings()
    if not server:
        return Response(
            "Hermes's dashboard has no settings for Bitty (BITTY_DASHBOARD_FILE, with Bitty's https:// address)",
            status_code=503,
        )
    headers = {name: request.headers[name] for name in ASKED if name in request.headers}
    # without a token, or a sign-in of the dashboard's, the server says the
    # console isn't signed in, and the console says how to fix it
    if signed and token and getattr(request.app.state, "auth_required", False):
        headers["Authorization"] = f"Bearer {token}"
    try:
        # never through a proxy from the environment: the token goes straight
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS, follow_redirects=False, trust_env=False) as http:
            answer = await http.request(
                request.method,
                server + quote(path, safe="/"),
                params=request.query_params,
                headers=headers,
                content=await request.body(),
            )
    except httpx.HTTPError:
        return Response("Bitty's server can't be reached", status_code=502)
    kept = {name: answer.headers[name] for name in ANSWERED if name in answer.headers}
    return Response(answer.content, status_code=answer.status_code, headers=kept)


@router.api_route("/console/{path:path}", methods=["GET", "HEAD"])
async def console_page(request: Request, path: str) -> Response:
    return await _pass(request, f"/hermes/console/{path}", signed=False)


@router.api_route("/v1/console/{path:path}", methods=["GET", "HEAD", "POST", "PUT", "DELETE"])
async def console_api(request: Request, path: str) -> Response:
    return await _pass(request, f"/v1/console/{path}", signed=True)
