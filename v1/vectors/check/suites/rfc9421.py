"""The rfc9421 suite: 03-rfc9421.md.

The DID of keyid resolves to an active agent whose signing key is the key of
key_label. A message "as received" has its field lines in order in fields.
"""

import codec
import httpsig
import keys
from harness import compare, shape
from httpsig import Message, Replay
from rules import Reject, expect
from suites.rfc9421_cases import cases

SIGNED = {"alg", "body", "covered", "created", "headers", "key_label", "keyid", "nonce", "signature_name"}
REQUEST = {"body", "fields", "method", "url"}
RESPONSE = {"body", "fields", "status", "request"}
NOTHING = Replay


def read_request(value, more=()):
    shape(value, REQUEST | set(more))
    fields = tuple((name, text) for name, text in value["fields"])
    return Message(fields, value["body"].encode(), method=value["method"], url=value["url"])


def read_response(value):
    shape(value, RESPONSE | {"key_label", "verify_at"})
    fields = tuple((name, text) for name, text in value["fields"])
    return Message(fields, value["body"].encode(), status=value["status"],
                   request=read_request(value["request"]))


def resolver(label):
    key = keys.kind_of(label), keys.public_key(label)
    return lambda did: key


def _verify_request(value, now, store):
    message = read_request({k: v for k, v in value.items() if k != "verify_at"}, {"key_label"})
    httpsig.verify(message, resolver(value["key_label"]), now, store)


def run(value):
    """The message as received at verify_at, after the messages in prior."""
    if "status" in value:
        message = read_response(value)
        httpsig.verify(message, resolver(value["key_label"]), value["verify_at"], NOTHING())
        return
    store = Replay()
    value = dict(value)
    for earlier in value.pop("prior", []):
        _verify_request(earlier, value["verify_at"], store)
    _verify_request(value, value["verify_at"], store)


def _unsigned(value, more):
    """The message of a positive vector before it is signed."""
    shape(value, SIGNED | set(more))
    shape(value["headers"], {"content-type"}, {"date", "x-sage-did"})
    body = value["body"].encode()
    fields = tuple(value["headers"].items()) + (("content-digest", httpsig.content_digest(body)),)
    expect(value["alg"] == keys.ALGORITHMS[keys.kind_of(value["key_label"])], "alg is not that of the key")
    return fields, body


def _items_and_params(value):
    items = [httpsig.component(text) for text in value["covered"]]
    params = httpsig.signing_params(value["keyid"], value["alg"], value["created"], None, value["nonce"])
    return items, params


def _signed(value, message):
    items, params = _items_and_params(value)
    added = httpsig.signature_fields(message, value["key_label"], items, params, value["signature_name"])
    return message.with_fields(*added), httpsig.signature_base(items, params, message).decode()


def sign_request(value):
    fields, body = _unsigned(value, {"method", "url"})
    return _signed(value, Message(fields, body, method=value["method"], url=value["url"]))


def _output(message, base):
    fields = dict(message.fields)
    return {"content_digest": fields["content-digest"], "signature": fields["signature"],
            "signature_base": base, "signature_input": fields["signature-input"]}


def _check_signed(message, value):
    signer, _ = httpsig.verify(message, resolver(value["key_label"]), value["created"], Replay())
    expect(signer == value["keyid"].partition("#")[0], "ExpectedDID differs from the signer")


def _request(value, output):
    message, base = sign_request(value)
    compare(output, _output(message, base), "output")
    _check_signed(message, value)


def _request_p256(value, output):
    """verify: everything but the signature is recomputed."""
    message, base = sign_request(value)
    expected = _output(message, base) | {"signature": output["signature"]}
    compare(output, expected, "output")
    codec.unb64(output["signature"].removeprefix("sig1=:").removesuffix(":"))
    fields = tuple((k, output["signature"] if k == "signature" else v) for k, v in message.fields)
    _check_signed(Message(fields, message.body, method=message.method, url=message.url), value)


def sign_response(value):
    fields, body = _unsigned(value, {"status", "request"})
    request, _ = sign_request(value["request"])
    return _signed(value, Message(fields, body, status=value["status"], request=request))


def _response(value, output):
    message, base = sign_response(value)
    request = dict(message.request.fields)
    compare(output, _output(message, base) | {"request_signature": request["signature"],
            "request_signature_input": request["signature-input"]}, "output")
    expect(value["created"] == value["request"]["created"] + 1, "the response is not created 1 s later")
    _check_signed(message, value)


def _keeps_nonce(value, output):
    """One verifier refuses the first messages and then accepts this one."""
    value, store, codes = dict(value), Replay(), []
    for earlier in value.pop("rejected_first"):
        try:
            _verify_request(earlier, value["verify_at"], store)
        except Reject as error:
            codes.append(error.code)
    _verify_request(value, value["verify_at"], store)
    compare(output, {"accepted": True, "rejected_first": codes}, "output")


def _keeps_nonce_input(suite, value, output):
    """The accepted message is request-ed25519; only the body was replaced."""
    message, _ = sign_request(suite.input("request-ed25519"))
    label = suite.input("request-ed25519")["key_label"]
    good = {"fields": [list(line) for line in message.fields], "body": message.body.decode(),
            "method": message.method, "url": message.url, "key_label": label}
    bad = {**good, "body": good["body"].replace("hello", "HELLO")}
    compare(value, {**good, "verify_at": suite.input("request-ed25519")["created"],
                    "rejected_first": [bad]}, "input")
    _keeps_nonce(value, output)


def setup(suite):
    suite.run = run
    suite.positives = {
        "request-ed25519": ("deterministic", _request),
        "request-es256k": ("deterministic", _request),
        "request-ecdsa-p256-sha256": ("verify", _request_p256),
        "response-ed25519": ("deterministic", _response),
        "digest-mismatch-keeps-nonce": (
            "deterministic", lambda value, output: _keeps_nonce_input(suite, value, output)),
    }
    suite.rejects = cases(suite, sign_request)
