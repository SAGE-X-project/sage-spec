"""The session suite: 05-session.md."""

import session
from codec import unhex as H
from harness import Case, compare, shape
from rules import expect

SECRET = {"context_id", "eph_a", "eph_b", "label", "shared_secret"}
PEER = {"seed", "receiver", "record"}


def _local(value):
    """05 §1.2: the seed and the id for an external secret."""
    seed = session.local_seed(value["label"], value["context_id"], H(value["eph_a"]),
                              H(value["eph_b"]), H(value["shared_secret"]))
    return seed, session.session_id(value["label"], seed)


def run(value):
    """A record of a session of 04, after the records in prior; or a seed."""
    if "shared_secret" in value:
        shape(value, SECRET)
        return _local(value)
    shape(value, PEER, {"aad", "prior"})
    expect(value["receiver"] in ("initiator", "responder"), f"unknown receiver {value['receiver']!r}")
    receiver = session.peer_receiver(H(value["seed"]), value["receiver"])
    aad = value.get("aad", "").encode()
    for record in value.get("prior", []):
        receiver.open(H(record), aad)
    return receiver.open(H(value["record"]), aad)


def _seed_and_id(value, output):
    shape(value, SECRET)
    seed, sid = _local(value)
    compare(output, {"seed": seed.hex(), "session_id": sid}, "output")


def _open_all(value, direction, records):
    seed, sid = _local(value)
    receiver = session.Receiver(seed, sid, direction, value["rekey_interval"])
    for number, (record, aad) in enumerate(records):
        plaintext = receiver.open(H(record), aad)
        expect(plaintext == value["plaintext"].encode(), f"record {number}: the plaintext differs")
    return receiver


def _encrypt_decrypt(value, output):
    shape(value, SECRET | {"plaintext", "rekey_interval"})
    shape(output, {"seq0", "seq0_header", "seq256", "seq256_seq"})
    receiver = _open_all(value, "single", [(output["seq0"], b""), (output["seq256"], b"")])
    expect(output["seq0_header"] == output["seq0"][:40], "seq0_header is not seq and nonce")
    expect(output["seq256_seq"] == 256 == receiver.top, "seq256_seq is not the seq of the record")


def _directional(value, output):
    shape(value, SECRET | {"plaintext", "rekey_interval"})
    shape(output, {"aad", "c2s", "with_aad"})
    records = [(output["c2s"], b""), (output["with_aad"], output["aad"].encode())]
    expect(_open_all(value, "c2s", records).top == 1, "the records are not seq 0 and 1")


def _handshake(value, output):
    shape(value, {"seed", "c2s_record", "s2c_record"})
    seed = H(value["seed"])
    sid = session.session_id(session.HANDSHAKE_LABEL, seed)
    found = {name: key.hex() for name, key in session.directional_keys(seed, sid).items()}
    compare(output, {**found, "session_id": sid}, "output")
    session.peer_receiver(seed, "responder").open(H(value["c2s_record"]))
    session.peer_receiver(seed, "initiator").open(H(value["s2c_record"]))


def _plaintext(value, output):
    shape(value, PEER, {"prior"})
    compare(output, {"plaintext": run(value).decode()}, "output")


def _out_of_order(value, output):
    """Generation 1 first, then generation 0: seq 256 before seq 255."""
    seqs = [int(record[:16], 16) for record in value["prior"] + [value["record"]]]
    expect(seqs == [256, 255], f"the records are {seqs}, not 256 and 255")
    _plaintext(value, output)


class _Pairs:
    """Changes to one valid record, the record of replayed-seq."""

    def __init__(self, suite):
        self.suite = suite

    def good(self):
        value = {k: v for k, v in self.suite.input("replayed-seq").items() if k != "prior"}
        expect(value["seed"] == self.suite.input("handshake-seed-and-id")["seed"], "the seed is another one")
        return value

    def change(self, function):
        def pair():
            good = self.good()
            return good, {**good, **function(good)}
        return pair

    def record(self, function):
        return self.change(lambda good: {"record": function(H(good["record"])).hex()})

    def own(self, name, function):
        """For a record that no other vector holds: check it as it is."""
        def pair():
            value = self.suite.input(name)
            return function(value), value
        return pair


def _stale(value):
    seqs = [int(record[:16], 16) for record in value["prior"] + [value["record"]]]
    expect(seqs == [1024, 0], f"the records are {seqs}, not 1024 and 0")
    return {k: v for k, v in value.items() if k != "prior"}


def _shared(pairs):
    def check(value):
        """It is a record under the shared key; the valid one is under c2s."""
        seed, record = H(value["seed"]), H(value["record"])
        sid = session.session_id(session.HANDSHAKE_LABEL, seed)
        text = session.Receiver(seed, sid, "single").open(record)
        key = session.record_key(seed, sid, "c2s", int.from_bytes(record[:8], "big"))
        return {**value, "record": session.seal(key, 0, record[8:20], text).hex()}
    return pairs.own("shared-key-on-peer-session", check)


def _label(suite):
    def pair():
        good = suite.input("seed-and-id")
        return good, {**good, "label": ""}
    return pair


def _flip_last(record):
    return record[:-1] + bytes([record[-1] ^ 1])


def setup(suite):
    pairs = _Pairs(suite)
    suite.run = run
    suite.positives = {
        "seed-and-id": ("deterministic", _seed_and_id),
        "encrypt-decrypt": ("verify", _encrypt_decrypt),
        "directional-with-aad": ("verify", _directional),
        "handshake-seed-and-id": ("deterministic", _handshake),
        "directional-s2c": ("deterministic", _plaintext),
        "generation-boundary-out-of-order": ("deterministic", _out_of_order),
    }
    suite.rejects = {
        "record-35-bytes": Case("05.short", pairs.record(lambda r: r[:35]), "05.open"),
        "tag-bitflip": Case("05.open", pairs.record(_flip_last)),
        "seq-header-changed": Case("05.open", pairs.record(lambda r: r[:7] + b"\1" + r[8:])),
        "aad-changed": Case("05.open", pairs.change(lambda good: {"aad": "aad:message-2"})),
        "replayed-seq": Case("05.replay", pairs.change(lambda good: {"prior": [good["record"]]})),
        "stale-seq": Case("05.stale", pairs.own("stale-seq", _stale)),
        "reflected-record": Case("05.open", pairs.change(lambda good: {"receiver": "initiator"})),
        "shared-key-on-peer-session": Case("05.open", _shared(pairs)),
        "empty-label": Case("05.label", _label(suite)),
    }
