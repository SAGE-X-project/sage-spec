"""The jcs suite: 02-jcs.md. Reject vectors are read as a signed object."""

import keys
import strictjson
from harness import Case, compare, shape
from rules import expect

ZERO_KEY, ZERO_SIGNATURE = "A" * 43, "A" * 86
ID = "did:sage:ethereum:0x000000000000000000000000000000000000abcd"
RESPONSE = (
    '{"v":"v1","task":"hpke/complete@v1","ctx":"ctx-vector",'
    '"kid":"kid-00000000-0000-4000-8000-000000000000",'
    f'"ephS":"{ZERO_KEY}","ackTagB64":"{ZERO_KEY}","ts":"2026-01-01T00:00:00Z","did":"{ID}",'
    f'"infoHash":"{ZERO_KEY}","exportCtxHash":"{ZERO_KEY}","enc":"{ZERO_KEY}","ephC":"{ZERO_KEY}",'
    f'"sigB64":"{ZERO_SIGNATURE}"}}'
)


def _data(value):
    shape(value, set(), {"json", "json_hex"})
    expect(len(value) == 1, "exactly one of json and json_hex is expected")
    return value["json"].encode() if "json" in value else bytes.fromhex(value["json_hex"])


def run(value):
    strictjson.read_signed(_data(value))


def _canonical(value, output):
    shape(value, {"json"})
    found = strictjson.canonical(strictjson.read(value["json"].encode()))
    compare(output, {"canonical": found.decode(), "canonical_hex": found.hex(),
                     "sha256": keys.sha256(found).hex()}, "output")


def _replace(old, new):
    def change(text):
        expect(text.count(old) == 1, f"the base text does not hold {old} once")
        return text.replace(old, new)
    return change


def _description(content):
    return _replace(b'"description":""', b'"description":"' + content + b'"')


def _pad(size):
    return lambda text: _description(b"a" * (size - len(text)))(text)


def _nest(levels):
    return _replace(b'"service":[]', b'"service":' + b"[" * levels + b"]" * levels)


def _same(text):
    return text


def _pair(base, change, start=_same, form="json"):
    """base() is the valid text; start may move it to the edge of a limit."""
    def write(data):
        return {"json_hex": data.hex()} if form == "json_hex" else {"json": data.decode()}

    return lambda: (write(start(base())), write(change(base())))


def setup(suite):
    def card():
        return suite.input("agent-card-like")["json"].encode()

    name = b'"name":"vector-agent"'
    hex_member = b'"publicKeyHex":"00"'
    suite.run = run
    names = ("rfc8785-appendix-a", "rfc8785-unicode-sorting", "agent-card-like", "numbers")
    suite.positives = {name: ("deterministic", _canonical) for name in names}
    suite.rejects = {
        "duplicate-member-top": Case("02.duplicate", _pair(card, _replace(name, name + b"," + name)),
                                     "02.case-variant"),
        "duplicate-member-nested": Case(
            "02.duplicate", _pair(card, _replace(hex_member, hex_member + b"," + hex_member)),
            "02.case-variant"),
        "case-variant-member": Case(
            "02.case-variant", _pair(RESPONSE.encode, _replace(b'"v":"v1"', b'"v":"v1","V":"v1"'))),
        "lone-high-surrogate": Case("02.surrogate", _pair(card, _description(b"\\ud800")), "02.syntax"),
        "lone-low-surrogate": Case("02.surrogate", _pair(card, _description(b"\\udc00"))),
        "invalid-utf8": Case("02.utf8", _pair(card, _description(b"\xff"), form="json_hex"), "blocked"),
        "bom": Case("02.bom", _pair(card, lambda t: b"\xef\xbb\xbf" + t, form="json_hex"), "02.syntax"),
        "trailing-data": Case("02.trailing", _pair(card, lambda t: t + b" {}")),
        "number-in-signed-object": Case(
            "02.number", _pair(card, _replace(name, name + b',"version":1'))),
        "too-deep": Case("02.depth", _pair(card, _nest(16), start=_nest(15))),
        "too-large": Case("02.size", _pair(card, _pad(65537), start=_pad(65536))),
    }
