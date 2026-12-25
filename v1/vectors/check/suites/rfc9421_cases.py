"""The reject vectors of the rfc9421 suite, each as one change of a message.

A Draft is a message that is not yet signed. start moves the valid message to
the edge of a limit, change is the change before signing, and after is a
change to the signed message.
"""

import base64
import hashlib
from dataclasses import dataclass, replace

import httpsig
import sfv
from harness import Case
from httpsig import REQ, Message, component
from rules import expect
from suites.crypto import der

HELLO, OTHER_BODY = b"hello", b"HELLO"
B = "did:sage:ethereum:0x" + "2" * 40


@dataclass(frozen=True)
class Draft:
    message: Message
    items: tuple
    params: tuple
    label: str
    now: int
    signed_for: object = None  # the request a response is signed for, if another

    def set(self, **changes):
        return replace(self, **changes)

    def of_message(self, **changes):
        return self.set(message=replace(self.message, **changes))

    def field(self, name, value):
        fields = tuple((k, value if k == name else v) for k, v in self.message.fields)
        return self.of_message(fields=fields)

    def param(self, name, value):
        return self.set(params=tuple((k, (v[0], value) if k == name else v) for k, v in self.params))

    def without_param(self, name):
        return self.set(params=tuple(p for p in self.params if p[0] != name))

    def without_item(self, text):
        return self.set(items=tuple(item for item in self.items if item != component(text)))

    def replace_item(self, old, new):
        return self.set(items=tuple(new if item == component(old) else item for item in self.items))

    def insert_item(self, after, *items):
        at = self.items.index(component(after)) + 1
        return self.set(items=self.items[:at] + items + self.items[at:])


def _expires(offset, now=0):
    """expires = created + offset, in its place after created."""
    def change(draft):
        at = [name for name, _ in draft.params].index("created") + 1
        created = draft.params[at - 1][1][1]
        params = draft.params[:at] + (("expires", ("int", created + offset)),) + draft.params[at:]
        return draft.set(params=params, now=draft.now + now)
    return change


def _later(seconds):
    return lambda d: d.set(now=d.now + seconds)


def _add_param(name, kind, value):
    return lambda d: d.set(params=d.params + ((name, (kind, value)),))


def _derived(name, *params):
    return lambda d: d.insert_item('"@authority"', (("str", name), list(params)))


def _pad_field(total):
    """A covered field whose name makes Signature-Input total bytes long."""
    def change(draft):
        value = "sig1=" + sfv.write_value(("list", draft.items), draft.params)
        name = "x-pad-" + "a" * (total - len(value) - len(' "x-pad-"'))
        padded = draft.of_message(fields=draft.message.fields + ((name, "1"),))
        return padded.insert_item('"date"', (("str", name), []))
    return change


def _query(draft):
    return draft.of_message(url=draft.message.url + "?q=1")


def _default_port(draft):
    return draft.of_message(url=draft.message.url.replace("example/", "example:443/"))


def _digests(names):
    def change(draft):
        parts = []
        for name in names:
            digest = hashlib.new(name.replace("-", ""), draft.message.body).digest()
            parts.append(f"{name}=:{base64.b64encode(digest).decode()}:")
        return draft.field("content-digest", ", ".join(parts))
    return change


def _other_request(draft):
    request = draft.message.request
    return draft.set(signed_for=replace(request, url=request.url.replace("/call", "/list")))


def _on_field(name, change):
    """After signing: change the value of one field."""
    def after(message):
        return replace(message, fields=tuple((k, change(v) if k == name else v) for k, v in message.fields))
    return after


def _on_both(change):
    first, second = _on_field("signature-input", change), _on_field("signature", change)
    return lambda message: second(first(message))


def _encode_signature(change):
    def encode(value):
        raw = base64.b64decode(value.removeprefix("sig1=:").removesuffix(":"))
        return f"sig1=:{base64.b64encode(change(raw)).decode()}:"
    return _on_field("signature", encode)


def _repeat_line(message):
    return message.with_fields(("signature-input", dict(message.fields)["signature-input"]))


def _replace_body(message):
    return replace(message, body=message.body.replace(HELLO, OTHER_BODY))


def _same(value):
    return value


class _Pairs:
    def __init__(self, suite, sign_request):
        self.suite, self.sign_request = suite, sign_request

    def draft(self, base):
        value = self.suite.input(base)
        items = tuple(component(text) for text in value["covered"])
        params = httpsig.signing_params(value["keyid"], value["alg"], value["created"], None, value["nonce"])
        body = value["body"].encode()
        fields = tuple(value["headers"].items()) + (("content-digest", httpsig.content_digest(body)),)
        if "request" in value:
            message = Message(fields, body, status=value["status"],
                              request=self.sign_request(value["request"])[0])
        else:
            message = Message(fields, body, method=value["method"], url=value["url"])
        return Draft(message, items, tuple(params), value["key_label"], value["created"])

    @staticmethod
    def finish(draft, after=_same):
        """Sign the draft and write it in the input form of the vectors."""
        source = draft.message
        if draft.signed_for:
            source = replace(source, request=draft.signed_for)
        added = httpsig.signature_fields(source, draft.label, draft.items, draft.params)
        return {**_write(after(draft.message.with_fields(*added))),
                "key_label": draft.label, "verify_at": draft.now}

    def pair(self, change=_same, base="request-ed25519", start=_same, after=_same):
        def make():
            draft = self.draft(base)
            return self.finish(start(draft)), self.finish(change(draft), after)
        return make

    def replay(self):
        """The valid input is the re-signed message without the first one."""
        draft = self.draft("request-ed25519")
        first = {k: v for k, v in self.finish(draft).items() if k != "verify_at"}
        keyid = dict(draft.params)["keyid"][1]
        second = self.finish(draft.param("keyid", keyid.partition("#")[0]))
        expect(first != second, "the two messages are the same")
        return second, {**second, "prior": [first]}


def _write(message):
    out = {"fields": [list(line) for line in message.fields], "body": message.body.decode()}
    if message.status:
        return {**out, "status": message.status, "request": _write(message.request)}
    return {**out, "method": message.method, "url": message.url}


def _parse_cases(pair):
    """Step 1 of 03 §5, and the size limits before it."""
    second_label = _on_both(lambda v: f"{v}, sig2={v.removeprefix('sig1=')}")
    space = _on_field("signature-input", lambda v: v.replace('"@method" ', '"@method"  '))
    rename = _on_field("signature", lambda v: v.replace("sig1=", "sig2="))
    return {
        "signature-input-too-large": Case("03.size", pair(_pad_field(8193), start=_pad_field(8192))),
        "noncanonical-params": Case("03.canonical", pair(after=space)),
        "two-labels": Case("03.label-count", pair(after=second_label), "03.canonical"),
        "repeated-label": Case(
            "03.label-repeated", pair(after=_on_both(lambda v: f"{v}, {v}")), "03.label-count"),
        "label-sets-differ": Case("03.label-sets", pair(after=rename)),
        "two-signature-input-lines": Case("03.field-lines", pair(after=_repeat_line)),
    }


def _component_cases(pair):
    """Step 2 of 03 §5."""
    response = "response-ed25519"
    return {
        "tag-present": Case("03.param-unknown", pair(_add_param("tag", "str", "x")), "blocked"),
        "unknown-param": Case("03.param-unknown", pair(_add_param("foo", "int", 1)), "blocked"),
        "no-created": Case("03.param-created", pair(lambda d: d.without_param("created")), "blocked"),
        "no-nonce": Case("03.param-nonce", pair(lambda d: d.without_param("nonce")), "blocked"),
        "body-without-digest-coverage": Case(
            "03.coverage", pair(lambda d: d.without_item('"content-digest"'))),
        "covers-request-target": Case("03.component-derived", pair(_derived("@request-target"))),
        "covers-path": Case("03.component-derived", pair(_derived("@path"))),
        "covers-query-param": Case("03.component-derived", pair(
            lambda d: _derived("@query-param", ("name", ("str", "q")))(_query(d)), start=_query),
            "03.component-param"),
        "authority-not-normal": Case("03.component-authority", pair(_default_port)),
        "component-param-sf": Case("03.component-param", pair(lambda d: d.replace_item(
            '"content-type"', (("str", "content-type"), [("sf", ("bool", True))]))), "03.component-req"),
        "req-in-request": Case("03.component-req", pair(
            lambda d: d.replace_item('"@method"', (("str", "@method"), [REQ]))), "03.coverage"),
        "response-no-status": Case(
            "03.coverage", pair(lambda d: d.without_item('"@status"'), response)),
        "response-no-signature-req": Case(
            "03.coverage", pair(lambda d: d.without_item('"signature";req'), response)),
    }


def _later_cases(pairs):
    """Steps 3 to 8 of 03 §5."""
    pair, es256k = pairs.pair, "request-es256k"
    return {
        "keyid-bad-did": Case("03.keyid", pair(
            lambda d: d.param("keyid", "did:sage:ethereum:a/b")), "blocked"),
        "keyid-bad-fragment": Case("03.keyid", pair(
            lambda d: d.param("keyid", d.params[0][1][1].replace("#key-1", "#1")))),
        "x-sage-did-mismatch": Case("03.x-sage-did", pair(lambda d: d.field("x-sage-did", B))),
        "too-old": Case("03.stale", pair(_later(301), start=_later(300))),
        "too-far-future": Case("03.future", pair(
            lambda d: d.param("created", d.now + 301), start=lambda d: d.param("created", d.now + 60))),
        "expired": Case("03.expired", pair(_expires(10, now=11), start=_expires(12, now=11))),
        "expires-before-created": Case(
            "03.expires-order", pair(_expires(0, now=-1), start=_expires(1, now=-1))),
        "es256k-64-byte": Case("03.signature", pair(
            base=es256k, after=_encode_signature(lambda s: s[:64])), "blocked"),
        "es256k-der": Case("03.signature", pair(base=es256k, after=_encode_signature(der)), "blocked"),
        "alg-key-mismatch": Case("01.alg-mismatch", pair(lambda d: d.param("alg", "es256k"))),
        "response-other-request": Case("03.signature", pair(_other_request, "response-ed25519"), "blocked"),
        "digest-mismatch": Case("03.digest-value", pair(after=_replace_body)),
        "digest-two-members": Case("03.digest-form", pair(_digests(["sha-256", "sha-512"]))),
        "digest-sha512-only": Case("03.digest-form", pair(_digests(["sha-512"])), "03.digest-value"),
        "replay-other-fragment": Case("03.replay", pairs.replay),
    }


def cases(suite, sign_request):
    pairs = _Pairs(suite, sign_request)
    return _parse_cases(pairs.pair) | _component_cases(pairs.pair) | _later_cases(pairs)
