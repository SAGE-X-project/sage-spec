"""Keccak-256, ChaCha20-Poly1305 (RFC 8439), HKDF (RFC 5869), X25519 (RFC 7748)."""

import hmac
import struct

MASK = 2**64 - 1
P25519 = 2**255 - 19


def _round_constants():
    state, constants = 1, []
    for _ in range(24):
        value = 0
        for j in range(7):
            if state & 1:
                value |= 1 << (1 << j) - 1
            state = state << 1 ^ (0x171 if state & 0x80 else 0)
        constants.append(value)
    return constants


ROUND_CONSTANTS = _round_constants()


def _rotate(value, count):
    return (value << count | value >> 64 - count) & MASK if count else value


def _permute(a):
    for constant in ROUND_CONSTANTS:
        c = [a[x] ^ a[x + 5] ^ a[x + 10] ^ a[x + 15] ^ a[x + 20] for x in range(5)]
        d = [c[(x - 1) % 5] ^ _rotate(c[(x + 1) % 5], 1) for x in range(5)]
        a = [a[i] ^ d[i % 5] for i in range(25)]
        x, y, current = 1, 0, a[1]
        for t in range(24):
            x, y = y, (2 * x + 3 * y) % 5
            current, a[x + 5 * y] = a[x + 5 * y], _rotate(current, (t + 1) * (t + 2) // 2 % 64)
        for y in range(0, 25, 5):
            row = a[y:y + 5]
            for x in range(5):
                a[y + x] = row[x] ^ (~row[(x + 1) % 5] & MASK & row[(x + 2) % 5])
        a[0] ^= constant
    return a


def keccak256(data, suffix=0x01):
    """The original Keccak padding; suffix 0x06 gives SHA3-256."""
    rate = 136
    padded = bytearray(data) + bytes([suffix]) + bytes(-(len(data) + 1) % rate)
    padded[-1] |= 0x80
    state = [0] * 25
    for start in range(0, len(padded), rate):
        for i, word in enumerate(struct.unpack_from("<17Q", padded, start)):
            state[i] ^= word
        state = _permute(state)
    return struct.pack("<4Q", *state[:4])


def _quarter(s, a, b, c, d):
    for first, second in ((16, 12), (8, 7)):
        s[a] = s[a] + s[b] & 0xFFFFFFFF
        s[d] = _rotate32(s[d] ^ s[a], first)
        s[c] = s[c] + s[d] & 0xFFFFFFFF
        s[b] = _rotate32(s[b] ^ s[c], second)


def _rotate32(value, count):
    return (value << count | value >> 32 - count) & 0xFFFFFFFF


def _chacha_block(key, counter, nonce):
    start = list(struct.unpack("<16I", b"expand 32-byte k" + key + struct.pack("<I", counter) + nonce))
    s = start[:]
    for _ in range(10):
        for i in range(4):
            _quarter(s, i, i + 4, i + 8, i + 12)
        for i in range(4):
            _quarter(s, i, 4 + (i + 1) % 4, 8 + (i + 2) % 4, 12 + (i + 3) % 4)
    return struct.pack("<16I", *(x + y & 0xFFFFFFFF for x, y in zip(s, start)))


def _chacha_xor(key, nonce, data):
    out = bytearray()
    for i in range(0, len(data), 64):
        block = _chacha_block(key, 1 + i // 64, nonce)
        out += bytes(x ^ y for x, y in zip(data[i:i + 64], block))
    return bytes(out)


def _pad16(data):
    return data + bytes(-len(data) % 16)


def _poly1305(key, message):
    r = int.from_bytes(key[:16], "little") & 0x0FFFFFFC0FFFFFFC0FFFFFFC0FFFFFFF
    total = 0
    for i in range(0, len(message), 16):
        total = (total + int.from_bytes(message[i:i + 16] + b"\1", "little")) * r % (2**130 - 5)
    return (total + int.from_bytes(key[16:], "little") & 2**128 - 1).to_bytes(16, "little")


def _aead_tag(key, nonce, aad, ciphertext):
    lengths = struct.pack("<QQ", len(aad), len(ciphertext))
    return _poly1305(_chacha_block(key, 0, nonce)[:32], _pad16(aad) + _pad16(ciphertext) + lengths)


def aead_seal(key, nonce, plaintext, aad):
    ciphertext = _chacha_xor(key, nonce, plaintext)
    return ciphertext + _aead_tag(key, nonce, aad, ciphertext)


def aead_open(key, nonce, sealed, aad):
    """The plaintext, or None when the tag does not match."""
    ciphertext, tag = sealed[:-16], sealed[-16:]
    if not hmac.compare_digest(tag, _aead_tag(key, nonce, aad, ciphertext)):
        return None
    return _chacha_xor(key, nonce, ciphertext)


def hmac256(key, message):
    return hmac.digest(key, message, "sha256")


def hkdf_extract(salt, ikm):
    return hmac256(salt or bytes(32), ikm)


def hkdf_expand(prk, info, length):
    out, block, counter = b"", b"", 1
    while len(out) < length:
        block = hmac256(prk, block + info + bytes([counter]))
        out += block
        counter += 1
    return out[:length]


def x25519(scalar, u):
    """RFC 7748 §5; an all-zero result is returned, not refused."""
    k = int.from_bytes(scalar, "little") & (1 << 254) - 8 | 1 << 254
    x1 = int.from_bytes(u, "little") & (1 << 255) - 1
    x2, z2, x3, z3, swap, p = 1, 0, x1, 1, 0, P25519
    for t in range(254, -1, -1):
        bit = k >> t & 1
        if swap ^ bit:
            x2, x3, z2, z3 = x3, x2, z3, z2
        swap = bit
        a, b, c, d = x2 + z2, x2 - z2, x3 + z3, x3 - z3
        aa, bb, da, cb = a * a % p, b * b % p, d * a % p, c * b % p
        e = aa - bb
        x3, z3 = (da + cb) ** 2 % p, x1 * (da - cb) ** 2 % p
        x2, z2 = aa * bb % p, e * (aa + 121665 * e) % p
    if swap:
        x2, z2 = x3, z3
    return (x2 * pow(z2, p - 2, p) % p).to_bytes(32, "little")


def x25519_public(scalar):
    return x25519(scalar, (9).to_bytes(32, "little"))
