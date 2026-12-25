"""05-session.md: key schedule, records, replay window and rotation."""

from keys import sha256
from codec import b64url
from rules import require
from symmetric import aead_open, aead_seal, hkdf_expand, hkdf_extract

HANDSHAKE_LABEL = "sage/hpke+e2e v1"
REKEY_INTERVAL, WINDOW = 256, 1024
MIN_RECORD, MAX_RECORD, MAX_AAD = 36, 16 * 1024 * 1024 + 36, 4096


def session_id(label, seed):
    return b64url(sha256(label.encode() + seed)[:16])


def local_seed(label, context_id, eph_a, eph_b, shared_secret):
    """05 §1.2, the seed from an external secret."""
    require(label, "05.label")
    low, high = sorted((eph_a, eph_b))
    salt = sha256(label.encode() + context_id.encode() + low + high)
    return hkdf_extract(salt, shared_secret)


def _derive(seed, sid, info, length):
    return hkdf_expand(hkdf_extract(sid.encode("ascii"), seed), info, length)


def directional_keys(seed, sid):
    out = _derive(seed, sid, b"sage-directional-keys-v1", 128)
    names = ("c2s_key", "c2s_sign", "s2c_key", "s2c_sign")
    return {name: out[32 * i:32 * i + 32] for i, name in enumerate(names)}


def shared_encrypt_key(seed, sid):
    return _derive(seed, sid, b"sage-session-keys-v1", 64)[:32]


def record_key(seed, sid, direction, seq, interval=REKEY_INTERVAL):
    """05 §5; an interval of 0 (a local value) means no rotation."""
    generation = seq // interval if interval else 0
    if generation:
        info = b"sage-session-rekey-v1" + direction.encode() + generation.to_bytes(8, "big")
        return _derive(seed, sid, info, 32)
    if direction == "single":
        return shared_encrypt_key(seed, sid)
    return directional_keys(seed, sid)[f"{direction}_key"]


def seal(key, seq, nonce, plaintext, aad=b""):
    header = seq.to_bytes(8, "big")
    return header + nonce + aead_seal(key, nonce, plaintext, header + aad)


class Receiver:
    """The receiving half of a session, for one direction."""

    def __init__(self, seed, sid, direction, interval=REKEY_INTERVAL):
        self.seed, self.sid, self.direction = seed, sid, direction
        self.interval, self.top, self.seen = interval, -1, set()

    def open(self, record, aad=b""):
        require(len(record) >= MIN_RECORD, "05.short")
        require(len(record) <= MAX_RECORD and len(aad) <= MAX_AAD, "05.long")
        seq = int.from_bytes(record[:8], "big")
        require(seq != 2**64 - 1, "05.seq-max")
        require(self.top < 0 or seq > self.top - WINDOW, "05.stale")
        require(seq not in self.seen, "05.replay")
        key = record_key(self.seed, self.sid, self.direction, seq, self.interval)
        plaintext = aead_open(key, record[8:20], record[20:], record[:8] + aad)
        require(plaintext is not None, "05.open")
        self.top = max(self.top, seq)
        self.seen.add(seq)
        return plaintext


def peer_receiver(seed, role):
    """A session of 04: the initiator receives s2c, the responder c2s."""
    direction = {"initiator": "s2c", "responder": "c2s"}[role]
    return Receiver(seed, session_id(HANDSHAKE_LABEL, seed), direction)
