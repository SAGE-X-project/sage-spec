"""The agent card vectors of the did suite: 07-a2a.md."""

import card
import codec
import keys
import strictjson
from harness import Case, compare, shape
from rules import expect

A, B = "did:sage:ethereum:0x" + "1" * 40, "did:sage:ethereum:0x" + "2" * 40
ED_A, SECP_A = "sage-spec/vectors/ed25519/agent-a", "sage-spec/vectors/secp256k1/agent-a"
KEM_A, KEM_B = "sage-spec/vectors/x25519/agent-a", "sage-spec/vectors/x25519/agent-b"
# The description of the cards is not among the inputs of the two positive vectors.
DESCRIPTION = "SAGE test vector agent"
PROOF_CREATED, VERIFY_AT = "2026-09-05T12:00:00Z", 1788609600
INPUTS = {"created", "did", "endpoint", "kem_label", "name"}


def run(value, read_record):
    shape(value, {"card_json", "record", "verify_at"})
    return card.verify_with_record(value["card_json"].encode(), read_record(value["record"]))


def _expected(value, label):
    key_list = [(keys.kind_of(name), keys.public_key(name)) for name in (label, value["kem_label"])]
    return card.build(value["did"], value["name"], DESCRIPTION, value["endpoint"],
                      value["created"], value["created"], key_list)


def _ed25519(value, output):
    """verify: the proof holds, and the signed part follows from the input."""
    shape(value, INPUTS | {"seed_label"})
    shape(output, {"card_json"})
    found, _, _ = card.verify_card(output["card_json"].encode())
    compare(strictjson.without(found, "proof"), _expected(value, value["seed_label"]), "the signed card")


def _secp256k1(value, output):
    shape(value, INPUTS | {"scalar_label", "proof_created"})
    unsigned = _expected(value, value["scalar_label"])
    signed = card.add_proof(unsigned, value["scalar_label"], value["proof_created"])
    text = strictjson.canonical(signed)
    card.verify_card(text)
    compare(output, {"card_json": text.decode(), "signing_input": card.signing_input(signed).decode()},
            "output")


def positives():
    return {
        "a2a-card-proof-ed25519": ("verify", _ed25519),
        "a2a-card-proof-secp256k1": ("deterministic", _secp256k1),
    }


class _Pairs:
    """Changes to the card of a2a-card-proof-ed25519 and to its record."""

    def __init__(self, suite, entry, record):
        self.suite, self.entry, self.record = suite, entry, record

    def base(self):
        return _expected(self.suite.input("a2a-card-proof-ed25519"), ED_A)

    def value(self, signed, record=None):
        endpoint = self.suite.input("a2a-card-proof-ed25519")["endpoint"]
        record = record or self.record(self.entry(ED_A), self.entry(KEM_A), endpoint=endpoint)
        return {"card_json": strictjson.canonical(signed).decode(), "record": record, "verify_at": VERIFY_AT}

    def good(self, start=None):
        base = self.base()
        return self.value(card.add_proof(start(base) if start else base, ED_A, PROOF_CREATED))

    def signed(self, change, start=None):
        """The card is changed, then signed as it is."""
        return lambda: (self.good(start), self.value(card.add_proof(change(self.base()), ED_A, PROOF_CREATED)))

    def after(self, change):
        """The card is signed, then changed."""
        return lambda: (self.good(), self.value(change(card.add_proof(self.base(), ED_A, PROOF_CREATED))))

    def proof(self, **members):
        return self.after(lambda signed: {**signed, "proof": {**signed["proof"], **members}})

    def with_record(self, *labels, endpoint=None, active=True):
        def pair():
            good = self.good()
            entries = [self.entry(label) for label in labels]
            other = self.record(*entries, active=active, endpoint=endpoint or good["record"]["endpoint"])
            return good, {**good, "record": other}
        return pair

    def many_keys(self, count):
        """The added X25519 keys are taken from the vector, which gives no labels."""
        def change(base):
            listed = strictjson.read_signed(
                self.suite.input("card-33-keys")["card_json"].encode())["publicKey"]
            added = [card.key_entry(A, i + 1, "x25519", codec.unhex(listed[i]["publicKeyHex"]))
                     for i in range(2, count)]
            expect(len({key["publicKeyHex"] for key in listed}) == len(listed), "a key is listed twice")
            return {**base, "publicKey": base["publicKey"] + added}
        return change


def _key(number, **members):
    """Change members of the entry #key-<number>; None removes one."""
    def change(base):
        entries = list(base["publicKey"])
        entry = {**entries[number - 1], **members}
        entries[number - 1] = {k: v for k, v in entry.items() if v is not None}
        return {**base, "publicKey": entries}
    return change


def rejects(suite, entry, record):
    pairs = _Pairs(suite, entry, record)
    other_hex = keys.public_key(KEM_B).hex()
    return {
        "card-proof-tampered": Case(
            "07.signature", pairs.after(lambda c: {**c, "name": "another-agent"})),
        "card-hex-base58-differ": Case("07.key-encodings", pairs.signed(_key(2, publicKeyHex=other_hex))),
        "card-hex-missing": Case("07.key-encodings", pairs.signed(_key(2, publicKeyHex=None))),
        "card-vm-other-did": Case("07.method", pairs.proof(verificationMethod=f"{B}#key-1")),
        "card-vm-not-key-id": Case("07.method", pairs.proof(verificationMethod=f"{A}#key-1x")),
        "card-controller-other": Case("07.controller", pairs.signed(_key(1, controller=B))),
        "card-type-mismatch": Case("07.types", pairs.proof(type="EcdsaSecp256k1Signature2019")),
        "card-vm-x25519": Case("07.types", pairs.proof(verificationMethod=f"{A}#key-2")),
        "card-purpose": Case("07.purpose", pairs.proof(proofPurpose="authentication")),
        "card-key-not-registered": Case("07.key-registered", pairs.with_record(SECP_A)),
        "card-agent-inactive": Case("06.inactive", pairs.with_record(ED_A, KEM_A, active=False)),
        "card-endpoint-differs": Case(
            "07.endpoint", pairs.with_record(ED_A, KEM_A, endpoint="https://agent-a.example/new")),
        "card-id-case-variant": Case("02.case-variant", pairs.signed(lambda c: {**c, "Id": B})),
        "card-33-keys": Case(
            "07.count", pairs.signed(pairs.many_keys(33), start=pairs.many_keys(32))),
    }
