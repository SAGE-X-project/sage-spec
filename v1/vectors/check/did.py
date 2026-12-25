"""06-did-sage.md: the DID grammar, key proofs and key selection."""

import re

import ed25519
import keys
from rules import Reject, passes, refuse, require

CHAINS = {"ethereum": "ethereum", "eth": "ethereum", "solana": "solana", "sol": "solana"}
IDENTIFIER = re.compile(r"[A-Za-z0-9._~-]+(?::[A-Za-z0-9._~-]+)*")
FRAGMENT = re.compile(r"key-(?:0|[1-9][0-9]*)")
MAX_DID, MAX_KEYID = 256, 289


def parse_chain(name):
    """06 §2: trim, lower-case, then a name or an alias."""
    chain = CHAINS.get(name.strip().lower())
    require(chain, "06.did")
    return chain


def parse(did):
    """Return (chain, identifier) of a DID, or refuse it (06 §1)."""
    require(len(did.encode("utf-8")) <= MAX_DID, "06.did-size")
    parts = did.split(":", 3)
    require(len(parts) == 4 and parts[:2] == ["did", "sage"], "06.did")
    chain = parse_chain(parts[2])
    require(IDENTIFIER.fullmatch(parts[3]), "06.did")
    return chain, parts[3]


def canonical(did):
    chain, identifier = parse(did)
    return f"did:sage:{chain}:{identifier}"


def canonical_form(did):
    """06 §2 on the text alone, for a DID that may break the grammar of §1."""
    parts = did.split(":", 3)
    chain = CHAINS.get(parts[2].strip().lower()) if len(parts) == 4 else None
    return ":".join([*parts[:2], chain, parts[3]]) if chain else did


def same(a, b):
    return canonical(a) == canonical(b)


def split_key_url(url, rule):
    """DID#key-<n>, or a bare DID; everything else breaks the given rule."""
    base, mark, fragment = url.partition("#")
    require(len(url.encode("utf-8")) <= MAX_KEYID, rule)
    require(not mark or FRAGMENT.fullmatch(fragment), rule)
    try:
        parse(base)
    except Reject as error:
        refuse(rule, error.rule)
    return base, fragment


def challenge(did, key_data):
    return f"SAGE-PoP:{did}:{key_data.hex()}"


def proof_digest(did, key_data):
    return keys.sha256(challenge(did, key_data).encode())


def prove(did, label):
    """06 §4: the proof signs the 32-byte digest, without a second hash."""
    digest = proof_digest(did, keys.public_key(label))
    return sign_digest(label, digest)


def sign_digest(label, digest):
    kind = keys.kind_of(label)
    if kind == "ed25519":
        return ed25519.sign(keys.seed_of(label), digest)
    signature = keys.ecdsa.sign(keys.CURVES[kind], keys.private_scalar(label), digest)
    return keys.join_signature(kind, *signature)


def proof_fault(did, kind, key_data, signature):
    """The rule of 01 that the proof of 06 §4 breaks, or None."""
    digest = proof_digest(did, key_data)
    try:
        if kind == "ed25519":
            ed25519.verify(key_data, digest, signature)
        else:
            keys.verify_digest(kind, key_data, digest, signature)
    except Reject as error:
        return error.rule
    return None


def decodes(kind, key_data):
    try:
        keys.check_public(kind, key_data)
    except Reject:
        return False
    return True


def entries(record, kind):
    return [e for e in record["keys"] if e["type"] == keys.RECORD_TYPES[kind]]


def signing_key(record):
    """06 §3.1: the first eligible secp256k1 key, else the first Ed25519 key.

    An entry whose key_data does not decode ends the resolution. Read by the
    letter, 06 §3.1 would skip it, because a proof under a key that does not
    decode is not valid; the vector select-malformed-fails decides (00 §6).
    """
    require(record["is_active"], "06.inactive")
    faults = [None]
    for kind in ("secp256k1", "ed25519"):
        for entry in entries(record, kind):
            require(decodes(kind, entry["key_data"]), "06.key-decode")
            fault = proof_fault(record["did"], kind, entry["key_data"], entry["signature"])
            if not fault or passes("06.no-signing-key", fault):
                return kind, entry["key_data"]
            faults.insert(0, fault)
    raise Reject("06.no-signing-key", faults[0])


def eligible_signing_keys(record):
    return [
        (kind, entry["key_data"])
        for kind in ("secp256k1", "ed25519")
        for entry in entries(record, kind)
        if not proof_fault(record["did"], kind, entry["key_data"], entry["signature"])
    ]


def kem_key(record):
    """04 §3 and 06 §3.1: a dedicated key counts only when it is listed."""
    require(record["is_active"], "06.inactive")
    listed = [e["key_data"] for e in entries(record, "x25519") if len(e["key_data"]) == 32]
    dedicated = record.get("kem_public_key", b"")
    if dedicated:
        require(dedicated in listed, "06.no-kem-key")
        return dedicated
    require(listed, "06.no-kem-key")
    return listed[0]
