"""JSON as 02-jcs.md wants it: a strict reader and the RFC 8785 writer.

The reader keeps numbers apart (class Number), because a signed object must
not contain one (02 §2) while the canonicaliser must write them (02 §1).
"""

import re

from rules import refuse, require

SPACE = re.compile(r"[ \t\n\r]*")
NUMBER = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?")
LOW = re.compile(r"\\u([dD][c-fC-F][0-9a-fA-F]{2})")
PLAIN = re.compile(r'[^"\\\x00-\x1f]*')
ESCAPES = {'"': '"', "\\": "\\", "/": "/", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}
SHORT = {'"': '\\"', "\\": "\\\\", "\b": "\\b", "\f": "\\f", "\n": "\\n", "\r": "\\r", "\t": "\\t"}
LITERALS = {"null": None, "true": True, "false": False}

ENVELOPE_LIMIT = 64 * 1024  # HPKE envelopes and the agent card
MAX_DEPTH, MAX_COUNT = 16, 256


class Number(float):
    """A JSON number, read as an IEEE 754 double."""


class _Reader:
    def __init__(self, text, signed):
        self.text, self.pos, self.signed = text, 0, signed

    def skip(self):
        self.pos = SPACE.match(self.text, self.pos).end()

    def peek(self):
        return self.text[self.pos:self.pos + 1]

    def take(self, token):
        require(self.text.startswith(token, self.pos), "02.syntax")
        self.pos += len(token)

    def document(self):
        self.skip()
        value = self.value(1)
        self.skip()
        require(self.pos == len(self.text), "02.trailing")
        return value

    def value(self, depth):
        char = self.peek()
        if char and char in "{[":
            require(not self.signed or depth <= MAX_DEPTH, "02.depth")
            return self.object(depth) if char == "{" else self.array(depth)
        if char == '"':
            return self.string()
        for word, value in LITERALS.items():
            if self.text.startswith(word, self.pos):
                self.pos += len(word)
                return value
        return self.number()

    def number(self):
        match = NUMBER.match(self.text, self.pos)
        require(match, "02.syntax")
        require(not self.signed, "02.number")
        self.pos = match.end()
        return Number(match.group())

    def items(self, close, read):
        """Read the comma-separated items up to the closing bracket."""
        self.pos += 1
        self.skip()
        count = 0
        while self.peek() != close:
            if count:
                self.take(",")
                self.skip()
            read()
            count += 1
            require(not self.signed or count <= MAX_COUNT, "02.count")
            self.skip()
            require(self.peek() in (",", close) and self.peek(), "02.syntax")
        self.pos += 1

    def array(self, depth):
        out = []
        self.items("]", lambda: out.append(self.value(depth + 1)))
        return out

    def object(self, depth):
        out, folded = {}, set()

        def member():
            require(self.peek() == '"', "02.syntax")
            name = self.string()
            require(name not in out, "02.duplicate")
            require(not self.signed or ascii_fold(name) not in folded, "02.case-variant")
            folded.add(ascii_fold(name))
            self.skip()
            self.take(":")
            self.skip()
            out[name] = self.value(depth + 1)

        self.items("}", member)
        return out

    def string(self):
        self.take('"')
        parts = []
        while True:
            match = PLAIN.match(self.text, self.pos)
            parts.append(match.group())
            self.pos = match.end()
            if self.peek() == '"':
                self.pos += 1
                return "".join(parts)
            self.take("\\")
            parts.append(self.escape())

    def escape(self):
        char = self.peek()
        self.pos += 1
        if char != "u":
            require(char in ESCAPES, "02.syntax")
            return ESCAPES[char]
        unit = self.code_unit()
        if not 0xD800 <= unit < 0xE000:
            return chr(unit)
        low = LOW.match(self.text, self.pos)
        if unit >= 0xDC00 or not low:
            refuse("02.surrogate")
            return "\ufffd"
        self.pos = low.end()
        return chr(0x10000 + (unit - 0xD800 << 10) + int(low[1], 16) - 0xDC00)

    def code_unit(self):
        digits = self.text[self.pos:self.pos + 4]
        require(re.fullmatch(r"[0-9A-Fa-f]{4}", digits), "02.syntax")
        self.pos += 4
        return int(digits, 16)


def ascii_fold(name):
    return "".join(c.lower() if c.isascii() else c for c in name)


def _decode(data):
    if data.startswith(b"\xef\xbb\xbf"):
        refuse("02.bom")
        data = data[3:]
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        refuse("02.utf8")
        return data.decode("utf-8", "replace")


def read(data):
    """Any JSON text, for the canonicaliser."""
    return _Reader(_decode(data), signed=False).document()


def read_signed(data, limit=ENVELOPE_LIMIT):
    """A signed object: every limit and prohibition of 02 §2."""
    require(limit is None or len(data) <= limit, "02.size")
    value = _Reader(_decode(data), signed=True).document()
    require(isinstance(value, dict), "02.syntax")
    return value


def format_number(value):
    """ECMAScript Number::toString."""
    if value != value or value in (float("inf"), float("-inf")):
        raise ValueError("not a JSON number")
    if value == 0:
        return "0"
    if value < 0:
        return "-" + format_number(-value)
    mantissa, _, exponent = repr(float(value)).partition("e")
    whole, _, fraction = mantissa.partition(".")
    fraction = "" if fraction == "0" else fraction
    digits = (whole + fraction).lstrip("0")
    point = len(whole) + int(exponent or 0) - (len(whole + fraction) - len(digits))
    digits = digits.rstrip("0")
    return _place_point(digits, point)


def _place_point(digits, n):
    k = len(digits)
    if k <= n <= 21:
        return digits + "0" * (n - k)
    if 0 < n <= 21:
        return digits[:n] + "." + digits[n:]
    if -6 < n <= 0:
        return "0." + "0" * -n + digits
    sign = "+" if n > 0 else "-"
    tail = "." + digits[1:] if k > 1 else ""
    return f"{digits[0]}{tail}e{sign}{abs(n - 1)}"


def _quote(text):
    out = (SHORT.get(c) or (f"\\u{ord(c):04x}" if c < " " else c) for c in text)
    return '"' + "".join(out) + '"'


def _write(value):
    if value is None or isinstance(value, bool):
        return {None: "null", True: "true", False: "false"}[value]
    if isinstance(value, str):
        return _quote(value)
    if isinstance(value, (int, float)):
        return format_number(float(value))
    if isinstance(value, list):
        return "[" + ",".join(map(_write, value)) + "]"
    names = sorted(value, key=lambda name: name.encode("utf-16-be"))
    return "{" + ",".join(f"{_quote(n)}:{_write(value[n])}" for n in names) + "}"


def canonical(value):
    """The JCS bytes of a parsed value (RFC 8785)."""
    return _write(value).encode("utf-8")


def without(value, member):
    return {k: v for k, v in value.items() if k != member}
