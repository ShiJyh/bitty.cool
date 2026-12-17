"""OpenChamber's choice pages, made answerable from the watch.

An agent in OpenChamber asks the user with a page written in openui-lang, one
statement a line (`q = Choice("size", ["Small", "Large"], "Which size?")`,
the first line `root = Stack([...])`). Its fields and buttons are what can be
answered off the laptop: Choice, Input, DateInput and Slider become fields,
Buttons the ways to send, Text and Callout the words around them. Anything
else (an HTML page) has no fields, and is answered on the laptop.

OpenChamber's own parser is in its web app (JavaScript); this one reads only
what the answer needs, and treats anything it can't read as an HTML page.
"""

import json
import re

TOKEN = re.compile(
    r'\s*(?:(?P<str>"(?:[^"\\]|\\.)*")|(?P<num>-?\d+(?:\.\d+)?)|(?P<name>[A-Za-z_]\w*)|(?P<sym>[\[\]{}(),:=]))'
)
SPACE = re.compile(r"\s*")
MAX_TEXT = 600


class Unreadable(Exception):
    """Not an openui-lang program this reader understands."""


def _tokens(source: str) -> list[tuple[str, object]]:
    out, at = [], 0
    while (at := SPACE.match(source, at).end()) < len(source):
        m = TOKEN.match(source, at)
        if not m:
            raise Unreadable(f"unexpected {source[at : at + 20]!r}")
        at = m.end()
        kind = m.lastgroup
        text = m.group(kind)
        if kind == "str":
            try:
                out.append(("value", json.loads(text)))
            except ValueError:
                raise Unreadable("a string JSON can't read") from None
        elif kind == "num":
            out.append(("value", float(text) if "." in text else int(text)))
        elif kind == "name" and text in ("true", "false", "null"):
            out.append(("value", {"true": True, "false": False, "null": None}[text]))
        else:
            out.append((kind, text))
    return out


class _Reader:
    def __init__(self, tokens):
        self.tokens, self.at = tokens, 0

    def peek(self):
        return self.tokens[self.at] if self.at < len(self.tokens) else ("end", None)

    def take(self, kind, text=None):
        got = self.peek()
        if got[0] != kind or (text is not None and got[1] != text):
            raise Unreadable(f"expected {text or kind}, got {got[1]!r}")
        self.at += 1
        return got[1]

    def value(self):
        kind, text = self.peek()
        if kind == "value":
            self.at += 1
            return text
        if (kind, text) == ("sym", "["):
            self.at += 1
            items = []
            while self.peek() != ("sym", "]"):
                items.append(self.value())
                if self.peek() == ("sym", ","):
                    self.at += 1
            self.at += 1
            return items
        if (kind, text) == ("sym", "{"):
            self.at += 1
            fields = {}
            while self.peek() != ("sym", "}"):
                key_kind, key = self.peek()
                if key_kind not in ("name", "value") or not isinstance(key, str):
                    raise Unreadable("expected a key")
                self.at += 1
                self.take("sym", ":")
                fields[key] = self.value()
                if self.peek() == ("sym", ","):
                    self.at += 1
            self.at += 1
            return fields
        if kind == "name":
            self.at += 1
            if self.peek() == ("sym", "("):
                self.at += 1
                args = []
                while self.peek() != ("sym", ")"):
                    args.append(self.value())
                    if self.peek() == ("sym", ","):
                        self.at += 1
                self.at += 1
                return {"$call": text, "args": args}
            return {"$ref": text}
        raise Unreadable(f"unexpected {text!r}")


def _statements(source: str) -> dict[str, object]:
    """name -> value for each `name = value` line; a value may span lines."""
    reader = _Reader(_tokens(source))
    named = {}
    while reader.peek()[0] != "end":
        name = reader.take("name")
        reader.take("sym", "=")
        named[name] = reader.value()
    if "root" not in named:
        raise Unreadable("no root")
    return named


def _arg(args: list, index: int, default=None):
    return args[index] if len(args) > index and args[index] is not None else default


def read(source: str) -> dict:
    """The page's words, fields and buttons, in the order they appear:
    `{"text": …, "fields": [...], "buttons": [...]}`. A field is
    `{"key", "label", "type": "choice"|"multi"|"text"|"number", "options",
    "custom", "required"}`, a button `{"label", "value"}`. Unreadable for
    anything else, however it's malformed (nested past recursion, say)."""
    try:
        return _read(source)
    except (TypeError, ValueError, AttributeError, RecursionError) as e:
        raise Unreadable(type(e).__name__) from None


def _read(source: str) -> dict:
    named = _statements(source)
    words, fields, buttons, seen = [], [], [], set()

    def visit(node):
        if isinstance(node, list):
            for item in node:
                visit(item)
            return
        if not isinstance(node, dict):
            return
        if "$ref" in node:
            name = node["$ref"]
            if name in seen or name not in named:
                return
            seen.add(name)
            visit(named[name])
            return
        if "$call" not in node:
            return
        call, args = node["$call"], node["args"]
        if call in ("Stack", "Row"):
            visit(_arg(args, 0, []))
        elif call in ("Card", "Tab", "Details"):
            if isinstance(_arg(args, 0), str) and _arg(args, 0):
                words.append(_arg(args, 0))
            visit(_arg(args, 1, []))
        elif call == "Tabs":
            visit(_arg(args, 0, []))
        elif call == "Text":
            words.append(str(_arg(args, 0, "")))
        elif call == "Callout":
            title = _arg(args, 2)
            words.append(f"{title}: {_arg(args, 0, '')}" if title else str(_arg(args, 0, "")))
        elif call == "Choice":
            options = []
            for option in _arg(args, 1, []):
                if isinstance(option, str):
                    options.append({"value": option, "label": option})
                elif isinstance(option, dict) and isinstance(option.get("label"), str):
                    options.append(
                        {"value": option["label"], "label": option["label"]}
                        | (
                            {"description": option["description"]}
                            if option.get("description")
                            else {}
                        )
                    )
            fields.append(
                {
                    "key": str(_arg(args, 0, "")),
                    "label": str(_arg(args, 2, "") or _arg(args, 0, "")),
                    "type": "multi" if _arg(args, 3) is True else "choice",
                    "options": options,
                    "custom": False,
                    "required": True,
                }
            )
        elif call in ("Input", "DateInput"):
            fields.append(
                {
                    "key": str(_arg(args, 0, "")),
                    "label": str(_arg(args, 1, "") or _arg(args, 0, "")),
                    "type": "text",
                    "options": [],
                    "custom": True,
                    "required": False,
                }
                | ({"placeholder": _arg(args, 2)} if call == "Input" and _arg(args, 2) else {})
            )
        elif call == "Slider":
            fields.append(
                {
                    "key": str(_arg(args, 0, "")),
                    "label": str(_arg(args, 3, "") or _arg(args, 0, "")),
                    "type": "number",
                    "options": [],
                    "custom": True,
                    "required": False,
                    "min": _arg(args, 1),
                    "max": _arg(args, 2),
                }
            )
        elif call == "Button":
            label = str(_arg(args, 0, ""))
            buttons.append({"label": label, "value": _arg(args, 2, label)})
        elif call in ("Table", "KeyValue", "Steps", "Stat", "Badge", "Progress"):
            pass  # data to look at, not to answer; the laptop shows it

    visit(named["root"])
    text = "\n".join(w.strip() for w in words if isinstance(w, str) and w.strip())
    return {"text": text[:MAX_TEXT], "fields": [f for f in fields if f["key"]], "buttons": buttons}


def answer(page: dict, values: dict, button: dict | None) -> dict:
    """OpenChamber's answer to a page: the summary in words, as its own form
    writes it ("Label: choice" a line), and the data the agent reads."""
    lines = []
    for field in page["fields"]:
        value = values.get(field["key"])
        if value in (None, "", []):
            continue
        shown = ", ".join(map(str, value)) if isinstance(value, list) else str(value)
        lines.append(f"{field['label']}: {shown}")
    pressed = button or {"label": "Send", "value": "Send"}
    if button:
        lines.insert(0, button["label"])
    summary = "\n".join(lines) or pressed["label"]
    data = {"button": pressed["label"], "value": pressed["value"], "values": values, "note": ""}
    return {"summary": summary[:500], "data": data}
