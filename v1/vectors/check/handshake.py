"""04-hpke.md: strings, combiner, acknowledgement, init and response."""

import re
from datetime import datetime, timedelta, timezone

import codec
import did as names
import envelope as wire
import hpke
import keys
import strictjson
from rules import Reject, refuse, refuse_signature, require
from symmetric import hkdf_expand, hkdf_extract, hmac256, x25519, x25519_public

SUITE, COMBINER = "hpke-base+x25519+hkdf-sha256", "e2e-x25519-hkdf-v1"
TASK = "hpke/complete@v1"
CONTEXT_ID = re.compile(r"[A-Za-z0-9._-]{1,128}")
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
KID = re.compile(r"[\x20-\x7e]{1,128}")
TIME = re.compile(r"(\d{4}-\d\d-\d\d)T(\d\d:\d\d:\d\d)(\.\d+)?(Z|[+-]\d\d:\d\d)", re.ASCII)
INIT_MEMBERS = {"initDid", "respDid", "info", "exportCtx", "nonce", "ts", "enc", "ephC"}
RESPONSE_MEMBERS = {"v", "task", "ctx", "kid", "ephS", "ackTagB64", "ts", "did",
                    "infoHash", "exportCtxHash", "enc", "ephC", "sigB64"}
MAX_INIT, TS_WINDOW = 4 * 1024, timedelta(seconds=120)
BINDS_ORDER = ["info", "export_context", "enc", "eph_c", "eph_s", "init_did", "resp_did"]


def info_string(context_id, init_did, resp_did):
    return (f"sage/hpke-info|v1|suite={SUITE}|combiner={COMBINER}"
            f"|ctx={context_id}|init={init_did}|resp={resp_did}")


def export_context(context_id):
    return f"sage/hpke-export|v1|suite={SUITE}|combiner={COMBINER}|ctx={context_id}"


def combine(context_id, exporter, shared):
    prk = hkdf_extract(export_context(context_id).encode(), exporter + shared)
    return hkdf_expand(prk, b"SAGE-HPKE+E2E-Combiner", 32)


def expand(key, label, length):
    """04 §4: HMAC in counter mode, not RFC 5869."""
    out, counter = b"", 1
    while len(out) < length:
        out += hmac256(key, label + counter.to_bytes(4, "big"))
        counter += 1
    return out[:length]


def ack_tag(seed, context_id, nonce, kid, enc, eph_c, eph_s, init_did, resp_did):
    """04 §5."""
    parts = (info_string(context_id, init_did, resp_did).encode(), export_context(context_id).encode(),
             enc, eph_c, eph_s, init_did.encode(), resp_did.encode())
    transcript = keys.sha256(b"".join(b"\0" + part for part in parts))
    message = b"SAGE-ack-msg|v1|" + b"".join(codec.len16(v.encode()) for v in (context_id, nonce, kid))
    return hmac256(expand(seed, b"SAGE-ack-key-v1", 32), message + transcript)


def init_payload(context_id, init_did, resp_did, nonce, ts, enc, eph_c):
    return {
        "initDid": init_did, "respDid": resp_did,
        "info": info_string(context_id, init_did, resp_did), "exportCtx": export_context(context_id),
        "nonce": nonce, "ts": ts, "enc": codec.b64url(enc), "ephC": codec.b64url(eph_c),
    }


def _public(text, base64_rule, length_rule):
    try:
        data = codec.unb64url(text)
    except ValueError:
        refuse(base64_rule)
        data = codec.lenient64(text)
    require(len(data) == 32, length_rule)
    return data


def parse_timestamp(text):
    """RFC 3339 with an explicit offset; microseconds are enough here."""
    found = TIME.fullmatch(text)
    require(found, "04.ts-form")
    day, clock, fraction, offset = found.groups()
    try:
        moment = datetime.fromisoformat(f"{day}T{clock}{offset.replace('Z', '+00:00')}")
    except ValueError as error:
        raise Reject("04.ts-form") from error
    return moment + timedelta(microseconds=int((fraction or ".0")[1:7].ljust(6, "0")))


def _parse_init(payload):
    require(len(payload) <= MAX_INIT, "04.init-size")
    init = strictjson.read_signed(payload)
    require(init.keys() <= INIT_MEMBERS, "04.init-members")
    require(init.keys() >= INIT_MEMBERS, "04.init-type")
    require(all(isinstance(v, str) for v in init.values()), "04.init-type")
    enc = _public(init["enc"], "04.key-base64", "04.key-length")
    eph_c = _public(init["ephC"], "04.key-base64", "04.key-length")
    require(UUID.fullmatch(init["nonce"]), "04.nonce")
    parse_timestamp(init["ts"])
    return init, enc, eph_c


def _same_did(value, expected, rule):
    try:
        require(names.same(value, expected), rule)
    except Reject as error:
        raise Reject(rule, error.rule) from error


def verify_init(data, own_did, kem_private, resolve, now, stores):
    """The responder's checks of 04 §6, after the envelope of 08 §1."""
    context_id = wire.parse_message(data).get("context_id", "")
    require(CONTEXT_ID.fullmatch(context_id), "04.ctx")
    message = wire.verify_message(data, own_did, resolve, now, stores[0])
    require(message.get("task_id") == TASK, "04.task")
    init, enc, eph_c = _parse_init(codec.unb64(message["payload"]))
    _same_did(init["initDid"], message["did"], "04.init-did")
    _same_did(init["respDid"], own_did, "04.resp-did")
    moment = datetime.fromtimestamp(now, timezone.utc)
    require(parse_timestamp(init["ts"]) >= moment - TS_WINDOW, "04.ts-old")
    require(parse_timestamp(init["ts"]) <= moment + TS_WINDOW, "04.ts-future")
    require(init["info"] == info_string(context_id, init["initDid"], init["respDid"]), "04.info")
    require(init["exportCtx"] == export_context(context_id), "04.export-ctx")
    require(hpke.decapsulate(enc, kem_private) is not None, "04.zero-secret")
    require(any(x25519(bytes(31) + b"\x40", eph_c)), "04.zero-secret")
    stores[1].reserve((context_id, init["nonce"]), "04.replay")
    return init


class Initiator:
    """The state of the agent that sent an init, with fixed ephemeral keys."""

    def __init__(self, context_id, init_did, resp_did, nonce, enc_private, eph_private, kem_public):
        self.context_id, self.init_did, self.resp_did = context_id, init_did, resp_did
        self.nonce, self.eph_private = nonce, eph_private
        self.eph_c = x25519_public(eph_private)
        self.enc, secret = hpke.encapsulate(enc_private, kem_public)
        self.info = info_string(context_id, init_did, resp_did).encode()
        self.export_ctx = export_context(context_id).encode()
        self.exporter = hpke.export(secret, self.info, self.export_ctx)

    def seed(self, eph_s):
        return combine(self.context_id, self.exporter, x25519(self.eph_private, eph_s))

    def ack(self, eph_s, kid):
        return ack_tag(self.seed(eph_s), self.context_id, self.nonce, kid,
                       self.enc, self.eph_c, eph_s, self.init_did, self.resp_did)

    def expected_members(self):
        """(member, value, rule) for the comparisons of 04 §6."""
        return (
            ("v", "v1", "04.r.v"), ("task", TASK, "04.r.task"), ("ctx", self.context_id, "04.r.ctx"),
            ("did", self.resp_did, "04.r.did"), ("enc", codec.b64url(self.enc), "04.r.enc"),
            ("ephC", codec.b64url(self.eph_c), "04.r.ephc"),
            ("infoHash", codec.b64url(keys.sha256(self.info)), "04.r.info-hash"),
            ("exportCtxHash", codec.b64url(keys.sha256(self.export_ctx)), "04.r.export-hash"),
        )

    def verify_response(self, data, responder_key):
        """The initiator's checks, in the order in which 04 §6 lists them."""
        response = strictjson.read_signed(data)
        require(response.keys() <= RESPONSE_MEMBERS, "04.r.members")
        require(response.keys() >= RESPONSE_MEMBERS, "04.r.type")
        require(all(isinstance(v, str) for v in response.values()), "04.r.type")
        for member, value, rule in self.expected_members():
            if member == "did":
                _same_did(response["did"], value, rule)
            else:
                require(response[member] == value, rule)
        require(KID.fullmatch(response["kid"]), "04.r.kid")
        eph_s = _public(response["ephS"], "04.r.ephs", "04.r.ephs")
        self._check_signature(response, responder_key)
        require(any(x25519(self.eph_private, eph_s)), "04.zero-secret")
        expected = codec.b64url(self.ack(eph_s, response["kid"]))
        require(response["ackTagB64"] == expected, "04.r.ack")
        return self.seed(eph_s)

    @staticmethod
    def _check_signature(response, responder_key):
        try:
            signature = codec.unb64url(response["sigB64"])
            keys.verify(*responder_key, response_input(response), signature)
        except (ValueError, Reject) as error:
            refuse_signature("04.r.signature", getattr(error, "rule", None))


def response_input(response):
    return strictjson.canonical(strictjson.without(response, "sigB64"))


def build_response(initiator, eph_s, kid, ts, key_label):
    """The 13 members of 04 §6, signed."""
    response = {member: value for member, value, _ in initiator.expected_members()}
    response |= {"kid": kid, "ephS": codec.b64url(eph_s), "ts": ts,
                 "ackTagB64": codec.b64url(initiator.ack(eph_s, kid))}
    return sign_response(response, key_label)


def sign_response(response, key_label):
    signature = codec.b64url(keys.sign(key_label, response_input(response)))
    return {**response, "sigB64": signature}
