"""Bitty's server's configuration: environment variables, so a container, a
systemd unit and a shell all set it the same way. Each connection is
optional: what isn't set up is left out of what the watch and the console
are offered (`/v1/hello`). `bitty-server doctor` says what's set up and what
answers.

A secret is never in a variable itself: a variable names the file holding it
(`…_FILE`), so it stays out of process listings and container inspection.
"""

import os
from dataclasses import dataclass
from pathlib import Path


def _path(name: str) -> Path | None:
    value = os.environ.get(name, "").strip()
    return Path(value) if value else None


def _text(name: str) -> str | None:
    value = os.environ.get(name, "").strip()
    return value or None


def _list(name: str) -> list[str]:
    return [item.strip() for item in os.environ.get(name, "").split(",") if item.strip()]


@dataclass(frozen=True)
class Config:
    host: str
    port: int
    # where the server keeps its own state: paired watches, settings, commands,
    # the connector's token
    state_dir: Path
    # what the watches recorded, until the night, and each voice's sample:
    # recordings of people, so somewhere no backup copies anywhere public
    ambient_dir: Path
    # the address the watch and the user reach this server at (https://…)
    public_url: str | None
    database_url_file: Path | None
    console_password_file: Path | None
    # reverse proxies whose forwarded client address is believed (CIDRs), and
    # the header they put it in
    trusted_proxies: list[str]
    client_address_header: str
    # push services a watch may register an endpoint at (hosts, host:port)
    push_hosts: list[str]
    # which assistant the watch talks to: "hermes" or "openclaw", one at a
    # time; unset, whichever is set up
    assistant: str | None
    hermes_url: str | None
    hermes_key_file: Path | None
    openclaw_url: str | None
    # the gateway's token, only for pairing (`bitty-server openclaw-pair`)
    openclaw_token_file: Path | None
    openclaw_agent: str
    openchamber_urls: list[str]
    openchamber_token_file: Path | None
    openchamber_ssh: str | None
    home_assistant_url: str | None
    home_assistant_token_file: Path | None
    worker_url: str | None
    worker_token_file: Path | None
    judge_url: str | None
    judge_model: str | None
    judge_key_file: Path | None
    machines_file: Path | None
    watch_poll_seconds: int = 120
    watch_poll_seconds_file: Path | None = None

    @property
    def connector_token_file(self) -> Path:
        return self.state_dir / "connector_token"

    @property
    def dashboard_token_file(self) -> Path:
        return self.state_dir / "dashboard_token"

    @property
    def which_assistant(self) -> str | None:
        """The assistant the watch talks to: BITTY_ASSISTANT's (`none` for
        none, whatever else is set up), else, unset as in a configuration
        from before it existed, the one set up; None for none. Both set up
        and none named is a mistake."""
        if self.assistant is not None:
            if self.assistant not in ("hermes", "openclaw", "none"):
                raise ValueError("BITTY_ASSISTANT is hermes, openclaw or none")
            return None if self.assistant == "none" else self.assistant
        hermes, openclaw = bool(self.hermes_url), bool(self.openclaw_url)
        if hermes and openclaw:
            raise ValueError("both Hermes and OpenClaw are set up: say which in BITTY_ASSISTANT")
        return "hermes" if hermes else "openclaw" if openclaw else None

    @classmethod
    def from_env(cls) -> "Config":
        return cls(
            host=os.environ.get("BITTY_HOST", "0.0.0.0"),
            port=int(os.environ.get("BITTY_PORT", "8650")),
            state_dir=(state := _path("BITTY_STATE_DIR") or Path("state")),
            ambient_dir=_path("BITTY_AMBIENT_DIR") or state / "ambient",
            public_url=(_text("BITTY_PUBLIC_URL") or "").rstrip("/") or None,
            database_url_file=_path("BITTY_DATABASE_URL_FILE"),
            console_password_file=_path("BITTY_CONSOLE_PASSWORD_FILE"),
            trusted_proxies=_list("BITTY_TRUSTED_PROXIES"),
            client_address_header=os.environ.get("BITTY_CLIENT_ADDRESS_HEADER", "X-Forwarded-For"),
            push_hosts=_list("BITTY_PUSH_HOSTS"),
            assistant=_text("BITTY_ASSISTANT"),
            hermes_url=_text("BITTY_HERMES_URL"),
            hermes_key_file=_path("BITTY_HERMES_KEY_FILE"),
            openclaw_url=_text("BITTY_OPENCLAW_URL"),
            openclaw_token_file=_path("BITTY_OPENCLAW_TOKEN_FILE"),
            openclaw_agent=_text("BITTY_OPENCLAW_AGENT") or "main",
            openchamber_urls=_list("BITTY_OPENCHAMBER_URLS"),
            openchamber_token_file=_path("BITTY_OPENCHAMBER_TOKEN_FILE"),
            openchamber_ssh=_text("BITTY_OPENCHAMBER_SSH"),
            home_assistant_url=_text("BITTY_HOME_ASSISTANT_URL"),
            home_assistant_token_file=_path("BITTY_HOME_ASSISTANT_TOKEN_FILE"),
            worker_url=_text("BITTY_WORKER_URL"),
            worker_token_file=_path("BITTY_WORKER_TOKEN_FILE"),
            judge_url=_text("BITTY_JUDGE_URL"),
            judge_model=_text("BITTY_JUDGE_MODEL"),
            judge_key_file=_path("BITTY_JUDGE_KEY_FILE"),
            machines_file=_path("BITTY_MACHINES_FILE"),
            watch_poll_seconds=min(3600, max(60, int(os.environ.get("BITTY_WATCH_POLL_SECONDS", "120")))),
            watch_poll_seconds_file=_path("BITTY_WATCH_POLL_SECONDS_FILE"),
        )
