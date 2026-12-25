"""ECDSA on secp256k1 and P-256 (SEC 1, RFC 6979), low-S, with recovery."""

import hashlib
import hmac
from dataclasses import dataclass


@dataclass(frozen=True)
class Curve:
    p: int
    a: int
    b: int
    n: int
    g: tuple


SECP256K1 = Curve(
    p=2**256 - 2**32 - 977,
    a=0,
    b=7,
    n=0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141,
    g=(
        0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798,
        0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8,
    ),
)
P256 = Curve(
    p=2**256 - 2**224 + 2**192 + 2**96 - 1,
    a=-3,
    b=0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B,
    n=0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551,
    g=(
        0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296,
        0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5,
    ),
)


def _double(c, point):
    x, y, z = point
    if not y or not z:
        return 0, 1, 0
    yy = y * y % c.p
    s = 4 * x * yy % c.p
    m = (3 * x * x + c.a * pow(z, 4, c.p)) % c.p
    x3 = (m * m - 2 * s) % c.p
    return x3, (m * (s - x3) - 8 * yy * yy) % c.p, 2 * y * z % c.p


def _add(c, a, b):
    if not a[2]:
        return b
    if not b[2]:
        return a
    z1, z2 = a[2] * a[2] % c.p, b[2] * b[2] % c.p
    u1, u2 = a[0] * z2 % c.p, b[0] * z1 % c.p
    s1, s2 = a[1] * z2 * b[2] % c.p, b[1] * z1 * a[2] % c.p
    if u1 == u2:
        return _double(c, a) if s1 == s2 else (0, 1, 0)
    h, r = u2 - u1, s2 - s1
    hh = h * h % c.p
    hhh, v = h * hh % c.p, u1 * hh % c.p
    x3 = (r * r - hhh - 2 * v) % c.p
    return x3, (r * (v - x3) - s1 * hhh) % c.p, h * a[2] * b[2] % c.p


def mul(c, scalar, point):
    """Return scalar * point in affine form, or None for infinity."""
    result, addend = (0, 1, 0), (*point, 1)
    while scalar:
        if scalar & 1:
            result = _add(c, result, addend)
        addend = _double(c, addend)
        scalar >>= 1
    return _affine(c, result)


def _affine(c, point):
    if not point[2]:
        return None
    inverse = pow(point[2], -1, c.p)
    return point[0] * inverse**2 % c.p, point[1] * inverse**3 % c.p


def _sum(c, a, b):
    if a is None or b is None:
        return a or b
    return _affine(c, _add(c, (*a, 1), (*b, 1)))


def on_curve(c, point):
    x, y = point
    return x < c.p and y < c.p and (y * y - x**3 - c.a * x - c.b) % c.p == 0


def lift(c, x, odd):
    """The point with this x and this parity of y, or None."""
    square = (x**3 + c.a * x + c.b) % c.p
    y = pow(square, (c.p + 1) // 4, c.p)
    if x >= c.p or y * y % c.p != square:
        return None
    return x, y if y & 1 == odd else c.p - y


def rfc6979_nonces(c, private, digest):
    """The candidates of RFC 6979 §3.2, with HMAC-SHA-256."""
    reduced = (int.from_bytes(digest, "big") % c.n).to_bytes(32, "big")
    seed = private.to_bytes(32, "big") + reduced
    key, value = b"\0" * 32, b"\1" * 32
    for tag in (b"\0", b"\1"):
        key = hmac.digest(key, value + tag + seed, "sha256")
        value = hmac.digest(key, value, "sha256")
    while True:
        value = hmac.digest(key, value, "sha256")
        candidate = int.from_bytes(value, "big")
        if 1 <= candidate < c.n:
            yield candidate
        key = hmac.digest(key, value + b"\0", "sha256")
        value = hmac.digest(key, value, "sha256")


def sign(c, private, digest):
    """Return (r, s, v) with s in the lower half of the order."""
    e = int.from_bytes(digest, "big")
    for nonce in rfc6979_nonces(c, private, digest):
        x, y = mul(c, nonce, c.g)
        r = x % c.n
        s = pow(nonce, -1, c.n) * (e + r * private) % c.n
        if r and s:
            break
    v = y & 1 | (x >= c.n) << 1
    return (r, c.n - s, v ^ 1) if s > c.n // 2 else (r, s, v)


def verify(c, public, digest, r, s):
    if not (1 <= r < c.n and 1 <= s < c.n):
        return False
    e, w = int.from_bytes(digest, "big"), pow(s, -1, c.n)
    point = _sum(c, mul(c, e * w % c.n, c.g), mul(c, r * w % c.n, public))
    return point is not None and point[0] % c.n == r


def recover(c, digest, r, s, v):
    """The public key for which (r, s) with recovery id v is valid."""
    point = lift(c, r, v & 1)
    if point is None:
        return None
    e, w = int.from_bytes(digest, "big"), pow(r, -1, c.n)
    return _sum(c, mul(c, s * w % c.n, point), mul(c, -e * w % c.n, c.g))


def sha256_sign(c, private, message):
    return sign(c, private, hashlib.sha256(message).digest())
