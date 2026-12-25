"""Ed25519 (RFC 8032) with the strict verification of 01 §2."""

import hashlib

from rules import require

P = 2**255 - 19
L = 2**252 + 27742317777372353535851937790883648493
D = -121665 * pow(121666, -1, P) % P
SQRT_M1 = pow(2, (P - 1) // 4, P)
IDENTITY = (0, 1, 1, 0)


def add(a, b):
    x1, y1, z1, t1 = a
    x2, y2, z2, t2 = b
    s = (y1 - x1) * (y2 - x2) % P
    r = (y1 + x1) * (y2 + x2) % P
    t = 2 * t1 * t2 * D % P
    z = 2 * z1 * z2 % P
    e, f, g, h = r - s, z - t, z + t, r + s
    return e * f % P, g * h % P, f * g % P, e * h % P


def mul(scalar, point):
    result = IDENTITY
    while scalar:
        if scalar & 1:
            result = add(result, point)
        point = add(point, point)
        scalar >>= 1
    return result


def negate(point):
    x, y, z, t = point
    return -x % P, y, z, -t % P


def is_identity(point):
    return point[0] % P == 0 and (point[1] - point[2]) % P == 0


def encode(point):
    inverse = pow(point[2], -1, P)
    x, y = point[0] * inverse % P, point[1] * inverse % P
    return (y | (x & 1) << 255).to_bytes(32, "little")


def has_canonical_y(data):
    return int.from_bytes(data, "little") & (2**255 - 1) < P


def decode(data):
    """Return the point, or None when the encoding names no curve point."""
    number = int.from_bytes(data, "little")
    sign, y = number >> 255, (number & (2**255 - 1)) % P
    u, v = (y * y - 1) % P, (D * y * y + 1) % P
    x = u * pow(v, 3, P) * pow(u * pow(v, 7, P), (P - 5) // 8, P) % P
    if v * x * x % P == -u % P:
        x = x * SQRT_M1 % P
    if v * x * x % P != u or (x == 0 and sign):
        return None
    if x & 1 != sign:
        x = P - x
    return x, y, 1, x * y % P


BASE = decode((4 * pow(5, -1, P) % P).to_bytes(32, "little"))


def _expand(seed):
    digest = hashlib.sha512(seed).digest()
    scalar = int.from_bytes(digest[:32], "little")
    return scalar & (1 << 254) - 8 | 1 << 254, digest[32:]


def public(seed):
    return encode(mul(_expand(seed)[0], BASE))


def _hash(*parts):
    return int.from_bytes(hashlib.sha512(b"".join(parts)).digest(), "little") % L


def sign(seed, message):
    scalar, prefix = _expand(seed)
    key = encode(mul(scalar, BASE))
    nonce = _hash(prefix, message)
    commitment = encode(mul(nonce, BASE))
    s = (nonce + _hash(commitment, key, message) * scalar) % L
    return commitment + s.to_bytes(32, "little")


def check_key(key):
    require(len(key) == 32, "01.key-encoding")
    require(has_canonical_y(key), "01.ed25519.key-canonical")
    point = decode(key)
    require(point is not None, "01.key-off-curve")
    require(not is_identity(mul(8, point)), "01.ed25519.key-small-order")
    return point


def equation_holds(point, key, message, signature):
    """[S]B = R + [k]A without a cofactor, R compared as bytes."""
    k = _hash(signature[:32], key, message)
    s = int.from_bytes(signature[32:], "little")
    return encode(add(mul(s, BASE), negate(mul(k, point)))) == signature[:32]


def is_well_formed(signature):
    """64 bytes, R the canonical encoding of a point, S less than L."""
    if len(signature) != 64 or int.from_bytes(signature[32:], "little") >= L:
        return False
    return has_canonical_y(signature[:32]) and decode(signature[:32]) is not None


def verify(key, message, signature):
    point = check_key(key)
    require(len(signature) == 64, "01.ed25519.length")
    require(int.from_bytes(signature[32:], "little") < L, "01.ed25519.s-range")
    require(equation_holds(point, key, message, signature), "01.ed25519.equation")
