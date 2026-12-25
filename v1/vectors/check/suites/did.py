"""The did suite, names and keys: 06-did-sage.md. The cards are in cards.py."""

import did as names
import keys
from codec import unhex as H
from harness import Case, compare, shape
from rules import Reject, expect
from suites import cards

A, B = "did:sage:ethereum:0x" + "1" * 40, "did:sage:ethereum:0x" + "2" * 40
ED_A, ED_B = "sage-spec/vectors/ed25519/agent-a", "sage-spec/vectors/ed25519/agent-b"
SECP_A, SECP_B = "sage-spec/vectors/secp256k1/agent-a", "sage-spec/vectors/secp256k1/agent-b"
ENTRY = {"type", "key_data", "signature", "verified"}
LONG = "did:sage:ethereum:" + "a" * 238
# (name, valid DID, the same with one change); the changed forms are those of errata §11
PARSE = (
    ("percent", "did:sage:ethereum:0x1120", "did:sage:ethereum:0x11%20"),
    ("fragment", "did:sage:ethereum:ab", "did:sage:ethereum:a#b"),
    ("query", "did:sage:ethereum:ab", "did:sage:ethereum:a?b"),
    ("slash", "did:sage:ethereum:ab", "did:sage:ethereum:a/b"),
    ("pipe", "did:sage:ethereum:ab", "did:sage:ethereum:a|b"),
    ("space", "did:sage:ethereum:ab", "did:sage:ethereum:a b"),
    ("non-ascii", "did:sage:ethereum:a", "did:sage:ethereum:\u00e4"),
    ("empty-identifier", "did:sage:ethereum:a:b", "did:sage:ethereum::"),
    ("empty-segment", "did:sage:ethereum:a:b", "did:sage:ethereum:a::b"),
    ("trailing-colon", "did:sage:ethereum:a", "did:sage:ethereum:a:"),
    ("257-bytes", LONG, LONG + "a"),
    ("method-upper", "did:sage:ethereum:a", "DID:sage:ethereum:a"),
    ("method-name-upper", "did:sage:ethereum:a", "did:SAGE:ethereum:a"),
)


def read_record(value):
    """The record of a fixture, with its byte strings decoded."""
    shape(value, {"did", "is_active", "keys"}, {"endpoint", "kem_public_key"})
    expect(isinstance(value["is_active"], bool), "is_active is not a boolean")
    entries = []
    for entry in value["keys"]:
        shape(entry, ENTRY)
        expect(isinstance(entry["verified"], bool), "verified is not a boolean")
        expect(entry["type"] in keys.RECORD_TYPES.values(), f"unknown key type {entry['type']!r}")
        entries.append({**entry, "key_data": H(entry["key_data"]), "signature": H(entry["signature"])})
    return {**value, "keys": entries, "kem_public_key": H(value.get("kem_public_key", ""))}


def run(value):
    if "card_json" in value:
        return cards.run(value, read_record)
    if "did" in value:
        shape(value, {"did"})
        return names.parse(value["did"])
    shape(value, {"record"})
    return names.signing_key(read_record(value["record"]))


def _parse(value, output):
    shape(value, {"valid", "invalid"})
    parsed = []
    for text in value["valid"]:
        chain, identifier = names.parse(text)
        parsed.append({"did": text, "chain": chain, "identifier": identifier})
    for text in value["invalid"]:
        try:
            names.parse(text)
        except Reject:
            continue
        expect(False, f"{text!r} is accepted")
    compare(output, {"parsed": parsed, "rejected": value["invalid"]}, "output")


def _aliases(value, output):
    """generated has no source in the input; it is one DID in canonical form."""
    shape(value, {"names"})
    chains = {name: names.parse_chain(name) for name in value["names"]}
    compare(output, {"chains": chains, "generated": names.canonical("did:sage:eth:0xabc")}, "output")


def _compare(value, output):
    shape(value, {"a", "b"})
    a, b = names.canonical(value["a"]), names.canonical(value["b"])
    expect(value["a"] != value["b"], "the two forms are the same")
    compare(output, {"canonical_a": a, "canonical_b": b, "equal": a == b}, "output")


def _pop(member):
    def check(value, output):
        shape(value, {"did", member})
        kind, data = keys.kind_of(value[member]), keys.public_key(value[member])
        proof = names.prove(value["did"], value[member])
        expect(names.proof_is_valid(value["did"], kind, data, proof), "the proof does not verify")
        compare(output, {"challenge": names.challenge(value["did"], data), "key_data": data.hex(),
                         "proof": proof.hex()}, "output")
    return check


def _registry_signature(suite, name):
    """The EIP-191 value of a fixture: the same in all three, but for v.

    No input says what the registry signs, so the value is only compared.
    """
    fixtures = ("select-skips-bad-pop", "select-no-eligible-key", "select-ignores-flag")
    found = {name: H(suite.input(name)["record"]["keys"][0]["signature"]) for name in fixtures}
    for fixture, v in zip(fixtures, (1, 1, 28)):
        expect(found[fixture][:64] == found[fixtures[0]][:64] and found[fixture][64:] == bytes([v]),
               f"the registry signature of {fixture} is another one")
    return found[name]


def _select(make_record, chosen):
    """The fixture is the record that make_record builds; chosen is a label."""
    def check(value, output):
        compare(value, {"record": make_record()}, "input")
        kind, data = names.signing_key(read_record(value["record"]))
        expect(data == keys.public_key(chosen), "another key is selected")
        compare(output, {"signing_key": data.hex(), "signing_key_type": keys.RECORD_TYPES[kind]}, "output")
    return check


def _selections(suite):
    def skips():
        return record(entry(SECP_A, _registry_signature(suite, "select-skips-bad-pop")), entry(SECP_B))

    def ignores():
        bad = _registry_signature(suite, "select-ignores-flag")
        return record(entry(SECP_A, bad), {**entry(SECP_B), "verified": False})

    return {
        "select-secp256k1-first": (
            "deterministic", _select(lambda: record(entry(ED_A), entry(SECP_A)), SECP_A)),
        "select-skips-bad-pop": ("deterministic", _select(skips, SECP_B)),
        "select-ignores-flag": ("deterministic", _select(ignores, SECP_B)),
    }


def entry(label, signature=None, did=A):
    """A key entry as the fixtures write it."""
    if signature is None:
        signature = b"" if keys.kind_of(label) == "x25519" else names.prove(did, label)
    return {"type": keys.RECORD_TYPES[keys.kind_of(label)], "key_data": keys.public_key(label).hex(),
            "signature": signature.hex(), "verified": True}


def record(*entries, did=A, active=True, **more):
    return {"did": did, "is_active": active, "keys": list(entries), **more}


def _records(good, bad):
    return lambda: ({"record": good()}, {"record": bad()})


def _high_s(signature):
    s = keys.ecdsa.SECP256K1.n - int.from_bytes(signature[32:64], "big")
    return signature[:32] + keys.int32(s) + bytes([signature[64] ^ 1])


def _wrong_key():
    digest = names.proof_digest(A, keys.public_key(ED_A))
    return names.sign_digest(ED_B, digest)


def _raw_challenge():
    message = names.challenge(A, keys.public_key(ED_A)).encode()
    return keys.sign(ED_A, message)


def _no_eligible(suite):
    def bad():
        first = _registry_signature(suite, "select-no-eligible-key")
        return record(entry(SECP_A, first), entry(ED_A, _raw_challenge()))
    return _records(lambda: record(entry(SECP_A), entry(ED_A)), bad)


def _malformed():
    return record({**entry(SECP_A), "key_data": "04" + "00" * 39}, entry(SECP_B))


def _names_cases():
    size = "06.did-size"
    return {
        f"parse-reject-{name}": Case(size if name == "257-bytes" else "06.did",
                                     lambda good=good, bad=bad: ({"did": good}, {"did": bad}))
        for name, good, bad in PARSE
    }


def setup(suite):
    secp, ed = (lambda: record(entry(SECP_A))), (lambda: record(entry(ED_A)))
    none = "06.no-signing-key"
    suite.run = run
    suite.positives = {
        "parse": ("deterministic", _parse),
        "chain-aliases": ("deterministic", _aliases),
        "canonical-compare": ("deterministic", _compare),
        "pop-ed25519": ("deterministic", _pop("seed_label")),
        "pop-secp256k1": ("deterministic", _pop("scalar_label")),
        **_selections(suite),
        **cards.positives(),
    }
    suite.rejects = _names_cases() | {
        "pop-wrong-did": Case(none, _records(secp, lambda: record(entry(SECP_A, did=B))), "blocked"),
        "pop-wrong-key": Case(none, _records(ed, lambda: record(entry(ED_A, _wrong_key()))), "blocked"),
        "pop-secp256k1-high-s": Case(
            none, _records(secp, lambda: record(entry(SECP_A, _high_s(names.prove(A, SECP_A))))), "blocked"),
        "pop-signed-raw-challenge": Case(
            none, _records(ed, lambda: record(entry(ED_A, _raw_challenge()))), "blocked"),
        "select-no-eligible-key": Case(none, _no_eligible(suite), "blocked"),
        "select-malformed-fails": Case(
            "06.key-decode", _records(lambda: record(entry(SECP_A), entry(SECP_B)), _malformed)),
        "inactive-agent": Case("06.inactive", _records(secp, lambda: record(entry(SECP_A), active=False))),
        **cards.rejects(suite, entry, record),
    }
