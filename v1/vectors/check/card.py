"""07-a2a.md: building, signing and verifying an agent card."""

import codec
import did as names
import keys
import strictjson
from rules import Reject, refuse, refuse_signature, require

CONTEXT = [
    "https://www.w3.org/ns/did/v1",
    "https://w3id.org/security/suites/ed25519-2020/v1",
    "https://w3id.org/security/suites/secp256k1-2019/v1",
]
KEY_TYPES = {
    "ed25519": "Ed25519VerificationKey2020",
    "secp256k1": "EcdsaSecp256k1VerificationKey2019",
    "x25519": "X25519KeyAgreementKey2019",
}
PROOF_TYPES = {"ed25519": "Ed25519Signature2020", "secp256k1": "EcdsaSecp256k1Signature2019"}
DEFAULT_CAPABILITIES = ["message-signing", "message-verification"]
MAX_ENTRIES = 32
TEXT_MEMBERS = ("id", "name", "description", "created", "updated")
PROOF_MEMBERS = ("type", "created", "verificationMethod", "proofPurpose", "proofValue")


def key_entry(did, number, kind, data):
    return {
        "id": f"{did}#key-{number}",
        "type": KEY_TYPES[kind],
        "controller": did,
        "publicKeyBase58": codec.b58(data),
        "publicKeyHex": data.hex(),
    }


def build(did, name, description, endpoint, created, updated, key_list):
    """The card of 07 §1 without a proof, for a record without capabilities."""
    return {
        "@context": CONTEXT,
        "id": did,
        "type": ["Agent", "AIAgent"],
        "name": name,
        "description": description,
        "publicKey": [key_entry(did, i + 1, *key) for i, key in enumerate(key_list)],
        "service": [{"type": "MessageService", "uri": endpoint}],
        "capabilities": DEFAULT_CAPABILITIES,
        "created": created,
        "updated": updated,
    }


def signing_input(card):
    return strictjson.canonical(strictjson.without(card, "proof"))


def add_proof(card, label, created, number=1):
    kind = keys.kind_of(label)
    proof = {
        "type": PROOF_TYPES[kind],
        "created": created,
        "verificationMethod": f"{card['id']}#key-{number}",
        "proofPurpose": "assertionMethod",
        "proofValue": codec.b58(keys.sign(label, signing_input(card))),
    }
    return {**card, "proof": proof}


def _texts(value, members):
    return isinstance(value, dict) and all(isinstance(value.get(m), str) for m in members)


def _check_shape(card):
    require(_texts(card, TEXT_MEMBERS), "07.members")
    for member in ("publicKey", "service"):
        require(isinstance(card.get(member), list), "07.members")
        require(len(card[member]) <= MAX_ENTRIES, "07.count")
        require(all(isinstance(entry, dict) for entry in card[member]), "07.members")
    require(_texts(card.get("proof"), PROOF_MEMBERS), "07.members")
    for entry in card["publicKey"]:
        require(_texts(entry, ("id", "type", "controller")), "07.members")


def _key_bytes(entry):
    """07 §1: both encodings are there and hold the same bytes.

    A lenient reader takes publicKeyHex, or else publicKeyBase58.
    """
    found = []
    for member, decode in (("publicKeyHex", codec.unhex), ("publicKeyBase58", codec.unb58)):
        try:
            found.append(decode(entry.get(member)))
        except ValueError:
            refuse("07.key-encodings")
    require(len(found) == 2 and found[0] == found[1], "07.key-encodings")
    return found[0]


def _method_entry(card):
    """07 §3 steps 2 and 3, up to the choice of the key entry."""
    method = card["proof"]["verificationMethod"]
    base, fragment = names.split_key_url(method, "07.method")
    require(fragment and names.same(base, card["id"]), "07.method")
    found = [entry for entry in card["publicKey"] if entry["id"] == method]
    require(len(found) == 1, "07.key-entry")
    require(found[0]["controller"] == card["id"], "07.controller")
    return found[0]


def _proof_kind(entry, proof):
    for kind, proof_type in PROOF_TYPES.items():
        if (entry["type"], proof["type"]) == (KEY_TYPES[kind], proof_type):
            return kind
    refuse("07.types")
    by_key = {KEY_TYPES[kind]: kind for kind in PROOF_TYPES}
    by_proof = {proof_type: kind for kind, proof_type in PROOF_TYPES.items()}
    return by_key.get(entry["type"]) or by_proof[proof["type"]]


def verify_card(text):
    """07 §3 steps 1 to 4. Returns the card, the kind and bytes of its key."""
    card = strictjson.read_signed(text)
    _check_shape(card)
    encoded = {entry["id"]: _key_bytes(entry) for entry in card["publicKey"]}
    entry = _method_entry(card)
    kind = _proof_kind(entry, card["proof"])
    require(card["proof"]["proofPurpose"] == "assertionMethod", "07.purpose")
    try:
        signature = codec.unb58(card["proof"]["proofValue"])
        keys.verify(kind, encoded[entry["id"]], signing_input(card), signature)
    except (ValueError, Reject) as error:
        refuse_signature("07.signature", getattr(error, "rule", None))
    return card, kind, encoded[entry["id"]]


def verify_with_record(text, record):
    """07 §3 step 5 and the endpoint rule after it."""
    card, kind, data = verify_card(text)
    require(names.same(card["id"], record["did"]), "07.key-registered")
    require(record["is_active"], "06.inactive")
    eligible = [
        (k, keys.decode_point(k, d) if k == "secp256k1" else d)
        for k, d in names.eligible_signing_keys(record)
    ]
    own = keys.decode_point(kind, data) if kind == "secp256k1" else data
    require((kind, own) in eligible, "07.key-registered")
    uris = [s.get("uri") for s in card["service"] if s.get("type") == "MessageService"]
    require(uris == [record["endpoint"]], "07.endpoint")
    return card
