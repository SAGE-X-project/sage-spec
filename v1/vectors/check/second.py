"""The reject vectors that break more than one rule.

An implementation that misses the rule that such a vector names can still
refuse it, for the second reason, so the vector does not show the fault. The
checker finds these vectors itself (harness.broken_rules) and reports one
that is not in this list, or that does not belong here any more.

Either no change breaks the named rule alone, or the row of errata section 11
fixes the change. note then describes a sharper form that the row does not
allow.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Second:
    rules: tuple  # the rules that are broken besides the first
    reason: str
    note: str = ""


_DUPLICATE = Second(
    ("02.case-variant",),
    "two equal names are also equal under ASCII case folding, which 02 §2 refuses too")

_NO_ENTRY = Second(
    ("07.key-entry",),
    "no publicKey entry has that id; the row of errata §11 changes verificationMethod only",
    "the entry of the proof key has the same id, and the card is signed again")

SECOND = {
    "crypto/ed25519-noncanonical-key": Second(
        ("01.ed25519.equation",),
        "no private key is known for a point with such an encoding, except for points of small "
        "order, which 01 §2 refuses too; so no signature verifies"),
    "crypto/pubkey-off-curve-secp256k1": Second(
        ("01.secp256k1.recovered-key",),
        "the key recovered with v is always a point on the curve, so it never equals this key"),
    "crypto/rsa-rejected": Second(
        ("01.key-encoding",),
        "a receiver that knows RSA refuses the key, which is no RSA key; 01 §1 defines no encoding "
        "of an RSA key, so no input is a valid one for every such receiver"),
    "jcs/duplicate-member-top": _DUPLICATE,
    "jcs/duplicate-member-nested": _DUPLICATE,
    "hpke/init-duplicate-member": _DUPLICATE,
    "rfc9421/covers-query-param": Second(
        ("03.component-param",),
        "RFC 9421 §2.2.8 requires the parameter name for @query-param, and 03 §2 refuses it"),
    "hpke/resp-ephs-31-bytes": Second(
        ("04.r.ack",),
        "X25519 needs 32 bytes, so no ackTag is right for a shorter ephS"),
    "session/record-35-bytes": Second(
        ("05.open",),
        "35 bytes hold no whole authentication tag, so the record cannot be opened"),
    "did/card-vm-other-did": _NO_ENTRY,
    "did/card-vm-not-key-id": _NO_ENTRY,
    "did/card-vm-x25519": Second(
        ("07.signature", "07.key-registered"),
        "the proof is not a signature by the bytes of #key-2, and the record lists them for key "
        "agreement only; the row of errata §11 names the X25519 key",
        "the entry of the proof key has the type X25519KeyAgreementKey2019, and the card is signed "
        "again"),
    "transport/created-forms-number": Second(
        ("08.type",),
        "02 §2 refuses a number in every signed object, and 08 §1 wants a string; the row of errata "
        "§11 asks for a number",
        "created holds the digits as a string"),
    "transport/header-did-missing": Second(
        ("08.header",),
        "a signature cannot cover a header that is not there, so x-sage-did is missing twice"),
}

# These break one rule only. Still, a receiver that does not know the rule can
# refuse them, because it cannot process what the rule excludes.
READERS = {
    "crypto/pubkey-off-curve-p256":
        "the signature holds with formulas that double a point with Y = 0 to infinity",
    "rfc9421/component-param-sf":
        "Content-Type is not defined as a structured field, so a receiver that knows ;sf may refuse "
        "it; the row of errata §11 fixes the component. Sharper: cover \"content-digest\";sf after "
        "\"content-digest\"",
}
