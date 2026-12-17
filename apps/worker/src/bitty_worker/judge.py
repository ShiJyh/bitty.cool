"""Who of a piece's voices is played back (a TV, a film, a video, a song)
rather than someone talking with the wearer: a language model reads what each
said, with how much it sounded like a TV or radio, and says.

The model is any OpenAI-compatible chat endpoint (llama.cpp's server, Ollama,
vLLM, a hosted one). Bitty's server sends the endpoints with each piece, in
the order to try them; the worker keeps none of its own. One on the home
network keeps what was heard at home; a hosted one is sent what was said,
which is the deployment's choice to make. Without one, nothing is judged:
music is still told apart, and the user's marks on the console still count.

Judging is best-effort: an endpoint that fails or can't be reached rests for
PAUSE_SECONDS and the next is tried; with none left, the transcripts stand
unjudged meanwhile. An answer that doesn't make sense leaves only that piece
unjudged.
"""

import http.client
import json
import logging
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

log = logging.getLogger("bitty-worker.judge")

# what of each voice the model reads: enough to tell, little enough to be quick
LINES_PER_VOICE = 15
CHARACTERS_PER_LINE = 200
TIMEOUT_SECONDS = 120
CHECK_SECONDS = 5
PAUSE_SECONDS = 30 * 60

INSTRUCTIONS = """You sort the voices in a recording of up to ten minutes from a smartwatch its wearer has on \
all day; people around them may speak more than one language. Each voice is a person talking with \
the wearer or near them (in the room, or on a phone call), unless it is clearly played back from a TV \
show, a film, a video, a podcast, an advert, a song or the radio. Call a voice played back only when \
what it says plainly reads so: a presenter or news anchor, scripted or acted dialogue, a YouTuber \
addressing viewers, lyrics, an advert; a high score for sounding like a TV or radio (0 to 1) \
supports it. Ordinary talk, however short or odd, is a person, and so is the other side of a phone \
call. When unsure, it is a person. Answer with the ids of the voices played back."""

ANSWER = {
    "type": "object",
    "properties": {"played_back": {"type": "array", "items": {"type": "string"}}},
    "required": ["played_back"],
    "additionalProperties": False,
}

# what a call can fail with (a page that isn't JSON among them): then that
# endpoint rests a while
_TRANSPORT = (OSError, http.client.HTTPException, ValueError)


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """A redirect is refused, never followed: urllib would carry the key to
    wherever it points."""

    def redirect_request(self, *args, **kwargs):
        return None


_opener = urllib.request.build_opener(_NoRedirects)


@dataclass(frozen=True)
class Endpoint:
    """An OpenAI-compatible endpoint (`url` ends where /chat/completions is
    added, such as http://host:8080/v1), the model to ask, and its key."""

    url: str
    model: str
    key: str | None = None

    @classmethod
    def read(cls, given: object) -> "Endpoint":
        """One as Bitty's server sends it: `{"url", "model", "key"}`."""
        if not isinstance(given, dict):
            raise TypeError("an endpoint is an object")
        url, model, key = given.get("url"), given.get("model"), given.get("key")
        if not isinstance(url, str) or not url.startswith(("http://", "https://")):
            raise TypeError("an endpoint's url is http:// or https://")
        if not isinstance(model, str) or not model or not isinstance(key, (str, type(None))):
            raise TypeError("an endpoint has a model, and a key or none")
        return cls(url.rstrip("/"), model, key or None)

    @property
    def named(self) -> tuple[str, str]:
        """What a rest is kept under: never the key, which the worker keeps
        no longer than a piece."""
        return self.url, self.model

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.key}"} if self.key else {}


@dataclass
class Heard:
    """One voice in one piece, for the judge."""

    name: str | None
    playback: float
    said: list[str]


class Judge:
    """The endpoints of one piece, in order; `resting` (when each may be
    asked again, by endpoint) is the worker's, kept from piece to piece."""

    def __init__(self, endpoints: list[Endpoint], resting: dict[tuple[str, str], float]):
        self.endpoints, self.resting = endpoints, resting
        now = time.monotonic()
        for named in [n for n, until in resting.items() if until <= now]:
            del resting[named]

    def played_back(self, voices: dict[str, Heard]) -> set[str]:
        """The ids of `voices` that are played back; none while every
        endpoint rests."""
        asked = {
            "voices": [
                {
                    "voice": voice,
                    "name": heard.name,
                    "sounds_like_tv_or_radio": round(heard.playback, 2),
                    "said": [line[:CHARACTERS_PER_LINE] for line in heard.said[:LINES_PER_VOICE]],
                }
                for voice, heard in voices.items()
            ]
        }
        for endpoint in self.endpoints:
            if time.monotonic() < self.resting.get(endpoint.named, 0.0):
                continue
            try:
                answer = _chat(endpoint, asked)
            except _TRANSPORT as e:
                log.warning(
                    "a judge failed (%s); it rests for %d minutes", type(e).__name__, PAUSE_SECONDS // 60
                )
                self.resting[endpoint.named] = time.monotonic() + PAUSE_SECONDS
                continue
            try:
                found = json.loads(answer["choices"][0]["message"]["content"])["played_back"]
                return {v for v in found if isinstance(v, str) and v in voices}
            except (ValueError, KeyError, IndexError, TypeError) as e:
                log.warning("the judge's answer didn't make sense (%s)", type(e).__name__)
                return set()
        return set()


def _chat(endpoint: Endpoint, asked: dict) -> dict:
    body = {
        "model": endpoint.model,
        "messages": [
            {"role": "system", "content": INSTRUCTIONS},
            {"role": "user", "content": json.dumps(asked, ensure_ascii=False)},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "played_back", "schema": ANSWER, "strict": True},
        },
        "temperature": 0,
        "stream": False,
    }
    request = urllib.request.Request(
        endpoint.url + "/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"} | endpoint._headers(),
        method="POST",
    )
    with _opener.open(request, timeout=TIMEOUT_SECONDS) as response:
        return json.load(response)


def check(endpoint: Endpoint) -> dict:
    """Whether `endpoint` answers, as the console shows it: `{"answers",
    "model"}`, `model` true when its list of models has this one, false when
    it hasn't, null when it lists none; `error` when it doesn't answer."""
    request = urllib.request.Request(endpoint.url + "/models", headers=endpoint._headers())
    try:
        with _opener.open(request, timeout=CHECK_SECONDS) as response:
            listed = json.load(response)
    except urllib.error.HTTPError as e:
        if e.code == 404:  # it may chat without listing its models
            return {"answers": True, "model": None}
        return {"answers": False, "model": None, "error": f"it answered {e.code}"}
    except _TRANSPORT as e:
        return {"answers": False, "model": None, "error": type(e).__name__}
    try:
        ids = {m["id"] for m in listed["data"]}
    except (KeyError, TypeError):
        return {"answers": True, "model": None}
    return {"answers": True, "model": endpoint.model in ids}
