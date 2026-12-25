"""01-crypto.md: keys, the signature algorithms, and the test keys.

A test key is SHA-256(label) (vectors/README.md). The kind of key is the part
of the label after "sage-spec/vectors/".
"""

import hashlib

import ecdsa
import ed25519
from codec import der_signature
from rules import Reject, VectorError, refuse, require
from symmetric import keccak256, x25519_public

ALGORITHMS = {"ed25519": "ed25519", "secp256k1": "es256k", "p256": "ecdsa-p256-sha256"}
KINDS = {alg: kind for kind, alg in ALGORITHMS.items()}
RECORD_TYPES = {"secp256k1": 0, "ed25519": 1, "x25519": 2}
CURVES = {"secp256k1": ecdsa.SECP256K1, "p256": ecdsa.P256}


def sha256(data):
    return hashlib.sha256(data).digest()


def seed_of(label):
    return sha256(label.encode("ascii"))


def kind_of(label):
    parts = label.split("/")
    if parts[:2] != ["sage-spec", "vectors"] or parts[2] not in (*ALGORITHMS, "x25519"):
        raise VectorError(f"label {label!r} does not name a kind of key")
    return parts[2]


def int32(value):
    return value.to_bytes(32, "big")


def private_scalar(label):
    kind = kind_of(label)
    value = int.from_bytes(seed_of(label), "big")
    return value % ecdsa.P256.n if kind == "p256" else value


def uncompressed(point):
    return b"\x04" + int32(point[0]) + int32(point[1])


def compressed(point):
    return bytes([2 + (point[1] & 1)]) + int32(point[0])


def public_key(label):
    kind = kind_of(label)
    if kind == "ed25519":
        return ed25519.public(seed_of(label))
    if kind == "x25519":
        return x25519_public(seed_of(label))
    curve = CURVES[kind]
    return uncompressed(ecdsa.mul(curve, private_scalar(label), curve.g))


def join_signature(kind, r, s, v):
    return int32(r) + int32(s) + (bytes([v]) if kind == "secp256k1" else b"")


def sign(label, message):
    """A signature in the convention of 01 §2 for the kind of key."""
    kind = kind_of(label)
    if kind == "ed25519":
        return ed25519.sign(seed_of(label), message)
    digest = keccak256(message) if kind == "secp256k1" else sha256(message)
    return join_signature(kind, *ecdsa.sign(CURVES[kind], private_scalar(label), digest))


def decode_point(kind, data):
    """A SEC1 point; secp256k1 may also be compressed or bare X || Y (01 §1)."""
    curve = CURVES[kind]
    if kind == "secp256k1" and len(data) == 33 and data[0] in (2, 3):
        point = ecdsa.lift(curve, int.from_bytes(data[1:], "big"), data[0] & 1)
        require(point is not None, "01.key-off-curve")
        return point
    if kind == "secp256k1" and len(data) == 64:
        data = b"\x04" + data
    require(len(data) == 65 and data[0] == 4, "01.key-encoding")
    point = int.from_bytes(data[1:33], "big"), int.from_bytes(data[33:], "big")
    require(ecdsa.on_curve(curve, point), "01.key-off-curve")
    return point


def check_public(kind, data):
    """Refuse a public key that 01 §1 and §2 do not allow."""
    if kind == "ed25519":
        ed25519.check_key(data)
    elif kind == "x25519":
        require(len(data) == 32, "01.key-encoding")
    else:
        decode_point(kind, data)


def _raw_signature(kind, signature):
    """r || s, and v for secp256k1. The lenient reading: DER, no v, v + 27."""
    if len(signature) != (65 if kind == "secp256k1" else 64):
        refuse(f"01.{kind}.length")
        raw = signature if len(signature) == 64 else der_signature(signature)
        if raw is None:
            raise Reject(f"01.{kind}.length")
        return raw, None
    if kind == "secp256k1" and signature[64] not in (0, 1):
        refuse("01.secp256k1.v")
        return signature[:64], signature[64] - 27 & 1
    return signature[:64], signature[64] if kind == "secp256k1" else None


def _split_signature(kind, signature):
    curve = CURVES[kind]
    signature, v = _raw_signature(kind, signature)
    r, s = int.from_bytes(signature[:32], "big"), int.from_bytes(signature[32:64], "big")
    require(1 <= r < curve.n and 1 <= s < curve.n, f"01.{kind}.range")
    require(s <= curve.n // 2, f"01.{kind}.high-s")
    return r, s, v


def verify_digest(kind, public, digest, signature):
    """ECDSA over a 32-byte digest, one accepted encoding (01 §2)."""
    point = decode_point(kind, public)
    r, s, v = _split_signature(kind, signature)
    if v is None:
        equation = "01.p256.equation" if kind == "p256" else "01.secp256k1.recovered-key"
        require(ecdsa.verify(CURVES[kind], point, digest, r, s), equation)
        return
    require(ecdsa.lift(ecdsa.SECP256K1, r, v) is not None, "01.secp256k1.r-point")
    found = ecdsa.recover(ecdsa.SECP256K1, digest, r, s, v)
    require(found == point, "01.secp256k1.recovered-key")


def verify(kind, public, message, signature):
    """The single verification of 01 §2 for this kind of key."""
    if kind == "ed25519":
        ed25519.verify(public, message, signature)
    elif kind == "secp256k1":
        verify_digest(kind, public, keccak256(message), signature)
    elif kind == "p256":
        verify_digest(kind, public, sha256(message), signature)
    else:
        raise Reject("01.alg-unknown")


def key_id(kind, public):
    """01 §4: over the canonical encoding of the key."""
    if kind == "secp256k1":
        public = uncompressed(decode_point(kind, public))
    return sha256(public)[:8].hex()


def ethereum_address(public):
    return "0x" + keccak256(public[1:])[12:].hex()
