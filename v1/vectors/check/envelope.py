"""08-transport.md: WireMessage, WireResponse and the HTTP endpoint."""

import re
from datetime import datetime, timezone

import codec
import did as names
import httpsig
import keys
import strictjson
from rules import Reject, refuse, refuse_signature, require

REQUEST_LABEL = b"sage-wire-request|0.9\n"
RESPONSE_LABEL = b"sage-wire-response|0.9\n"
MAX_BODY = 1024 * 1024
WINDOW, SKEW = 300, 60
CREATED = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", re.ASCII)
PRINTABLE = re.compile(r"[\x20-\x7e]{1,128}")
META_KEY = re.compile(r"[A-Za-z0-9_-]{1,64}")
MESSAGE_REQUIRED = {"id", "payload", "did", "recipient", "created", "nonce", "signature"}
MESSAGE_OPTIONAL = {"context_id", "task_id", "metadata", "role"}
RESPONSE_REQUIRED = {"success", "message_id", "did", "created", "request_hash"}
RESPONSE_OPTIONAL = {"task_id", "data", "error"}
FAILURE_BODY = '{"success":false,"error":"authentication failed"}'
ERRORS = ("authentication failed", "internal error")
HEADERS = (("X-SAGE-DID", "did"), ("X-SAGE-Message-ID", "id"),
           ("X-SAGE-Context-ID", "context_id"), ("X-SAGE-Task-ID", "task_id"))
META_PREFIX = "X-SAGE-Meta-"


def format_time(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(text):
    if not CREATED.fullmatch(text):
        refuse("08.created-form")
        return int(text) if text.isdigit() else int(datetime.fromisoformat(text.upper()).timestamp())
    try:
        moment = datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as error:
        raise Reject("08.created-form") from error
    return int(moment.replace(tzinfo=timezone.utc).timestamp())


def signing_input(label, envelope):
    return label + strictjson.canonical(strictjson.without(envelope, "signature"))


def sign(label, key_label, envelope):
    """The envelope with its signature member."""
    signature = keys.sign(key_label, signing_input(label, envelope))
    return {**envelope, "signature": codec.b64(signature)}


def text(envelope):
    return strictjson.canonical(envelope).decode("utf-8")


def _check_members(value, required, optional, rule):
    require(value.keys() >= required, "08.type")
    require(value.keys() <= required | optional, rule)


def _check_base64(value):
    try:
        return codec.unb64(value)
    except ValueError:
        refuse("08.base64")
        return codec.lenient64(value)


def _check_did(value, rule):
    try:
        names.parse(value)
    except Reject as error:
        raise Reject(rule, error.rule) from error


def _check_metadata(metadata):
    require(isinstance(metadata, dict), "08.type")
    require(len(metadata) <= 32, "08.metadata")
    for key, value in metadata.items():
        require(isinstance(value, str), "08.type")
        require(META_KEY.fullmatch(key) and len(value.encode()) <= 1024, "08.metadata")


def parse_message(data):
    """Sizes and syntax of 08 §1, the first group of its checks."""
    require(len(data) <= MAX_BODY, "08.size")
    envelope = strictjson.read_signed(data, limit=None)
    _check_members(envelope, MESSAGE_REQUIRED, MESSAGE_OPTIONAL, "08.members")
    require(all(isinstance(v, str) for k, v in envelope.items() if k != "metadata"), "08.type")
    for member in ("id", "context_id", "task_id"):
        require(PRINTABLE.fullmatch(envelope.get(member, "-")), "08.identifier")
    require(1 <= len(envelope.get("role", "-").encode()) <= 32, "08.role")
    _check_metadata(envelope.get("metadata", {}))
    require(httpsig.NONCE.fullmatch(envelope["nonce"]), "08.nonce")
    parse_time(envelope["created"])
    for member in ("did", "recipient"):
        _check_did(envelope[member], "08.type")
    _check_base64(envelope["payload"])
    _check_base64(envelope["signature"])
    return envelope


def _check_window(created, now, stale="08.stale", future="08.future"):
    require(created >= now - WINDOW, stale)
    require(created <= now + SKEW, future)


def _check_signature(label, envelope, resolve, rule):
    key = resolve(names.canonical(envelope["did"]))
    require(key is not None, "03.resolution")
    if "signature" not in envelope:
        return refuse(rule)
    try:
        signature = codec.unb64(envelope["signature"])
        keys.verify(*key, signing_input(label, envelope), signature)
    except (ValueError, Reject) as error:
        refuse_signature(rule, getattr(error, "rule", None))


def verify_message(data, own_did, resolve, now, store):
    """08 §1, in the order of its receiver rule. Returns the envelope."""
    envelope = parse_message(data)
    require(names.same(envelope["recipient"], own_did), "08.recipient")
    _check_window(parse_time(envelope["created"]), now)
    _check_signature(REQUEST_LABEL, envelope, resolve, "08.signature")
    store.reserve((names.canonical(envelope["did"]), envelope["nonce"]), "08.replay")
    return envelope


def request_hash(envelope):
    return codec.b64url(keys.sha256(signing_input(REQUEST_LABEL, envelope)))


def _parse_response(data):
    require(len(data) <= MAX_BODY, "08.size")
    response = strictjson.read_signed(data, limit=None)
    require(response.get("signature"), "08.r.signature")
    _check_members(response, RESPONSE_REQUIRED, RESPONSE_OPTIONAL | {"signature"}, "08.members")
    require(isinstance(response["success"], bool), "08.type")
    require(all(isinstance(v, str) for k, v in response.items() if k != "success"), "08.type")
    require(response.get("error", ERRORS[0]) in ERRORS, "08.r.error")
    _check_did(response["did"], "08.type")
    _check_base64(response.get("data", ""))
    return response


def verify_response(data, request, resolve, now):
    """08 §2: what the sender of request checks. The text gives no order."""
    response = _parse_response(data)
    created = parse_time(response["created"])
    _check_signature(RESPONSE_LABEL, response, resolve, "08.r.signature")
    require(names.same(response["did"], request["recipient"]), "08.r.did")
    require(response["request_hash"] == request_hash(request), "08.r.request-hash")
    require(response["message_id"] == request["id"], "08.r.message-id")
    _check_window(created, now)
    return response


def identity_headers(envelope):
    """08 §3: the headers that go with an envelope."""
    out = {name: envelope[member] for name, member in HEADERS if member in envelope}
    for key, value in envelope.get("metadata", {}).items():
        out[META_PREFIX + key] = value
    return out


def _check_headers(message, envelope):
    for name, member in HEADERS:
        lines = message.lines(name.lower())
        require(lines == ([envelope[member]] if member in envelope else []), "08.header")
    prefix = META_PREFIX.lower()
    metadata = {key.lower(): value for key, value in envelope.get("metadata", {}).items()}
    for name, value in message.fields:
        if name.lower().startswith(prefix):
            require(metadata.get(name.lower()[len(prefix):]) == value, "08.meta-header")


def verify_http(message, own_did, resolve, now, stores):
    """08 §3 over 03 §5: size, HTTP signature, headers, then the envelope.

    The text fixes no order between the HTTP signature and the headers.
    """
    require(len(message.body) <= MAX_BODY, "08.size")
    path = httpsig.urlsplit(message.url).path
    require((message.method, path) == ("POST", "/messages"), "08.endpoint")
    require(message.lines("content-type") == ["application/json"], "08.endpoint")
    signed = httpsig.verify(message, resolve, now, stores[0])
    require(not signed or '"x-sage-did"' in signed[1], "08.did-coverage")
    _check_headers(message, parse_message(message.body))
    return verify_message(message.body, own_did, resolve, now, stores[1])
