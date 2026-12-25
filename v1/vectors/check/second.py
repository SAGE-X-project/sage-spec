"""The reject vectors that break more than one rule.

An implementation that misses the rule that such a vector names can still
refuse it, for the second reason, so the vector does not show the fault. The
checker finds these vectors itself (harness.broken_rules) and reports one
that is not in this list, or that does not belong here any more.

change is another change of a valid input that breaks the named rule alone.
Where it is empty, reason says why there is none.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Second:
    rules: tuple  # the rules that are broken besides the first
    reason: str
    change: str = ""


_DUPLICATE = Second(
    ("02.case-variant",),
    "two equal names are also equal under ASCII case folding, which 02 §2 refuses too")

SECOND = {
    "crypto/ed25519-noncanonical-key": Second(
        ("01.ed25519.equation",),
        "no private key is known for a point with such an encoding, except for points of small "
        "order, which 01 §2 refuses too; so no signature verifies"),
    "crypto/pubkey-off-curve-secp256k1": Second(
        ("01.secp256k1.recovered-key",),
        "the key recovered with v is always a point on the curve, so it never equals this key"),
    "crypto/pubkey-off-curve-p256": Second(
        ("01.p256.equation",),
        "the signature is not one by the changed key",
        "Y = 0, a point of order 2 on another curve, with (r, s) such that r / s mod n is even: "
        "then the key has no part in the equation, and it holds"),
    "crypto/rsa-rejected": Second(
        ("01.key-encoding",),
        "a receiver that knows RSA refuses the key, which is no RSA key; 01 §1 defines no encoding "
        "of an RSA key, so no input is a valid one for every such receiver"),
    "jcs/duplicate-member-top": _DUPLICATE,
    "jcs/duplicate-member-nested": _DUPLICATE,
    "hpke/init-duplicate-member": _DUPLICATE,
    "rfc9421/repeated-label": Second(
        ("03.canonical",),
        "a dictionary keeps the last of two equal labels, so Signature-Input differs from its "
        "serialisation",
        "repeat the member in Signature only"),
    "rfc9421/covers-query-param": Second(
        ("03.component-param",),
        "RFC 9421 §2.2.8 requires the parameter name for @query-param, and 03 §2 refuses it"),
    "rfc9421/req-in-request": Second(
        ("03.coverage",),
        '"@method";req takes the place of "@method", which a request must cover',
        'cover "@method";req after "@method"'),
    "rfc9421/keyid-bad-did": Second(
        ("03.x-sage-did",),
        "X-SAGE-DID still names the DID of the valid keyid",
        "start from a request without X-SAGE-DID"),
    "hpke/resp-ephs-31-bytes": Second(
        ("04.r.ack",),
        "X25519 needs 32 bytes, so no ackTag is right for a shorter ephS"),
    "session/record-35-bytes": Second(
        ("05.open",),
        "35 bytes hold no whole authentication tag, so the record cannot be opened"),
    "did/card-hex-base58-differ": Second(
        ("07.signature", "07.key-registered"),
        "the proof verifies only under the key in publicKeyBase58, so a verifier that reads "
        "publicKeyHex refuses the signature and the key",
        "change publicKeyHex of #key-2, which has no part in the proof"),
    "did/card-vm-other-did": Second(
        ("07.key-entry",),
        "no publicKey entry has that id",
        "give the entry of the proof key the same id"),
    "did/card-vm-not-key-id": Second(
        ("07.key-entry",),
        "no publicKey entry has that id",
        "give the entry of the proof key the same id"),
    "did/card-vm-x25519": Second(
        ("07.signature", "07.key-registered"),
        "the proof is not a signature by the bytes of #key-2, and the record lists them for key "
        "agreement only",
        "give the entry of the proof key the type X25519KeyAgreementKey2019"),
    "transport/created-forms-number": Second(
        ("08.type",),
        "a JSON number is refused by 02 §2 in every signed object, and 08 §1 wants a string",
        "the digits as a string"),
    "transport/header-did-missing": Second(
        ("08.header",),
        "a signature cannot cover a header that is not there, so x-sage-did is missing twice"),
}
