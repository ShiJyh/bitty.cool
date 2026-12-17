"""Home control without a model: what the user says is handed to Home Assistant's
own assistant (its built-in conversation agent, which matches sentences to
intents without an LLM), and its answer is what Bitty says. It controls only
the devices exposed to Assist in Home Assistant; anything it doesn't
understand goes to Hermes as usual.

The watch tries it only when what the user says starts like a home command
([STARTS], in the `said` form of commands.py), so other questions don't wait
on it. What it can act on is whatever is exposed to Assist, so locks, doors,
gates, garages, valves and alarms must never be: that is the guarantee. As
a second guard, nothing that mentions one ([NEVER]) is handed over, nor any
opening or unlocking; those go to Hermes, which reads the whole request.
"""

import logging
from pathlib import Path

import aiohttp

log = logging.getLogger("bitty-server.home")

AGENT = "conversation.home_assistant"
ASK_SECONDS = 10
# How a home command starts, as said() writes it: actions only, since a
# question such as "what's the time" would be answered for the home, not for
# whatever the user and Hermes were talking about.
STARTS = (
    "turnon",
    "turnoff",
    "switchon",
    "switchoff",
    "set",
    "dim",
    "brighten",
    "close",
)
# Words (in the `said` form, so inside others too: "outdoor" goes to Hermes)
# that keep a command off this fast path.
NEVER = ("door", "gate", "garage", "lock", "alarm", "valve", "shutter")
# Home Assistant's errors that mean it did nothing, so Hermes may be asked.
NOT_HOME = {"no_intent_match", "no_valid_targets"}
UNSURE = "I couldn't tell whether Home Assistant did that. Check before asking again."


class Home:
    """Home Assistant at `url`, with the long-lived token in `token_file`."""

    def __init__(self, url: str | None, token_file: Path | None):
        self.url = url.rstrip("/") if url else None
        self.token_file = token_file

    @property
    def set_up(self) -> bool:
        return bool(self.url and self.token_file and self.token_file.exists())

    async def ask(self, session: aiohttp.ClientSession, text: str) -> str | None:
        """What Home Assistant did or answered for `text`, as Bitty says it;
        None only when it certainly did nothing (it isn't set up or can't be
        reached, or it didn't understand), so Hermes may be asked instead.
        When it may have acted but didn't say, Bitty says she can't tell,
        rather than have Hermes try again."""
        if not self.set_up:
            return None
        token = self.token_file.read_text().strip()
        try:
            async with session.post(
                f"{self.url}/api/conversation/process",
                json={"text": text, "language": "en", "agent_id": AGENT},
                headers={"Authorization": f"Bearer {token}"},
                timeout=aiohttp.ClientTimeout(total=ASK_SECONDS),
            ) as response:
                if response.status != 200:
                    # refused before doing anything (a bad token, say)
                    log.warning("Home Assistant answered %s", response.status)
                    return None
                body = await response.json()
        except aiohttp.ClientConnectorError as e:
            log.warning("couldn't reach Home Assistant: %s", e)
            return None
        except (aiohttp.ClientError, TimeoutError, ValueError) as e:
            log.warning("no answer from Home Assistant: %s", e)
            return UNSURE
        answer = body.get("response") or {}
        if (
            answer.get("response_type") == "error"
            and (answer.get("data") or {}).get("code") in NOT_HOME
        ):
            return None
        speech = ((answer.get("speech") or {}).get("plain") or {}).get("speech")
        return speech.strip() if isinstance(speech, str) and speech.strip() else UNSURE
