"""Structured field values (RFC 8941) as far as 03-rfc9421.md needs them.

A dictionary is read as a list of members, so that a repeated key stays
visible. A bare item is a pair (type, value).
"""

import re

from codec import b64, unb64

KEY = re.compile(r"[a-z*][a-z0-9_.*-]*")
INTEGER = re.compile(r"-?[0-9]{1,15}(?![0-9.])")
STRING = re.compile(r'"((?:[\x20\x21\x23-\x5b\x5d-\x7e]|\\["\\])*)"')
BYTES = re.compile(r":([A-Za-z0-9+/=]*):")
TOKEN = re.compile(r"[A-Za-z*][A-Za-z0-9!#$%&'*+.^_`|~:/-]*")
BOOLEAN = re.compile(r"\?([01])")
OWS = re.compile(r"[ \t]*")
SP = re.compile(r" *")


class SyntaxFault(ValueError):
    """The text is not a structured field value of the supported kinds."""


class _Parser:
    def __init__(self, text):
        self.text, self.pos = text, 0

    def match(self, pattern):
        found = pattern.match(self.text, self.pos)
        if found:
            self.pos = found.end()
        return found

    def need(self, pattern):
        found = self.match(pattern)
        if not found:
            raise SyntaxFault(f"unexpected text at offset {self.pos}")
        return found

    def accept(self, char):
        if self.text.startswith(char, self.pos):
            self.pos += 1
            return True
        return False

    def bare(self):
        for kind, pattern, convert in BARE:
            found = self.match(pattern)
            if found:
                return kind, convert(found)
        raise SyntaxFault(f"no item at offset {self.pos}")

    def params(self):
        out = []
        while self.accept(";"):
            self.need(SP)
            key = self.need(KEY).group()
            out.append((key, self.bare() if self.accept("=") else ("bool", True)))
        return out

    def inner_list(self):
        items = []
        while True:
            self.need(SP)
            if self.accept(")"):
                return items
            items.append((self.bare(), self.params()))
            if self.text[self.pos:self.pos + 1] not in (" ", ")"):
                raise SyntaxFault("inner list items need a space between them")

    def member(self):
        key = self.need(KEY).group()
        if not self.accept("="):
            return key, ("bool", True), self.params()
        value = ("list", self.inner_list()) if self.accept("(") else self.bare()
        return key, value, self.params()

    def dictionary(self):
        self.need(SP)
        members = [self.member()]
        while self.pos < len(self.text):
            self.need(OWS)
            if self.pos == len(self.text):
                break
            if not self.accept(","):
                raise SyntaxFault(f"no comma at offset {self.pos}")
            self.need(OWS)
            members.append(self.member())
        return members


def _bytes(found):
    try:
        return unb64(found.group(1))
    except ValueError as error:
        raise SyntaxFault(str(error)) from error


BARE = (
    ("int", INTEGER, lambda m: int(m.group())),
    ("str", STRING, lambda m: re.sub(r"\\(.)", r"\1", m.group(1))),
    ("bytes", BYTES, _bytes),
    ("bool", BOOLEAN, lambda m: m.group(1) == "1"),
    ("token", TOKEN, lambda m: m.group()),
)


def parse_dictionary(text):
    """Return [(key, value, params)] in the order of the text."""
    return _Parser(text).dictionary()


def write_bare(item):
    kind, value = item
    if kind == "str":
        return '"' + re.sub(r'(["\\])', r"\\\1", value) + '"'
    if kind == "bytes":
        return f":{b64(value)}:"
    if kind == "bool":
        return "?1" if value else "?0"
    return str(value)


def write_params(params):
    out = ""
    for key, value in params:
        out += f";{key}" if value == ("bool", True) else f";{key}={write_bare(value)}"
    return out


def write_item(item):
    bare, params = item
    return write_bare(bare) + write_params(params)


def write_value(value, params):
    if value[0] == "list":
        return "(" + " ".join(map(write_item, value[1])) + ")" + write_params(params)
    return write_bare(value) + write_params(params)


def write_dictionary(members):
    return ", ".join(f"{key}={write_value(value, params)}" for key, value, params in members)
