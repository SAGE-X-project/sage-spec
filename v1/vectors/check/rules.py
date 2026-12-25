"""The rejection rules of the specification, one entry per rule.

A verification path refuses an input by raising Reject(rule). The table gives,
for each rule, the places of the text that state it and the code under which
the vector files report it. The places come from the specification. The codes
do not: the specification calls them informative and defines no list, so the
second column records how the files use them.
"""

from contextlib import contextmanager
from dataclasses import dataclass


@dataclass(frozen=True)
class Rule:
    code: str
    refs: tuple
    step: int = 0  # step of 03 §5, where the rule belongs to one


def _r(code, refs, step=0):
    return Rule(code, tuple(r.strip() for r in refs.split(",")), step)


RULES = {
    # 01 Cryptographic primitives
    "01.alg-unknown": _r("algorithm", "E01-02"),
    "01.alg-mismatch": _r("algorithm", "E01-11", 6),
    "01.key-encoding": _r("malformed", "E01-03, E01-14"),
    "01.key-off-curve": _r("malformed", "E01-14"),
    "01.ed25519.key-canonical": _r("non_canonical", "E01-04"),
    "01.ed25519.key-small-order": _r("malformed", "E01-04"),
    "01.ed25519.length": _r("malformed", "E01-04"),
    "01.ed25519.s-range": _r("non_canonical", "E01-04"),
    "01.ed25519.r-canonical": _r("non_canonical", "E01-04"),
    "01.ed25519.r-point": _r("malformed", "E01-04"),
    "01.ed25519.equation": _r("signature", "E01-04"),
    "01.secp256k1.length": _r("malformed", "E01-05"),
    "01.secp256k1.v": _r("non_canonical", "E01-05"),
    "01.secp256k1.range": _r("non_canonical", "E01-05"),
    "01.secp256k1.high-s": _r("non_canonical", "E01-05"),
    "01.secp256k1.r-point": _r("malformed", "E01-05"),
    "01.secp256k1.recovered-key": _r("signature", "E01-05"),
    "01.p256.length": _r("malformed", "E01-06"),
    "01.p256.range": _r("non_canonical", "E01-06"),
    "01.p256.high-s": _r("non_canonical", "E01-06"),
    "01.p256.equation": _r("signature", "E01-06"),
    # 02 Signed JSON
    "02.size": _r("too_large", "E02-06"),
    "02.depth": _r("too_large", "E02-06"),
    "02.count": _r("too_large", "E02-06"),
    "02.bom": _r("malformed", "E02-04"),
    "02.utf8": _r("malformed", "E02-04"),
    "02.syntax": _r("malformed", "E02-04"),
    "02.trailing": _r("malformed", "E02-04"),
    "02.surrogate": _r("malformed", "E02-04"),
    "02.duplicate": _r("duplicate", "E02-02"),
    "02.case-variant": _r("duplicate", "E02-03"),
    "02.number": _r("malformed", "E02-05"),
    # 03 HTTP message signatures, in the order of 03 §5
    "03.size": _r("too_large", "E03-21"),
    "03.unsigned": _r("malformed", "E08-05", 1),
    "03.field-lines": _r("duplicate", "E03-07", 1),
    "03.syntax": _r("malformed", "03 §1", 1),
    "03.label-repeated": _r("duplicate", "E03-06", 1),
    "03.label-count": _r("duplicate", "E03-06", 1),
    "03.label-sets": _r("malformed", "E03-06", 1),
    "03.canonical": _r("non_canonical", "E03-05", 1),
    "03.param-unknown": _r("parameters", "E03-03", 2),
    "03.param-type": _r("parameters", "03 §1", 2),
    "03.param-keyid": _r("parameters", "E03-01", 2),
    "03.param-created": _r("parameters", "E03-02", 2),
    "03.param-nonce": _r("parameters", "E03-10, E03-12", 2),
    "03.component-count": _r("too_large", "E03-21", 2),
    "03.component-name": _r("coverage", "03 §2", 2),
    "03.component-derived": _r("coverage", "E03-08", 2),
    "03.component-param": _r("coverage", "E03-09", 2),
    "03.component-req": _r("coverage", "03 §4", 2),
    "03.component-authority": _r("coverage", "E03-08", 2),
    "03.coverage": _r("coverage", "E03-10", 2),
    "03.keyid": _r("identifier", "E03-14", 3),
    "03.x-sage-did": _r("header_mismatch", "03 §3", 3),
    "03.resolution": _r("resolution", "03 §5", 4),
    "03.stale": _r("stale", "E03-11", 5),
    "03.future": _r("future", "E03-11", 5),
    "03.expired": _r("expired", "E03-11", 5),
    "03.expires-order": _r("expired", "E03-11", 5),
    "03.signature": _r("signature", "03 §5, E03-23, E03-10", 6),
    "03.digest-form": _r("digest", "E03-13", 7),
    "03.digest-value": _r("digest", "E03-13", 7),
    "03.replay": _r("replay", "E03-12", 8),
    # 04 HPKE init, in the order of 04 §6
    "04.ctx": _r("identifier", "E04-05"),
    "04.task": _r("parameters", "04 §6"),
    "04.init-size": _r("too_large", "E04-06"),
    "04.init-members": _r("unknown_member", "E04-06"),
    "04.init-type": _r("malformed", "E04-06"),
    "04.key-length": _r("malformed", "E04-06"),
    "04.key-base64": _r("non_canonical", "E04-06"),
    "04.nonce": _r("identifier", "E04-06"),
    "04.ts-form": _r("malformed", "E04-06"),
    "04.init-did": _r("peer_mismatch", "04 §6, E04-06"),
    "04.resp-did": _r("recipient", "04 §6, E04-06"),
    "04.ts-old": _r("stale", "04 §6"),
    "04.ts-future": _r("future", "04 §6"),
    "04.info": _r("parameters", "04 §6, E04-06"),
    "04.export-ctx": _r("parameters", "04 §6, E04-06"),
    "04.zero-secret": _r("signature", "E04-10"),
    "04.replay": _r("replay", "E04-14"),
    # 04 HPKE response, in the order in which 04 §6 lists the checks
    "04.r.members": _r("unknown_member", "E04-09"),
    "04.r.type": _r("malformed", "E04-09"),
    "04.r.v": _r("parameters", "E04-09"),
    "04.r.task": _r("parameters", "E04-09"),
    "04.r.ctx": _r("parameters", "E04-09"),
    "04.r.did": _r("peer_mismatch", "E04-09"),
    "04.r.enc": _r("parameters", "E04-09"),
    "04.r.ephc": _r("parameters", "E04-09"),
    "04.r.info-hash": _r("parameters", "E04-09"),
    "04.r.export-hash": _r("parameters", "E04-09"),
    "04.r.kid": _r("identifier", "E04-09"),
    "04.r.ephs": _r("malformed", "E04-09"),
    "04.r.signature": _r("signature", "E04-09"),
    "04.r.ack": _r("signature", "E04-09"),
    # 05 Session records
    "05.label": _r("parameters", "E05-02"),
    "05.short": _r("malformed", "E05-07"),
    "05.long": _r("too_large", "E05-08"),
    "05.seq-max": _r("malformed", "E05-09"),
    "05.stale": _r("replay", "E05-11"),
    "05.replay": _r("replay", "E05-11"),
    "05.open": _r("signature", "05 §3, E05-04"),
    # 06 Names, records and keys
    "06.did": _r("identifier", "E06-02"),
    "06.did-size": _r("identifier", "E06-03"),
    "06.inactive": _r("inactive", "06 §3, E07-05"),
    "06.no-signing-key": _r("key_not_eligible", "E06-11, E06-10"),
    "06.no-kem-key": _r("key_not_eligible", "E04-02"),
    "06.key-decode": _r("resolution", "E06-11"),
    # 07 Agent card
    "07.count": _r("too_large", "E02-06"),
    "07.members": _r("malformed", "07 §1"),
    "07.key-encodings": _r("malformed", "E07-03"),
    "07.method": _r("identifier", "E07-04"),
    "07.key-entry": _r("identifier", "E07-04"),
    "07.controller": _r("identifier", "E07-04"),
    "07.types": _r("algorithm", "E07-04"),
    "07.purpose": _r("parameters", "E07-04"),
    "07.signature": _r("signature", "07 §3"),
    "07.key-registered": _r("key_not_eligible", "E07-05"),
    "07.endpoint": _r("peer_mismatch", "E07-06"),
    # 08 Transport envelope
    "08.size": _r("too_large", "E08-10"),
    "08.members": _r("unknown_member", "DP-2"),
    "08.type": _r("malformed", "08 §1"),
    "08.identifier": _r("identifier", "E08-11"),
    "08.role": _r("malformed", "E08-11"),
    "08.metadata": _r("malformed", "E08-11"),
    "08.nonce": _r("malformed", "08 §1"),
    "08.created-form": _r("malformed", "E08-01"),
    "08.base64": _r("non_canonical", "DP-2, 08 §1"),
    "08.recipient": _r("recipient", "E08-01"),
    "08.stale": _r("stale", "E08-01"),
    "08.future": _r("future", "E08-01"),
    "08.signature": _r("signature", "E08-01, E08-03, E02-01, E04-04"),
    "08.replay": _r("replay", "E08-01"),
    "08.r.signature": _r("signature", "E08-02, E08-03"),
    "08.r.did": _r("peer_mismatch", "E08-02"),
    "08.r.request-hash": _r("peer_mismatch", "E08-02"),
    "08.r.message-id": _r("peer_mismatch", "E08-02"),
    "08.r.error": _r("malformed", "E08-09"),
    "08.did-coverage": _r("coverage", "E08-05"),
    "08.endpoint": _r("malformed", "E08-12"),
    "08.header": _r("header_mismatch", "E08-06"),
    "08.meta-header": _r("header_mismatch", "E08-07"),
}

# The signature is well formed, but it is not one by this key over these bytes.
EQUATIONS = ("01.ed25519.equation", "01.secp256k1.recovered-key", "01.p256.equation")


class Reject(Exception):
    """An input is refused by one rule; cause is the inner rule, if any."""

    def __init__(self, rule, cause=None):
        RULES[rule]  # an unknown rule is a fault of the checker
        super().__init__(rule if cause is None else f"{rule} ({cause})")
        self.rule = rule
        self.cause = cause

    @property
    def code(self):
        return RULES[self.rule].code

    @property
    def broken(self):
        """The rule that is broken: for a malformed signature, the inner one."""
        inner = self.cause in RULES and self.cause.startswith("01.") and self.cause not in EQUATIONS
        return self.cause if inner else self.rule


class VectorError(Exception):
    """A vector does not agree with the specification, or is not understood."""


_waived = set()


@contextmanager
def waive(*rules):
    """Act as a receiver that does not know these rules.

    It goes on with the lenient reading of what the rules exclude: it decodes
    the other encoding, takes the first of two labels, or treats a well-formed
    signature as valid. So it shows whether another rule refuses the input.
    """
    _waived.update(rules)
    try:
        yield
    finally:
        _waived.difference_update(rules)


def require(condition, rule):
    if not condition and rule not in _waived:
        raise Reject(rule)


def refuse(rule, cause=None):
    """Refuse, unless the rule is waived; then a lenient reading follows."""
    if rule not in _waived:
        raise Reject(rule, cause)


def passes(rule, cause):
    """A signature that does not verify passes only if it is well formed."""
    return rule in _waived and cause in EQUATIONS


def refuse_signature(rule, cause):
    if not passes(rule, cause):
        raise Reject(rule, cause)


def expect(condition, message):
    if not condition:
        raise VectorError(message)
