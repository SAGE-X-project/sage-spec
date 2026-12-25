"""The hpke suite: 04-hpke.md, with the init inside its WireMessage."""

import base64
import json

import did as names
import ed25519
import envelope as wire
import handshake
import hpke
import keys
import strictjson
from codec import b64url, unb64url, unhex as H
from handshake import Initiator
from harness import Case, compare, shape
from httpsig import Replay
from rules import expect
from suites import did as records
from symmetric import x25519, x25519_public

INIT = {"envelope", "kem_label", "key_label", "recipient", "verify_at"}
PEERS = {"context_id", "enc_label", "eph_c_label", "init_did", "kem_label", "key_label", "nonce", "resp_did"}
C = "did:sage:ethereum:0x" + "3" * 40
LOW_ORDER = H("e0eb7a7c3b41b8ae1656e3faf19fc46ada098deb9c32b1fd866205165f49b800")
SECOND_NONCE = "8e3f1d2c-5b9a-4a6f-8d4e-2b3c4d5e6f70"
SHORT_EPH_S = "b23c25b8b91cbcd04f7c236da405c963e4ee99eebb08399a67cfb67e0326b6"


def resolver(label):
    key = keys.kind_of(label), keys.public_key(label)
    return lambda did: key


def initiator(value):
    """The agent that sent the init, whose ephemeral keys are the labels."""
    return Initiator(value["context_id"], value["init_did"], value["resp_did"], value["nonce"],
                     keys.seed_of(value["enc_label"]), keys.seed_of(value["eph_c_label"]),
                     keys.public_key(value["kem_label"]))


def run(value):
    if "record" in value:
        shape(value, {"record"})
        return names.kem_key(records.read_record(value["record"]))
    if "response" in value:
        shape(value, PEERS | {"response"})
        key = keys.kind_of(value["key_label"]), keys.public_key(value["key_label"])
        return initiator(value).verify_response(value["response"].encode(), key)
    shape(value, INIT, {"prior"})
    stores, resolve = (Replay(), Replay()), resolver(value["key_label"])
    kem = keys.seed_of(value["kem_label"])
    for text in [*value.get("prior", []), value["envelope"]]:
        handshake.verify_init(text.encode(), value["recipient"], kem, resolve, value["verify_at"], stores)
    return None


def _strings(value, output):
    shape(value, {"context_id", "init_did", "resp_did"})
    info = handshake.info_string(value["context_id"], value["init_did"], value["resp_did"])
    context = handshake.export_context(value["context_id"])
    compare(output, {
        "info": info, "info_hex": info.encode().hex(), "info_sha256": keys.sha256(info.encode()).hex(),
        "export_context": context, "export_context_hex": context.encode().hex(),
        "export_context_sha256": keys.sha256(context.encode()).hex()}, "output")


def _agreement(value, output):
    shape(value, {"init_label", "resp_label"})
    private = {role: keys.seed_of(value[f"{role}_label"]) for role in ("init", "resp")}
    public = {role: x25519_public(scalar) for role, scalar in private.items()}
    shared = x25519(private["init"], public["resp"])
    expect(shared == x25519(private["resp"], public["init"]), "the two sides differ")
    compare(output, {
        "init_private": private["init"].hex(), "resp_private": private["resp"].hex(),
        "init_public": public["init"].hex(), "resp_public": public["resp"].hex(),
        "shared_secret": shared.hex()}, "output")


def _combine(value, output):
    shape(value, {"context_id", "exporter_hpke", "ss_e2e"})
    seed = handshake.combine(value["context_id"], H(value["exporter_hpke"]), H(value["ss_e2e"]))
    context = handshake.export_context(value["context_id"])
    compare(output, {"seed": seed.hex(), "export_context_hex": context.encode().hex()}, "output")


def _traffic(value, output):
    shape(value, {"seed"})
    labels = {"c2s_key": (b"SAGE-c2s:key", 32), "c2s_iv": (b"SAGE-c2s:iv", 12),
              "s2c_key": (b"SAGE-s2c:key", 32), "s2c_iv": (b"SAGE-s2c:iv", 12),
              "channel_binding": (b"SAGE-cb-v1", 32)}
    seed = H(value["seed"])
    compare(output, {name: handshake.expand(seed, *args).hex() for name, args in labels.items()}, "output")


def _ack(value, output):
    shape(value, {"context_id", "enc", "eph_c", "eph_s", "init_did", "kid", "nonce", "resp_did", "seed"})
    tag = handshake.ack_tag(
        H(value["seed"]), value["context_id"], value["nonce"], value["kid"], H(value["enc"]),
        H(value["eph_c"]), H(value["eph_s"]), value["init_did"], value["resp_did"])
    compare(output, {"ack_tag": tag.hex(), "binds_order": handshake.BINDS_ORDER}, "output")


def _roundtrip(value, output):
    shape(value, {"context_id", "init_did", "resp_did", "resp_label"})
    shape(output, {"enc", "exporter", "resp_public"})
    private = keys.seed_of(value["resp_label"])
    info = handshake.info_string(value["context_id"], value["init_did"], value["resp_did"])
    secret = hpke.decapsulate(H(output["enc"]), private)
    exporter = hpke.export(secret, info.encode(), handshake.export_context(value["context_id"]).encode())
    expect(x25519_public(private).hex() == output["resp_public"], "resp_public differs")
    expect(exporter.hex() == output["exporter"], "exporter differs")


def init_parts(value):
    """The payload object and the unsigned envelope of init-object."""
    shape(value, {"context_id", "created", "enc_label", "eph_c_label", "id", "init_did", "kem_label",
                  "key_label", "nonce", "resp_did", "ts", "wire_nonce"})
    payload = handshake.init_payload(
        value["context_id"], value["init_did"], value["resp_did"], value["nonce"], value["ts"],
        x25519_public(keys.seed_of(value["enc_label"])), x25519_public(keys.seed_of(value["eph_c_label"])))
    message = {"id": value["id"], "context_id": value["context_id"], "task_id": handshake.TASK,
               "did": value["init_did"], "recipient": value["resp_did"],
               "created": wire.format_time(value["created"]), "nonce": value["wire_nonce"]}
    return payload, message


def with_payload(message, data):
    return {**message, "payload": base64.b64encode(data).decode()}


def _init_object(suite, value, output):
    """The text of the payload is its JCS form; the specification leaves it open.

    enc does not depend on kem_label, so that label is compared with the one of
    response-envelope, which answers this init.
    """
    answered = suite.input("response-envelope")
    for member in PEERS - {"key_label"}:
        expect(value[member] == answered[member], f"{member} is not that of response-envelope")
    payload, message = init_parts(value)
    data = strictjson.canonical(payload)
    signed = wire.sign(wire.REQUEST_LABEL, value["key_label"], with_payload(message, data))
    compare(output, {"payload": data.decode(), "envelope": wire.text(signed),
                     "signature": signed["signature"]}, "output")
    run(_received(value, signed))


def _received(value, signed):
    return {"envelope": wire.text(signed), "kem_label": value["kem_label"], "key_label": value["key_label"],
            "recipient": value["resp_did"], "verify_at": value["created"]}


def _build_response(value):
    """The response for the inputs; eph_s takes the place of its label."""
    eph_s = value.get("eph_s") or x25519_public(keys.seed_of(value["eph_s_label"]))
    side = initiator(value)
    return side, eph_s, handshake.build_response(side, eph_s, value["kid"], value["ts"], value["key_label"])


def _response(value, output):
    shape(value, PEERS | {"eph_s_label", "kid", "ts"})
    side, eph_s, response = _build_response(value)
    text = strictjson.canonical(response)
    compare(output, {"eph_s": eph_s.hex(), "response": text.decode(), "seed": side.seed(eph_s).hex(),
                     "sig_b64": response["sigB64"]}, "output")
    secret = hpke.decapsulate(side.enc, keys.seed_of(value["kem_label"]))
    expect(hpke.export(secret, side.info, side.export_ctx) == side.exporter, "the responder differs")
    run(_answered(value, response))


def _answered(value, response):
    kept = {member: value[member] for member in PEERS}
    return {**kept, "response": strictjson.canonical(response).decode()}


class _Pairs:
    def __init__(self, suite):
        self.suite = suite

    def init(self, payload=None, message=None, start=None, data=strictjson.canonical, sign=wire.sign):
        """Change the payload object or the envelope, then sign as it is."""
        def make(change_payload, change_message, encode, signer):
            value = self.suite.input("init-object")
            inner, outer = init_parts(value)
            inner = {**inner, **(change_payload(inner) if change_payload else {})}
            outer = {**outer, **(change_message or {})}
            signed = signer(wire.REQUEST_LABEL, value["key_label"], with_payload(outer, encode(inner)))
            return _received(value, signed)
        return lambda: (make(start, None, strictjson.canonical, wire.sign), make(payload, message, data, sign))

    def replay(self):
        first, second = self.init(message={"nonce": SECOND_NONCE})()
        return second, {**second, "prior": [first["envelope"]]}

    def response(self, **members):
        """Change one member of the response, then sign it as it is."""
        def make():
            value = self.suite.input("response-envelope")
            _, _, response = _build_response(value)
            changed = {name: new(response.get(name)) if callable(new) else new
                       for name, new in members.items()}
            bad = handshake.sign_response({**response, **changed}, value["key_label"])
            return _answered(value, response), _answered(value, bad)
        return make

    def rebuilt(self, start=None, **members):
        """Change one input of the response: ackTagB64 is computed with it."""
        def make():
            value = self.suite.input("response-envelope")
            good = _build_response({**value, **(start or {})})[2]
            return _answered(value, good), _answered(value, _build_response({**value, **members})[2])
        return make

    def other_signature(self):
        """The signature is a valid one, over the response with a later ts."""
        value = self.suite.input("response-envelope")
        _, _, response = _build_response(value)
        later = handshake.sign_response({**response, "ts": _one_second_later(response["ts"])}, value["key_label"])
        return _answered(value, response), _answered(value, {**response, "sigB64": later["sigB64"]})


def flip(text):
    """The lowest bit of the first byte."""
    data = base64.urlsafe_b64decode(text + "==")
    return b64url(bytes([data[0] ^ 1]) + data[1:])


def _one_second_later(text):
    """The seconds of a ts that are not 59."""
    second = int(text[17:19]) + 1
    expect(second < 60, "ts is in the last second of a minute")
    return f"{text[:17]}{second:02}{text[19:]}"


def _well_formed_signature(value):
    """Only the equation fails: a malformed signature would break a second rule."""
    signature = unb64url(json.loads(value["response"])["sigB64"])
    expect(ed25519.is_well_formed(signature), "sigB64 is no well-formed signature")


def _sign_payload_only(label, key_label, message):
    """The draft.1 form: the signature is over the payload bytes."""
    signature = keys.sign(key_label, base64.b64decode(message["payload"]))
    return {**message, "signature": base64.b64encode(signature).decode()}


def _strings_for(context_id=None, init_did=None, resp_did=None, only=None):
    """info and exportCtx for other values, together with the members that name them."""
    def change(init):
        ctx = context_id or init["exportCtx"].rpartition("|ctx=")[2]
        first, second = init_did or init["initDid"], resp_did or init["respDid"]
        out = {"initDid": first, "respDid": second, "info": handshake.info_string(ctx, first, second),
               "exportCtx": handshake.export_context(ctx)}
        return {only: out[only]} if only else out
    return change


def _set(name, change):
    return lambda init: {name: change(init.get(name)) if callable(change) else change}


def _twice(init):
    return b'{"nonce":"' + init["nonce"].encode() + b'",' + strictjson.canonical(init)[1:]


def _init_cases(pairs):
    init, set_ts = pairs.init, lambda ts: _set("ts", ts)
    short_enc = b64url(H("b8e75e3e80224dd6a1370ef691220dc03aa6d7b52ddb6a32073c2bf01226be"))
    return {
        "init-payload-only-signature": Case("08.signature", init(sign=_sign_payload_only), "blocked"),
        "info-mismatch": Case("04.info", init(_strings_for(context_id="ctx-other", only="info"))),
        "exportctx-mismatch": Case(
            "04.export-ctx", init(_strings_for(context_id="ctx-other", only="exportCtx"))),
        "initdid-not-signer": Case("04.init-did", init(_strings_for(init_did=C))),
        "respdid-other": Case("04.resp-did", init(_strings_for(resp_did=C))),
        "ts-outside-window": Case("04.ts-old", init(
            set_ts("2026-09-05T11:57:59.000000000Z"), start=set_ts("2026-09-05T11:58:00.000000000Z"))),
        "ts-outside-window-future": Case("04.ts-future", init(
            set_ts("2026-09-05T12:02:01.000000000Z"), start=set_ts("2026-09-05T12:02:00.000000000Z"))),
        "nonce-replay": Case("04.replay", pairs.replay),
        "nonce-not-uuid": Case("04.nonce", init(_set("nonce", "n-0123456789abcdef"))),
        "nonce-not-uuid-upper-case": Case("04.nonce", init(_set("nonce", str.upper))),
        "enc-31-bytes": Case("04.key-length", init(_set("enc", short_enc))),
        "ephc-padded": Case("04.key-base64", init(_set("ephC", lambda text: text + "=")), "blocked"),
        "ctx-with-pipe": Case("04.ctx", init(
            _strings_for(context_id="a|init=b"), message={"context_id": "a|init=b"})),
        "init-unknown-member": Case("04.init-members", init(_set("v", "v1"))),
        "init-duplicate-member": Case("02.duplicate", init(data=_twice), "02.case-variant"),
        "ephc-low-order": Case("04.zero-secret", init(_set("ephC", b64url(LOW_ORDER)))),
    }


def _response_cases(pairs):
    response = pairs.response
    other_hash = b64url(keys.sha256(b"another info"))
    return {
        "resp-v2": Case("04.r.v", response(v="v2")),
        "resp-task": Case("04.r.task", response(task="hpke/complete@v2")),
        "resp-ctx": Case("04.r.ctx", response(ctx="ctx-other")),
        "resp-did": Case("04.r.did", response(did=C)),
        "resp-enc-echo": Case("04.r.enc", response(enc=flip)),
        "resp-ephc-echo": Case("04.r.ephc", response(ephC=flip)),
        "resp-infohash": Case("04.r.info-hash", response(infoHash=other_hash)),
        "resp-exportctxhash": Case("04.r.export-hash", response(exportCtxHash=other_hash)),
        "resp-kid-129-characters": Case(
            "04.r.kid", pairs.rebuilt(kid="k" * 129, start={"kid": "k" * 128})),
        # x25519 needs 32 bytes, so no ackTag is right for a shorter ephS.
        "resp-ephs-31-bytes": Case("04.r.ephs", response(ephS=b64url(H(SHORT_EPH_S))), "04.r.ack"),
        "resp-ephs-low-order": Case("04.zero-secret", pairs.rebuilt(eph_s=LOW_ORDER)),
        "resp-unknown-member": Case("04.r.members", response(alg="ed25519")),
        "resp-acktag-bitflip": Case("04.r.ack", response(ackTagB64=flip)),
        "resp-sig-bad": Case(
            "04.r.signature", pairs.other_signature, facts=_well_formed_signature),
    }


def _record_cases():
    """kem_public_key is the dedicated KEM field of 06 §3."""
    ed, kem, old = records.ED_A, "sage-spec/vectors/x25519/agent-b", "sage-spec/vectors/x25519/agent-a"
    field = {"kem_public_key": keys.public_key(kem).hex()}
    entry, record = records.entry, records.record

    def pair(*bad):
        good = record(entry(ed), entry(kem), **field)
        return lambda: ({"record": good}, {"record": record(*map(entry, bad), **field)})

    return {
        "kem-key-revoked": Case("06.no-kem-key", pair(ed)),
        "kem-field-not-listed": Case("06.no-kem-key", pair(ed, old)),
    }


def setup(suite):
    pairs = _Pairs(suite)
    suite.run = run
    suite.positives = {
        "info-and-export-context": ("deterministic", _strings),
        "x25519-e2e-shared-secret": ("deterministic", _agreement),
        "combine-secrets": ("deterministic", _combine),
        "traffic-keys": ("deterministic", _traffic),
        "ack-tag": ("deterministic", _ack),
        "hpke-export-roundtrip": ("verify", _roundtrip),
        "init-object": ("deterministic", lambda value, output: _init_object(suite, value, output)),
        "response-envelope": ("deterministic", _response),
    }
    suite.rejects = _init_cases(pairs) | _response_cases(pairs) | _record_cases()
