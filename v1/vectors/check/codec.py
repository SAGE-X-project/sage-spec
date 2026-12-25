"""Text encodings of 00 §2, each with exactly one accepted form."""

import base64
import re

B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def unhex(text):
    if not isinstance(text, str) or not re.fullmatch(r"(?:[0-9a-f]{2})*", text):
        raise ValueError("not lower-case hex")
    return bytes.fromhex(text)


def b64(data):
    return base64.b64encode(data).decode()


def b64url(data):
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def unb64(text):
    if not re.fullmatch(r"(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?", text):
        raise ValueError("not standard base64 with padding")
    data = base64.b64decode(text)
    if b64(data) != text:
        raise ValueError("base64 with non-zero trailing bits")
    return data


def unb64url(text):
    if not re.fullmatch(r"[A-Za-z0-9_-]*", text) or len(text) % 4 == 1:
        raise ValueError("not base64url without padding")
    data = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    if b64url(data) != text:
        raise ValueError("base64url with non-zero trailing bits")
    return data


def b58(data):
    number = int.from_bytes(data, "big")
    digits = ""
    while number:
        number, rest = divmod(number, 58)
        digits = B58[rest] + digits
    zeros = len(data) - len(data.lstrip(b"\0"))
    return "1" * zeros + digits


def unb58(text):
    if not isinstance(text, str) or any(c not in B58 for c in text):
        raise ValueError("not base58")
    number = 0
    for char in text:
        number = number * 58 + B58.index(char)
    zeros = len(text) - len(text.lstrip("1"))
    return b"\0" * zeros + number.to_bytes((number.bit_length() + 7) // 8, "big")


def lenient64(text):
    """Either alphabet, with or without padding."""
    plain = text.rstrip("=").translate(str.maketrans("-_", "+/"))
    return base64.b64decode(plain + "=" * (-len(plain) % 4))


def der_signature(data):
    """r || s of an ASN.1 ECDSA signature, or None."""
    numbers, rest = [], data[2:]
    if data[:2] != bytes([0x30, len(data) - 2 & 0xFF]):
        return None
    while rest[:1] == b"\x02" and len(rest) >= 2 + rest[1]:
        numbers.append(int.from_bytes(rest[2:2 + rest[1]], "big"))
        rest = rest[2 + rest[1]:]
    if rest or len(numbers) != 2 or max(numbers) >> 256:
        return None
    return b"".join(number.to_bytes(32, "big") for number in numbers)


def len16(data):
    if len(data) > 0xFFFF:
        raise ValueError("value longer than 65535 bytes")
    return len(data).to_bytes(2, "big") + data
