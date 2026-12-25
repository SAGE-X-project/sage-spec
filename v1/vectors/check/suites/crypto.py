"""The crypto suite: 01-crypto.md."""

import itertools

import codec
import ecdsa
import ed25519
import keys
from harness import Case, compare, shape
from rules import Reject, expect, refuse

H = codec.unhex
SMALL_ORDER_KEY = "c7176a703d4dd84fba3c0b760d10670f2a2053fa2c39ccc64ec7fd7792ac037a"
NONCANONICAL_KEY = "f0" + "ff" * 30 + "7f"
KIND = {"ed25519-sign": "ed25519", "secp256k1-keccak-sign": "secp256k1", "p256-sha256-sign": "p256"}


def run(value):
    """alg selects the algorithm, then 01 §1 (key) and §2 (signature)."""
    shape(value, {"alg", "message", "public_key", "signature"})
    if value["alg"] not in keys.KINDS:
        refuse("01.alg-unknown")
        raise Reject("01.key-encoding")  # the key is not one of that algorithm
    kind = keys.KINDS[value["alg"]]
    keys.verify(kind, H(value["public_key"]), H(value["message"]), H(value["signature"]))


def _ed25519(value, output):
    shape(value, {"message", "seed_label"})
    label, message = value["seed_label"], H(value["message"])
    public = keys.public_key(label)
    compare(output, {
        "seed": keys.seed_of(label).hex(), "public_key": public.hex(),
        "key_id": keys.key_id("ed25519", public), "signature": keys.sign(label, message).hex(),
    }, "output")


def _secp256k1(value, output):
    shape(value, {"message", "scalar_label"})
    label, message = value["scalar_label"], H(value["message"])
    public, signature = keys.public_key(label), keys.sign(label, message)
    keys.verify("secp256k1", public, message, signature)
    compare(output, {
        "private_scalar": keys.int32(keys.private_scalar(label)).hex(), "public_key": public.hex(),
        "public_key_compressed": keys.compressed(keys.decode_point("secp256k1", public)).hex(),
        "key_id": keys.key_id("secp256k1", public), "ethereum_address": keys.ethereum_address(public),
        "signature": signature.hex(), "signature_rs": signature[:64].hex(), "recovery_id": signature[64],
    }, "output")


def _p256(value, output):
    shape(value, {"message", "scalar_label"})
    shape(output, {"private_scalar", "public_key", "signature"})
    label = value["scalar_label"]
    expect(H(output["private_scalar"]) == keys.int32(keys.private_scalar(label)), "private_scalar differs")
    expect(H(output["public_key"]) == keys.public_key(label), "public_key differs")
    keys.verify("p256", H(output["public_key"]), H(value["message"]), H(output["signature"]))


def _key_id(value, output):
    shape(value, {"public_key"})
    compare(output, {"key_id": keys.key_id("ed25519", H(value["public_key"]))}, "output")


def _key_id_compressed(value, output):
    shape(value, {"public_key_compressed"})
    data = H(value["public_key_compressed"])
    public = keys.uncompressed(keys.decode_point("secp256k1", data))
    compare(output, {"key_id": keys.key_id("secp256k1", data), "public_key": public.hex()}, "output")


def der(signature):
    def integer(data):
        data = data.lstrip(b"\0") or b"\0"
        data = b"\0" * (data[0] >> 7) + data
        return b"\x02" + bytes([len(data)]) + data

    body = integer(signature[:32]) + integer(signature[32:64])
    return b"\x30" + bytes([len(body)]) + body


def _high_s(order):
    def change(signature):
        s = order - int.from_bytes(signature[32:64], "big")
        return signature[:32] + keys.int32(s) + bytes(v ^ 1 for v in signature[64:])
    return change


def _add_order(signature):
    s = int.from_bytes(signature[32:], "little") + ed25519.L
    return signature[:32] + s.to_bytes(32, "little")


def _small_order_facts(message, signature):
    """The point has order 8, and both forms of the equation accept."""
    key = H(SMALL_ORDER_KEY)
    point, r = ed25519.decode(key), ed25519.decode(signature[:32])
    expect(not ed25519.is_identity(ed25519.mul(4, point)), "the key is not of order 8")
    expect(ed25519.equation_holds(point, key, message, signature), "the cofactorless equation refuses it")
    expect(r is not None and ed25519.is_identity(ed25519.mul(8, r)) and not any(signature[32:]),
           "the cofactored equation refuses it")


def _noncanonical_facts():
    key = H(NONCANONICAL_KEY)
    expect(not ed25519.has_canonical_y(key), "y is less than p")
    point = ed25519.decode(key)
    expect(point and not ed25519.is_identity(ed25519.mul(8, point)), "no point, or one of small order")


def _keyless_signature(message):
    """A signature that holds for every key of order 2, without a private key.

    With s = e / k, the point e/s G is k G, whose x is r. The part r/s Q of
    the key Q is the point at infinity when r/s mod n is even.
    """
    n, digest = ecdsa.P256.n, keys.sha256(message)
    for number in itertools.count(1):
        seed = keys.seed_of(f"sage-spec/vectors/p256/off-curve-nonce-{number}")
        nonce = int.from_bytes(seed, "big") % n
        r = ecdsa.mul(ecdsa.P256, nonce, ecdsa.P256.g)[0] % n
        s = int.from_bytes(digest, "big") * pow(nonce, -1, n) % n
        s = min(s, n - s)
        if r * pow(s, -1, n) % n % 2 == 0:
            return keys.int32(r) + keys.int32(s)


class _Pairs:
    def __init__(self, suite):
        self.suite = suite

    def valid(self, name):
        value, output = self.suite.input(name), self.suite.output(name)
        return {"alg": keys.ALGORITHMS[KIND[name]], "message": value["message"],
                "public_key": output["public_key"], "signature": output["signature"]}

    def signature(self, name, change):
        def pair():
            good = self.valid(name)
            return good, {**good, "signature": change(H(good["signature"])).hex()}
        return pair

    def off_curve_secp256k1(self):
        good = self.valid("secp256k1-keccak-sign")
        key = H(good["public_key"])
        return good, {**good, "public_key": (key[:-1] + bytes([key[-1] ^ 1])).hex()}

    def off_curve_p256(self):
        """Y = 0: a point of order 2 on the curve with another b."""
        good = self.valid("p256-sha256-sign")
        key = H(good["public_key"])[:33] + bytes(32)
        signature = _keyless_signature(H(good["message"]))
        return good, {**good, "public_key": key.hex(), "signature": signature.hex()}

    def rsa(self):
        good = self.valid("ed25519-sign")
        return good, {**good, "alg": "rsa-pss-sha256"}

    def small_order(self):
        good = self.valid("ed25519-sign")
        _small_order_facts(H(good["message"]), bytes(64))
        return good, {**good, "public_key": SMALL_ORDER_KEY, "signature": bytes(64).hex()}

    def noncanonical(self):
        _noncanonical_facts()
        good = self.valid("ed25519-sign")
        return good, {**good, "public_key": NONCANONICAL_KEY}


def setup(suite):
    pairs = _Pairs(suite)
    ed, secp, p256 = KIND
    suite.run = run
    suite.positives = {
        ed: ("deterministic", _ed25519),
        secp: ("deterministic", _secp256k1),
        p256: ("verify", _p256),
        "key-id": ("deterministic", _key_id),
        "key-id-secp256k1-from-compressed": ("deterministic", _key_id_compressed),
    }
    suite.rejects = {
        "ed25519-s-not-reduced": Case("01.ed25519.s-range", pairs.signature(ed, _add_order)),
        "ed25519-small-order-key": Case("01.ed25519.key-small-order", pairs.small_order),
        "ed25519-noncanonical-key": Case("01.ed25519.key-canonical", pairs.noncanonical),
        "secp256k1-high-s": Case(
            "01.secp256k1.high-s", pairs.signature(secp, _high_s(ecdsa.SECP256K1.n))),
        "secp256k1-64-byte": Case("01.secp256k1.length", pairs.signature(secp, lambda s: s[:64])),
        "secp256k1-der": Case("01.secp256k1.length", pairs.signature(secp, der)),
        "secp256k1-wrong-v": Case(
            "01.secp256k1.recovered-key", pairs.signature(secp, lambda s: s[:64] + bytes([s[64] ^ 1]))),
        "secp256k1-v-27": Case(
            "01.secp256k1.v", pairs.signature(secp, lambda s: s[:64] + bytes([s[64] + 27]))),
        "p256-high-s": Case("01.p256.high-s", pairs.signature(p256, _high_s(ecdsa.P256.n))),
        "p256-der": Case("01.p256.length", pairs.signature(p256, der)),
        "pubkey-off-curve-secp256k1": Case("01.key-off-curve", pairs.off_curve_secp256k1),
        "pubkey-off-curve-p256": Case("01.key-off-curve", pairs.off_curve_p256),
        "rsa-rejected": Case("01.alg-unknown", pairs.rsa),
    }
