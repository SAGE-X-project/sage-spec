"""The transport suite: 08-transport.md.

Every DID resolves to an active record that lists the key of key_label (the
key of request_key_label for the sender of a request).
"""

import base64

import envelope as wire
import httpsig
import keys
import strictjson
from codec import b64url
from harness import Case, compare, shape
from httpsig import Message, Replay, component
from rules import Reject, expect

MESSAGE = {"envelope", "key_label", "recipient", "verify_at"}
RESPONSE = {"key_label", "request", "request_key_label", "response", "verify_at"}
HTTP = {"body", "fields", "key_label", "method", "recipient", "url", "verify_at"}
A, B, C = ("did:sage:ethereum:0x" + digit * 40 for digit in "123")
URL, DATE = "https://agent-b.example/messages", "Sat, 05 Sep 2026 12:00:00 GMT"
HTTP_NONCE = "8f0c5b1c-0d1a-4c8e-9a51-6d2e4b7f1a10"
COVERED = ("@method", "@target-uri", "@authority", "content-type", "content-digest", "x-sage-did", "date")


def resolver(label):
    key = keys.kind_of(label), keys.public_key(label)
    return lambda did: key


def _run_message(value):
    shape(value, MESSAGE, {"prior"})
    store, resolve = Replay(), resolver(value["key_label"])
    for text in [*value.get("prior", []), value["envelope"]]:
        wire.verify_message(text.encode(), value["recipient"], resolve, value["verify_at"], store)


def _run_response(value):
    shape(value, RESPONSE)
    request = _request(value)
    wire.verify_response(value["response"].encode(), request, resolver(value["key_label"]), value["verify_at"])


def _request(value):
    """The envelope that the requester sent; it is a valid one."""
    request = wire.parse_message(value["request"].encode())
    sent = wire.parse_time(request["created"])
    wire.verify_message(value["request"].encode(), request["recipient"],
                        resolver(value["request_key_label"]), sent, Replay())
    return request


def _run_http(value):
    shape(value, HTTP, {"body_size"})
    body = value["body"].encode()
    body += b" " * (value.get("body_size", len(body)) - len(body))
    fields = tuple((name, text) for name, text in value["fields"])
    message = Message(fields, body, method=value["method"], url=value["url"])
    wire.verify_http(message, value["recipient"], resolver(value["key_label"]), value["verify_at"],
                     (Replay(), Replay()))


def run(value):
    if "envelope" in value:
        return _run_message(value)
    return _run_response(value) if "response" in value else _run_http(value)


def _labels(value, output):
    compare(value, {"constants": ["REQUEST_LABEL", "RESPONSE_LABEL"]}, "input")
    request, response = b"sage-wire-request|0.9\x0a", b"sage-wire-response|0.9\x0a"
    expect((request, response) == (wire.REQUEST_LABEL, wire.RESPONSE_LABEL), "the labels in use differ")
    compare(output, {"request_label_hex": request.hex(), "request_label_length": len(request),
                     "response_label_hex": response.hex(), "response_label_length": len(response)}, "output")


def _unsigned(value):
    names = {"id", "context_id", "task_id", "did", "recipient", "nonce", "metadata", "role"}
    shape(value, names | {"created", "payload_text", "key_label"})
    return {**{name: value[name] for name in names}, "created": wire.format_time(value["created"]),
            "payload": base64.b64encode(value["payload_text"].encode()).decode()}


def _message(value, output):
    unsigned = _unsigned(value)
    signed = wire.sign(wire.REQUEST_LABEL, value["key_label"], unsigned)
    compare(output, {
        "envelope": wire.text(signed), "signature": signed["signature"],
        "signing_input": wire.signing_input(wire.REQUEST_LABEL, unsigned).decode(),
        "headers": wire.identity_headers(signed)}, "output")
    run({"envelope": wire.text(signed), "key_label": value["key_label"],
         "recipient": value["recipient"], "verify_at": value["created"]})


def _unsigned_response(value):
    shape(value, {"created", "data_text", "did", "key_label", "request", "request_key_label",
                  "success", "task_id"})
    request = _request(value)
    return {"success": value["success"], "message_id": request["id"], "task_id": value["task_id"],
            "data": base64.b64encode(value["data_text"].encode()).decode(), "did": value["did"],
            "created": wire.format_time(value["created"]), "request_hash": wire.request_hash(request)}


def _answer(value, response):
    return {"request": value["request"], "request_key_label": value["request_key_label"],
            "key_label": value["key_label"], "verify_at": value["created"], "response": wire.text(response)}


def _response(value, output):
    unsigned = _unsigned_response(value)
    signed = wire.sign(wire.RESPONSE_LABEL, value["key_label"], unsigned)
    compare(output, {
        "request_hash": unsigned["request_hash"], "response": wire.text(signed),
        "signature": signed["signature"],
        "signing_input": wire.signing_input(wire.RESPONSE_LABEL, unsigned).decode()}, "output")
    run(_answer(value, signed))


def _failure(suite):
    """The body for a refused message is fixed; the requester refuses it."""
    def check(value, output):
        compare(value, suite.input("recipient-other"), "input")
        try:
            run(value)
        except Reject:
            compare(output, {"body": wire.FAILURE_BODY}, "output")
        else:
            expect(False, "the message is accepted")
        answer = _answer(suite.input("wire-response-ed25519"), {}) | {"response": output["body"]}
        try:
            run(answer)
        except Reject:
            return
        expect(False, "the requester accepts the failure object")
    return check


class _Pairs:
    def __init__(self, suite):
        self.suite = suite

    def _signed(self, change, after, signer):
        value = self.suite.input("wire-message-ed25519")
        signed = signer(value["key_label"], {**_unsigned(value), **change})
        return {"envelope": wire.text({**signed, **after}), "key_label": value["key_label"],
                "recipient": value["recipient"], "verify_at": value["created"]}

    def message(self, start=None, after=None, signer=None, good_at=0, bad_at=0, **change):
        """Change members, sign as they are; after holds changes made later."""
        def make():
            normal = _label_signer(wire.REQUEST_LABEL)
            good = self._signed(start or {}, {}, normal)
            bad = self._signed(change, after or {}, signer or normal)
            return ({**good, "verify_at": good["verify_at"] + good_at},
                    {**bad, "verify_at": bad["verify_at"] + bad_at})
        return make

    def replay(self):
        first, second = self.message(id="msg-0002", good_at=1, bad_at=1)()
        return second, {**second, "prior": [first["envelope"]]}

    def response(self, start=None, after=None, label=wire.RESPONSE_LABEL, drop=(), **change):
        def make():
            value = self.suite.input("wire-response-ed25519")
            unsigned = {**_unsigned_response(value), **(start or {})}
            good = wire.sign(wire.RESPONSE_LABEL, value["key_label"], unsigned)
            bad = wire.sign(label, value["key_label"], {**unsigned, **change})
            bad = {k: v for k, v in {**bad, **(after or {})}.items() if k not in drop}
            return _answer(value, good), _answer(value, bad)
        return make

    def hash_over_body(self):
        text = self.suite.input("wire-response-ed25519")["request"]
        return self.response(request_hash=b64url(keys.sha256(text.encode())))()

    def hash_of_other_request(self):
        """A response to the same message, sent again with another nonce."""
        value = self.suite.input("wire-message-ed25519")
        other = {**_unsigned(value), "nonce": "5f0c1a52-7d3e-4b8a-8c64-0e9b2d71f3a6"}
        return self.response(request_hash=wire.request_hash(other))()

    def http(self, start=None, **change):
        return lambda: (self._http(**(start or {})), self._http(**change))

    def _http(self, did=A, header=True, extra=(), size=None, signed=True):
        """The envelope of wire-message-ed25519 in a signed POST /messages."""
        value = self.suite.input("wire-message-ed25519")
        text = wire.text(wire.sign(wire.REQUEST_LABEL, value["key_label"], _unsigned(value)))
        body = text.encode() + b" " * ((size or len(text)) - len(text))
        message = Message(_http_fields(value, did, header, body) + extra, body, method="POST", url=URL)
        items = [component(f'"{name}"') for name in COVERED if header or name != "x-sage-did"]
        params = httpsig.signing_params(f"{did}#key-1", "ed25519", value["created"], None, HTTP_NONCE)
        if signed:
            message = message.with_fields(*httpsig.signature_fields(message, value["key_label"], items, params))
        out = {"body": text, "fields": [list(line) for line in message.fields], "method": "POST", "url": URL,
               "key_label": value["key_label"], "recipient": value["recipient"], "verify_at": value["created"]}
        return {**out, "body_size": size} if size else out


def _http_fields(value, did, header, body):
    identity = {**wire.identity_headers({**value, "metadata": value["metadata"]}), "X-SAGE-DID": did}
    lines = [(name.lower(), text) for name, text in identity.items() if header or name != "X-SAGE-DID"]
    return (("content-type", "application/json"), ("date", DATE), *lines,
            ("content-digest", httpsig.content_digest(body)))


def _label_signer(label):
    return lambda key_label, envelope: wire.sign(label, key_label, envelope)


def _raw_signer(make):
    """Sign other bytes than the rule says; make builds them."""
    def sign(key_label, envelope):
        signature = keys.sign(key_label, make(envelope))
        return {**envelope, "signature": base64.b64encode(signature).decode()}
    return sign


def _with_empty_signature(envelope):
    return wire.REQUEST_LABEL + strictjson.canonical({**envelope, "signature": ""})


def _payload_bytes(envelope):
    return base64.b64decode(envelope["payload"])


def _signature_cases(pairs):
    message, response = pairs.message, pairs.response
    changed = {
        "context-id": {"context_id": "ctx-other"}, "task-id": {"task_id": "task-9999"},
        "metadata": {"metadata": {"trace-id": "ffffffffffffffff"}}, "role": {"role": "admin"},
    }
    answers = {"success": {"success": False}, "data": {"data": "aGVsbG8gZnJvbSBhZ2VudCBD"},
               "task-id": {"task_id": "task-9999"}}
    failed = response(start={"success": False}, after={"error": "internal error"})
    out = {f"envelope-member-changed-{name}": message(after=after) for name, after in changed.items()}
    out["signature-member-in-input"] = message(signer=_raw_signer(_with_empty_signature))
    out["request-signed-with-response-label"] = message(signer=_label_signer(wire.RESPONSE_LABEL))
    out["payload-only-signature"] = message(signer=_raw_signer(_payload_bytes))
    answered = {f"response-member-changed-{name}": response(after=after) for name, after in answers.items()}
    answered["response-member-changed-error"] = failed
    answered["response-signed-with-request-label"] = response(label=wire.REQUEST_LABEL)
    return ({name: Case("08.signature", pair) for name, pair in out.items()}
            | {name: Case("08.r.signature", pair) for name, pair in answered.items()}
            | {"response-unsigned-success": Case("08.r.signature", response(drop=("signature",)))})


def _message_cases(pairs):
    message = pairs.message
    entries = {f"k{i:02}": "v" for i in range(33)}
    first = {k: v for k, v in entries.items() if k != "k32"}
    no_member = "E02-03 is about the case of member names; only DP-2 asks for exact member sets"
    return {
        "recipient-other": Case("08.recipient", message(recipient=C)),
        "created-stale": Case("08.stale", message(good_at=300, bad_at=301)),
        "created-future": Case("08.future", message(good_at=-60, bad_at=-61)),
        "nonce-replay": Case("08.replay", pairs.replay),
        "created-forms-number": Case("02.number", message(created=1788609600)),
        "created-forms-fraction": Case("08.created-form", message(created="2026-09-05T12:00:00.000Z")),
        "created-forms-offset": Case("08.created-form", message(created="2026-09-05T12:00:00+00:00")),
        "created-forms-lower-case": Case("08.created-form", message(created="2026-09-05T12:00:00z")),
        "payload-noncanonical-base64-padding": Case(
            "08.base64", message(start={"payload": "aGVsbG8="}, payload="aGVsbG8")),
        "payload-noncanonical-base64-alphabet": Case(
            "08.base64", message(start={"payload": "+/+/"}, payload="-_-_")),
        "id-129-bytes": Case("08.identifier", message(start={"id": "a" * 128}, id="a" * 129)),
        "role-33-bytes": Case("08.role", message(start={"role": "a" * 32}, role="a" * 33)),
        "metadata-33-entries": Case("08.metadata", message(start={"metadata": first}, metadata=entries)),
        "metadata-key-65-bytes": Case(
            "08.metadata", message(start={"metadata": {"k" * 64: "v"}}, metadata={"k" * 65: "v"})),
        "metadata-value-1025-bytes": Case(
            "08.metadata", message(start={"metadata": {"k": "v" * 1024}}, metadata={"k": "v" * 1025})),
        "envelope-unknown-member": Case("08.members", message(version="0.9.0"), names=no_member),
        "request-hash-over-body": Case("08.r.request-hash", pairs.hash_over_body),
        "request-hash-other-request": Case("08.r.request-hash", pairs.hash_of_other_request),
        "response-other-agent": Case("08.r.did", pairs.response(did=C)),
    }


def _http_cases(pairs):
    http, limit = pairs.http, wire.MAX_BODY
    uncovered = "E08-06 asks for the header; E08-05 (cover x-sage-did) is checked first, with the HTTP signature"
    return {
        "header-did-mismatch": Case("08.header", http(did=B)),
        "header-did-missing": Case("08.did-coverage", http(header=False), uncovered),
        "meta-header-not-in-body": Case("08.meta-header", http(extra=(("x-sage-meta-x", "1"),))),
        "body-over-1mib": Case("08.size", http(size=limit + 1, start={"size": limit})),
        "http-unsigned": Case("03.unsigned", http(signed=False)),
    }


def setup(suite):
    pairs = _Pairs(suite)
    suite.run = run
    suite.positives = {
        "labels": ("deterministic", _labels),
        "wire-message-ed25519": ("deterministic", _message),
        "wire-response-ed25519": ("deterministic", _response),
        "pre-handler-failure-body": ("deterministic", _failure(suite)),
    }
    suite.rejects = _signature_cases(pairs) | _message_cases(pairs) | _http_cases(pairs)
