"""Settings changed from the console as well as the watch, kept in the
server's state folder: the watch's own (speak replies, follow-ups, where it
hears and speaks, the worker's voice and its own, listening all day,
answering to her name and the words she answers to, a second language and
its voices, answering only the user's voice, the order of the watch's
pages, and a pause for privacy), the last change of each
winning, from either side (only those set from one side are kept; the rest
read as the defaults); the voices the watch says it can speak with; how long
transcripts and recordings are kept; and the night's: when it runs, the
languages spoken around the user, and its judges (judges.py; their keys are
kept apart)."""

import copy
import json
import re
from datetime import datetime
from pathlib import Path

from bitty_server.files import write_private

WATCH = {
    "speak": bool,
    "follow_ups": bool,
    "voice": (str, type(None)),
    "ambient": bool,
    "hearing": str,
    "speaking": str,
    "worker_voice": (str, type(None)),
    "wake": bool,
    "wake_words": list,
    "second_language": (str, type(None)),
    "voice_second": (str, type(None)),
    "worker_voice_second": (str, type(None)),
    "only_me": bool,
    "pages": list,
    "paused": bool,
}
DEFAULTS = {
    "speak": True,
    "follow_ups": False,
    "voice": None,
    "ambient": False,
    # where Bitty hears the user and speaks: the worker (apps/worker, through
    # Bitty's server) or the watch's own recognizer and voice
    "hearing": "worker",
    "speaking": "worker",
    "worker_voice": None,
    # Bitty answering to her name, heard on the watch (English words for now:
    # the watch's keyword spotter is English)
    "wake": False,
    "wake_words": ["Bitty"],
    # a language the user speaks to her besides English (Whisper's code), or
    # none: she hears it, and the two mixed, and answers in what they spoke;
    # with its own voice on the watch (`voice_second`) and the worker's
    # (`worker_voice_second`)
    "second_language": None,
    "voice_second": None,
    "worker_voice_second": None,
    # she answers only the user's own voice, learned on the watch, when
    # she's called by name or overhears a follow-up
    "only_me": False,
    # the pages between her face and settings on the watch, in order; those
    # left out are off
    "pages": ["chat", "agents"],
    # paused for privacy: the watch's microphone and voice off, the rest
    # kept as it is for when she's back
    "paused": False,
}
# the second languages every part can do: the worker hears them (Whisper)
# and says them (Kokoro, without packages beyond espeak's), and so can the
# watch (Google's recognizer and voices)
SECOND_LANGUAGES = {"hi", "es", "fr", "it", "pt", "zh"}
PAGES = {"chat", "agents"}
# a wake word or phrase: English letters, spaces and apostrophes
WAKE_WORD = re.compile(r"[A-Za-z][A-Za-z' ]{1,29}")
WHERE = {"worker", "watch"}
KEEP_DAYS = 30
# the recordings, after the night: to be played on the console and transcribed
# again; never longer than the transcripts
KEEP_AUDIO_DAYS = 7
# the night's defaults: at half past four, server time, in English
NIGHT = {"at": "04:30", "languages": ["en"]}
# Whisper's language codes, as the worker takes them
LANGUAGE = re.compile(r"[a-z]{2,3}")
# a voice's name or id: Google's (en-us-x-iob-network) and Kokoro's (af_heart)
# are under 30 characters; this only bounds what's kept
VOICE_ID = 100
# the watch's voices kept from one offer: it offers a couple for each country
# of English and of its second language, a few dozen at most
OFFERED_VOICES = 50


def _current(watch: dict) -> dict:
    """The watch's settings as kept before the worker was named so (it was
    the speech server, `server`), and before OpenChamber's page became every
    agent's (`openchamber`, now `agents`), in today's terms."""
    watch = {("worker_voice" if k == "server_voice" else k): v for k, v in watch.items()}
    if isinstance(watch.get("pages"), list) and "openchamber" in watch["pages"]:
        pages = ["agents" if p == "openchamber" else p for p in watch["pages"]]
        watch["pages"] = list(dict.fromkeys(pages))
    return watch | {k: "worker" for k in ("hearing", "speaking") if watch.get(k) == "server"}


class Refused(ValueError):
    """Settings that can't be taken, and why."""


class Settings:
    def __init__(self, path: Path):
        self.path = path
        # the file as last parsed, by its stat: each word the watch sends to
        # be heard reads the settings
        self._parsed: tuple[tuple, dict] | None = None

    def _stored(self) -> dict:
        try:
            stat = self.path.stat()
        except FileNotFoundError:
            return {}
        mark = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
        if self._parsed is None or self._parsed[0] != mark:
            self._parsed = (mark, json.loads(self.path.read_text()))
        stored = copy.deepcopy(self._parsed[1])
        if "watch" in stored:
            stored["watch"] = _current(stored["watch"])
        return stored

    def read(self) -> dict:
        stored = self._stored()
        keep_days = stored.get("keep_days", KEEP_DAYS)
        return {
            "watch": DEFAULTS | stored.get("watch", {}),
            "changed_at": stored.get("changed_at"),
            # a watch's offer to a server from before voices had a language: English's
            "voices": [{"language": "en"} | v for v in stored.get("voices", [])],
            "keep_days": keep_days,
            "keep_audio_days": min(keep_days, stored.get("keep_audio_days", KEEP_AUDIO_DAYS)),
            "night": NIGHT | stored.get("night", {}),
            # the console's list of the night's judges; None: the environment's
            "judges": stored.get("judges"),
        }

    def change_watch(self, changes: object, unset: object = None) -> dict:
        """Changes some of the watch's settings, and takes `unset` (the
        watch's own, on its first sync) for those never set from either side;
        gives them all, with when."""
        unset = unset or {}
        if not isinstance(changes, dict) or not (changes or unset):
            raise Refused("expected the settings to change")
        if not isinstance(unset, dict):
            raise Refused("expected the settings to change")
        # a watch from before the worker was named so sends its old names
        changes, unset = _current(changes), _current(unset)
        for given in (changes, unset):
            if not isinstance(given, dict):
                raise Refused("expected the settings to change")
            for key, value in given.items():
                if key not in WATCH or not isinstance(value, WATCH[key]):
                    raise Refused(f"no setting {key} of that kind")
                if key == "voice" and value is not None and not (0 < len(value) <= VOICE_ID):
                    raise Refused("expected a voice's name")
                if key in ("hearing", "speaking") and value not in WHERE:
                    raise Refused(f"{key} is worker or watch")
                if key == "worker_voice" and value is not None and not (0 < len(value) <= VOICE_ID):
                    raise Refused("expected a voice's id")
                if key == "second_language" and value is not None and value not in SECOND_LANGUAGES:
                    raise Refused(
                        f"second_language is one of {', '.join(sorted(SECOND_LANGUAGES))}, or none"
                    )
                if (
                    key in ("voice_second", "worker_voice_second")
                    and value is not None
                    and not (0 < len(value) <= VOICE_ID)
                ):
                    raise Refused("expected a voice's name")
                if key == "pages" and not (
                    all(isinstance(p, str) and p in PAGES for p in value)
                    and len(set(value)) == len(value)
                ):
                    raise Refused(f"pages are some of {', '.join(sorted(PAGES))}, each once")
                if key == "wake_words" and not (
                    1 <= len(value) <= 5
                    and all(isinstance(w, str) and WAKE_WORD.fullmatch(w.strip()) for w in value)
                ):
                    raise Refused("wake words are 1 to 5, each 2 to 30 English letters or spaces")
        for given in (changes, unset):
            if "wake_words" in given:
                given["wake_words"] = [" ".join(w.split()) for w in given["wake_words"]]
        stored = self._stored()
        before = DEFAULTS | stored.get("watch", {})
        if changes.get("second_language", before["second_language"]) != before["second_language"]:
            # the voices picked were the last language's: its defaults, unless
            # picked in the same change
            changes = {"voice_second": None, "worker_voice_second": None} | changes
        stored["watch"] = unset | stored.get("watch", {}) | changes
        stored["changed_at"] = datetime.now().astimezone().isoformat(timespec="milliseconds")
        self._write(stored)
        return {"watch": DEFAULTS | stored["watch"], "changed_at": stored["changed_at"]}

    def offer_voices(self, voices: object) -> None:
        """The voices the watch can speak with: `[{"name", "label", "language"}]`,
        the language (Whisper's code) English when a watch from before it said."""
        if not isinstance(voices, list) or not all(
            isinstance(v, dict)
            and isinstance(v.get("name"), str)
            and 0 < len(v["name"]) <= VOICE_ID
            and isinstance(v.get("label"), str)
            and LANGUAGE.fullmatch(str(v.get("language", "en")))
            for v in voices
        ):
            raise Refused("expected [{name, label, language}]")
        settings = self._stored()
        settings["voices"] = [
            # a label is only shown: a long one is cut to fit a select
            {"name": v["name"], "label": v["label"][:60], "language": v.get("language", "en")}
            for v in voices[:OFFERED_VOICES]
        ]
        self._write(settings)

    def keep(self, days: object = None, audio: object = None) -> dict:
        """How long transcripts are kept (`days`, 1 to 365) and recordings
        (`audio`, 0 to 365, never longer than the transcripts); either may be
        left out. Gives both, as they now stand."""
        if days is None and audio is None:
            raise Refused("expected keep_days and/or keep_audio_days")
        for given, least in ((days, 1), (audio, 0)):
            if given is not None and (
                not isinstance(given, int) or isinstance(given, bool) or not least <= given <= 365
            ):
                raise Refused(f"expected {least} to 365 days")
        settings = self._stored()
        if days is not None:
            settings["keep_days"] = days
        if audio is not None:
            settings["keep_audio_days"] = audio
        self._write(settings)
        kept = self.read()
        return {"keep_days": kept["keep_days"], "keep_audio_days": kept["keep_audio_days"]}

    def change_night(self, changes: object) -> dict:
        """When the night runs (`at`, "HH:MM" server time) and the languages
        spoken around the user (`languages`, Whisper's codes)."""
        if not isinstance(changes, dict) or not changes or set(changes) - set(NIGHT):
            raise Refused("expected at and/or languages")
        at = changes.get("at", None)
        if at is not None and not (
            isinstance(at, str) and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", at)
        ):
            raise Refused("at is a time, HH:MM")
        languages = changes.get("languages", None)
        if languages is not None and not (
            isinstance(languages, list)
            and 1 <= len(languages) <= 5
            and all(isinstance(code, str) and LANGUAGE.fullmatch(code) for code in languages)
        ):
            raise Refused("languages are 1 to 5 language codes, like en or es")
        stored = self._stored()
        stored["night"] = stored.get("night", {}) | changes
        self._write(stored)
        return NIGHT | stored["night"]

    def set_judges(self, judges: list[dict]) -> None:
        """The night's judges, as judges.Judges checked them."""
        stored = self._stored()
        stored["judges"] = judges
        self._write(stored)

    def _write(self, settings: dict) -> None:
        write_private(self.path, json.dumps(settings, indent=2) + "\n")
