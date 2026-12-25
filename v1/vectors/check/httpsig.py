"""03-rfc9421.md: the signature base, signing, and the steps of 03 §5."""

import hashlib
import re
from dataclasses import dataclass, field, replace
from urllib.parse import parse_qsl, urlsplit

import did as names
import keys
import sfv
from codec import b64
from rules import Reject, refuse, refuse_signature, require

MAX_FIELD, MAX_COMPONENTS, MAX_HEADER, MAX_BODY = 8 * 1024, 32, 64 * 1024, 16 * 1024 * 1024
MAX_AGE, MAX_SKEW = 300, 60
NONCE = re.compile(r"[A-Za-z0-9_-]{16,64}")
PARAMS = {"keyid": "str", "alg": "str", "created": "int", "expires": "int", "nonce": "str"}
SINGLE = ("signature-input", "signature", "content-digest", "x-sage-did")
DERIVED = ("@method", "@target-uri", "@authority", "@scheme", "@query", "@status")
DEFAULT_PORTS = {"https": 443, "http": 80}
FIELD_NAME = re.compile(r"[a-z0-9!#$%&'*+.^_`|~-]+")
DIGESTS = {"sha-256": hashlib.sha256, "sha-512": hashlib.sha512}
REQ = ("req", ("bool", True))


@dataclass(frozen=True)
class Message:
    """A request, or a response when status is set. Field names are lower-case."""

    fields: tuple
    body: bytes
    method: str = ""
    url: str = ""
    status: int = 0
    request: object = None

    def lines(self, name):
        return [value for key, value in self.fields if key.lower() == name]

    def with_fields(self, *extra):
        return replace(self, fields=self.fields + extra)


@dataclass
class Replay:
    """The store of (signer DID, nonce); it lives as long as one vector."""

    seen: set = field(default_factory=set)

    def reserve(self, pair, rule):
        require(pair not in self.seen, rule)
        self.seen.add(pair)


def content_digest(body):
    return f"sha-256=:{b64(keys.sha256(body))}:"


def _authority(url):
    return urlsplit(url).netloc


def normal_authority(url):
    """03 §2: lower-case host, port only when it is not the default."""
    parts = urlsplit(url)
    port = parts.port
    suffix = f":{port}" if port and port != DEFAULT_PORTS.get(parts.scheme) else ""
    return parts.hostname + suffix


def _derived_value(name, params, message):
    parts = urlsplit(message.url)
    path = parts.path or "/"
    if name == "@query-param":
        wanted = dict(params)["name"][1]
        return next(v for k, v in parse_qsl(parts.query) if k == wanted)
    return {
        "@method": message.method,
        "@target-uri": message.url,
        "@authority": _authority(message.url),
        "@scheme": parts.scheme,
        "@query": "?" + parts.query,
        "@status": str(message.status),
        "@path": path,
        "@request-target": path + ("?" + parts.query if parts.query else ""),
    }[name]


def component_value(item, message):
    (_, name), params = item
    source = message.request if REQ in params and message.request else message
    if name.startswith("@"):
        return _derived_value(name, params, source)
    lines = source.lines(name)
    if not lines:
        raise KeyError(name)
    return ", ".join(line.strip(" \t") for line in lines)


def signature_base(items, params, message):
    lines = [f"{sfv.write_item(item)}: {component_value(item, message)}" for item in items]
    lines.append(f'"@signature-params": {sfv.write_value(("list", items), params)}')
    return "\n".join(lines).encode("utf-8")


def component(text):
    """The item for a component as the vectors write it, such as '"date"'."""
    return sfv.parse_dictionary(f"x=({text})")[0][1][1][0]


def signing_params(keyid, alg, created, expires=None, nonce=None):
    """The parameters of 03 §1 in their order; an absent one is left out."""
    values = (("keyid", keyid), ("alg", alg), ("created", created), ("expires", expires), ("nonce", nonce))
    return [(k, ("int" if isinstance(v, int) else "str", v)) for k, v in values if v is not None]


def signature_fields(message, label, items, params, name="sig1"):
    """The two fields a signer adds."""
    value = sfv.write_value(("list", items), params)
    signature = keys.sign(label, signature_base(items, params, message))
    return ("signature-input", f"{name}={value}"), ("signature", f"{name}=:{b64(signature)}:")


def _check_sizes(message):
    require(len(message.body) <= MAX_BODY, "03.size")
    require(sum(len(k) + len(v) + 4 for k, v in message.fields) <= MAX_HEADER, "03.size")
    for name in ("signature-input", "signature"):
        require(all(len(line) <= MAX_FIELD for line in message.lines(name)), "03.size")


def _dictionary(message, name):
    line = message.lines(name)[0]
    try:
        members = sfv.parse_dictionary(line)
    except sfv.SyntaxFault as error:
        raise Reject("03.syntax") from error
    by_label = {member[0]: member for member in members}
    require(len(by_label) == len(members), "03.label-repeated")
    require(len(by_label) == 1, "03.label-count")
    return line, list(by_label.values())


def _parse(message):
    """Step 1: one line per field, one label, canonical text."""
    require(all(len(message.lines(name)) <= 1 for name in SINGLE), "03.field-lines")
    line, members = _dictionary(message, "signature-input")
    label, value, params = members[0]
    other, signature, other_params = _dictionary(message, "signature")[1][0]
    require(label == other, "03.label-sets")
    require(value[0] == "list" and signature[0] == "bytes" and not other_params, "03.syntax")
    require(sfv.write_dictionary(members) == line, "03.canonical")
    return value[1], params, signature[1]


def _check_params(params, is_request):
    values = {}
    for key, (kind, value) in params:
        require(key in PARAMS and key not in values, "03.param-unknown")
        require(kind == PARAMS.get(key, kind), "03.param-type")
        values[key] = value
    require("keyid" in values, "03.param-keyid")
    require("created" in values, "03.param-created")
    if is_request or "nonce" in values:
        require(NONCE.fullmatch(values.get("nonce", "")), "03.param-nonce")
    return values


def _check_component(item, message):
    (kind, name), params = item
    require(kind == "str", "03.component-name")
    if name.startswith("@"):
        require(name in DERIVED, "03.component-derived")
        require(name != "@status" or (message.status and not params), "03.component-derived")
    else:
        require(FIELD_NAME.fullmatch(name), "03.component-name")
    require(all(param == REQ for param in params), "03.component-param")
    require(REQ not in params or message.status, "03.component-req")
    if name == "@authority":
        source = message.request if params else message
        require(_authority(source.url) == normal_authority(source.url), "03.component-authority")


def required_components(message):
    if not message.status:
        return ['"@method"', '"@target-uri"', '"@authority"'] + ['"content-digest"'] * bool(message.body)
    wanted = ['"@status"', '"@method";req', '"@target-uri";req', '"@authority";req', '"signature";req']
    if message.request.lines("content-digest"):
        wanted.append('"content-digest";req')
    return wanted + ['"content-digest"'] * bool(message.body)


def _check_coverage(items, message):
    require(len(items) <= MAX_COMPONENTS, "03.component-count")
    for item in items:
        _check_component(item, message)
    covered = [sfv.write_item(item) for item in items]
    require(len(set(covered)) == len(covered), "03.component-name")
    require(all(name in covered for name in required_components(message)), "03.coverage")
    return covered


def _check_signer(message, keyid):
    """Step 3."""
    base, _ = names.split_key_url(keyid, "03.keyid")
    for header in message.lines("x-sage-did"):
        try:
            require(names.same(header, base), "03.x-sage-did")
        except Reject as error:
            refuse("03.x-sage-did", error.rule)
    try:
        return names.canonical(base)
    except Reject as error:
        refuse("03.keyid", error.rule)
        return base


def _check_time(values, now):
    created, expires = values.get("created", now), values.get("expires")
    require(now - created <= MAX_AGE, "03.stale")
    require(created - now <= MAX_SKEW, "03.future")
    require(expires is None or expires > created, "03.expires-order")
    require(expires is None or now < expires, "03.expired")


def _check_signature(message, items, params, signature, key):
    kind, public = key
    alg = dict(params).get("alg")
    require(alg is None or alg[1] == keys.ALGORITHMS[kind], "01.alg-mismatch")
    try:
        keys.verify(kind, public, signature_base(items, params, message), signature)
    except KeyError as error:
        raise Reject("03.signature", "covered field is missing") from error
    except Reject as error:
        refuse_signature("03.signature", error.rule)


def _check_digest(message):
    """Step 7: one member, sha-256, 32 bytes, over the body as received."""
    if not message.lines("content-digest"):
        return
    try:
        members = sfv.parse_dictionary(message.lines("content-digest")[0])
    except sfv.SyntaxFault as error:
        raise Reject("03.digest-form") from error
    require(len(members) == 1 and members[0][0] == "sha-256", "03.digest-form")
    for name, (kind, value), params in members:
        require(kind == "bytes" and not params and name in DIGESTS, "03.digest-form")
        require(value == DIGESTS[name](message.body).digest(), "03.digest-value")


def verify(message, resolve, now, store):
    """03 §5. resolve maps a canonical DID to (kind, public key).

    Returns the DID of the signer and the covered components, or None for an
    unsigned message when that rule is waived.
    """
    _check_sizes(message)
    if not (message.lines("signature-input") and message.lines("signature")):
        refuse("03.unsigned")
        return None
    items, params, signature = _parse(message)
    values = _check_params(params, is_request=not message.status)
    covered = _check_coverage(items, message)
    signer = _check_signer(message, values["keyid"])
    key = resolve(signer)
    require(key is not None, "03.resolution")
    _check_time(values, now)
    _check_signature(message, items, params, signature, key)
    _check_digest(message)
    if not message.status and "nonce" in values:
        store.reserve((signer, values["nonce"]), "03.replay")
    return signer, covered
