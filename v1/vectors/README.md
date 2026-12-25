# Test vectors

Version: 0.9.0-draft.1.1. This version is a draft, and its vectors can change
until it is released. An implementation that checks them pins a commit of
this repository and moves the pin deliberately.

One JSON file per suite. Each file is produced by a reference generator and
checked by every conforming implementation. The files are normative
(`spec/00-overview.md` §6); a regeneration that changes any input or output
byte is a specification change.

## File format

```json
{
  "suite": "rfc9421",
  "spec_version": "0.9.0-draft.1.1",
  "generator": "sage-core-vectors 0.9.0-draft.1.1",
  "description": "...",
  "vectors": [
    {
      "name": "request-ed25519",
      "mode": "deterministic",
      "description": "...",
      "input": { "...": "..." },
      "output": { "...": "..." }
    }
  ]
}
```

- `mode`: `deterministic` (recompute `output` from `input` and compare),
  `verify` (run the verification path on `output`; the generating side drew
  randomness, so bytes differ between generators but must always verify)
  or `reject` (the input MUST be rejected).
- `reject` output: `output` holds
  `{"reject": true, "code": "<diagnostic>"}`. The code is informative
  (implementations report it locally only, `spec/00-overview.md` §7.5); the
  test is that the input is rejected, at the stage named in the vector
  description.
- The `rfc9421` vectors derive the verification key from `key_label`. They
  test the signature base and the signature, not resolution or key
  selection (`spec/06-did-sage.md` §3.1); a P-256 key cannot be published
  in a record (`spec/01-crypto.md` §1).
- Verify-mode RFC 9421 vectors are checked at the verification time
  `now = created` (and `created + 1` for responses), not with the freshness
  check disabled.
- Binary values are lower-case hex without a prefix. HTTP header values,
  DIDs, labels and JSON documents are plain strings.
- Every private key is derived from a label: `seed = SHA-256(label)`. Ed25519
  uses the 32 bytes as the RFC 8032 seed; secp256k1 and X25519 use them as the
  scalar; P-256 reduces them modulo the group order. The labels are in the
  inputs so vectors can be reproduced without any other secret.
- The part of a label after `sage-spec/vectors/` starts with the kind of the
  key (`ed25519/agent-a`). Under `hpke/`, `enc-private` and the ephemeral keys
  are X25519 scalars.

## Input forms of the reject vectors

A reject vector is one small change of a valid input, and its description
says which rule refuses it. Some deterministic vectors use the same forms.

| Suite | Input | Meaning |
|---|---|---|
| `crypto` | `alg`, `public_key`, `message`, `signature` | A signature to verify |
| `jcs` | `json`, or `json_hex` for bytes that a JSON string cannot hold | A text read as a signed object (`spec/02-jcs.md` §2) |
| `did` | `did` | A string to parse |
| `did` | `record` | A registry record; the input is refused when it yields no signing key |
| `did` | `card_json`, `record` | An agent card as received, and the record of its DID |
| `hpke` | `envelope`, `recipient`, `key_label`, `kem_label` | An init in its WireMessage, as the agent `recipient` receives it; `kem_label` is the key pair of that agent |
| `hpke` | `response` and the members that name the init | A response, as the sender of that init receives it |
| `hpke` | `record` | A registry record; the input is refused when it yields no KEM key |
| `rfc9421` | `fields`, `body`, and `method` and `url`, or `status` and `request` | A message as received |
| `session` | `seed`, `receiver`, `record`, `aad` | A record as the peer in the role `receiver` (`initiator` or `responder`) gets it, in the session of `seed` |
| `transport` | `envelope`, `recipient`, `key_label` | A WireMessage, as the agent `recipient` receives it |
| `transport` | `response`, `request`, `key_label`, `request_key_label` | A WireResponse, as the sender of `request` receives it |
| `transport` | `fields`, `body`, `method`, `url`, `recipient`, `key_label` | The HTTP request, as the endpoint of the agent `recipient` receives it |

Members that several forms share:

- `verify_at`: the time of the receiver, in Unix seconds. No other clock is
  used, and `MaxClockSkew` has its recommended value of 60 seconds.
- `prior`: the messages or records that the same receiver accepted before, in
  order and at the same time. Without it, the receiver has seen nothing.
- `rejected_first`: the messages that the same receiver refused before, in
  order. They must leave no trace: the input is then accepted. `output` lists
  the diagnostic codes in `rejected_first`.
- `fields`: the header field lines as `[name, value]`, in the order received.
  A name may occur twice.
- `record`: `did`, `is_active`, `keys` and, where they matter, `endpoint` and
  `kem_public_key` (the dedicated KEM field, `public_kem_key` in
  `spec/06-did-sage.md` §3). An entry of `keys` has the `type`, the
  `key_data`, the `signature` and the flag `verified` that the registry
  returns; the flag decides nothing.
- `body_size`: the size of the body in bytes. The body is `body` followed by
  spaces up to that size.
- `key_label`: the key of the signer. In the suites `rfc9421`, `hpke` and
  `transport`, the DID that the message names resolves to an active record
  that lists this key, and `request_key_label` is the same for the request.
  This holds also when the DID was changed, so that the resolution never
  refuses the input.

## Suites

| Suite | Vectors | Positive | Reject | Covers |
|---|---|---|---|---|
| `crypto` | 18 | 5 | 13 | Ed25519, secp256k1 (Keccak-256, RFC 6979, `r||s||v`), P-256 (SHA-256, raw `r||s`, low-S), key identifier; refused keys, encodings and algorithms |
| `jcs` | 15 | 4 | 11 | RFC 8785 Appendix A and section 3.2.3 samples, an agent-card-shaped object, number formatting; strict reading of signed JSON |
| `rfc9421` | 39 | 5 | 34 | Signed request per algorithm (signature base, `Signature-Input`, `Signature`, `Content-Digest`), response signature bound with `;req`; the verification steps of `spec/03-rfc9421.md` §5 |
| `hpke` | 40 | 8 | 32 | `info` and export-context strings, X25519 E2E secret, combiner, traffic keys, ack tag, exporter round trip; init and response of the handshake, selection of the KEM key |
| `session` | 15 | 6 | 9 | Seed and id derivation, records at seq 0 and after key rotation, directional keys with AAD; the session of a handshake, replay window, refused records |
| `did` | 44 | 10 | 34 | Grammar (accepted and rejected forms), chain aliases, key proof of possession (Ed25519, secp256k1), selection of the signing key, A2A card proof and its checks |
| `transport` | 41 | 4 | 37 | Domain-separation labels, signed WireMessage and WireResponse, identity headers, the failure object; refused messages, responses and HTTP requests (`spec/08-transport.md`) |
| Total | 212 | 42 | 170 | |

Positive vectors are those of the modes `deterministic` and `verify`.

## Checking the vectors

`check/` is a checker that was written from the text of the specification
alone. It uses only the Python standard library (3.11 or later) and shares no
code with the generator. From the root of the repository:

```bash
python3 -B v1/vectors/check/__main__.py [directory]                   # the vectors
python3 -B -m unittest discover -s v1/vectors/check -p 'test_*.py'    # the checker itself
```

The checker recomputes or verifies every positive vector. For a reject vector
it checks that the rule named in the description refuses the input, that the
valid input it starts from is accepted, that the one change to that input
gives the vector exactly, and that a receiver that does not know the rule
would accept the input. The vectors that break a second rule are listed with
the reason in `check/second.py`; any other is an error. An unknown suite,
mode, member or vector is an error, and so is a row of the errata §11 without
a vector. The command lists the values that it could not derive, the vectors
that another rule refuses than the one they name, those that break a second
rule, and those where the text of the specification leaves room. The exit code
is 0 only if everything holds.

## Regenerating

The files are generated by the package `core/vectors/suites` of the Go
implementation. In the core module of that implementation,
`go test ./vectors/suites -run <name> -update` writes them to its `testdata`
folder. They are copied here without a change and must pass the checker above.
