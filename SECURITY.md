# Security Policy

## Reporting a vulnerability

Please do not open a public issue for security problems.

Use GitHub's private vulnerability reporting for this repository:
https://github.com/SAGE-X-project/sage-spec/security/advisories/new

Include the document and the rule or section, the version of the specification,
the commit, and what an attacker can do when an implementation follows the text.
You will receive an acknowledgement within 5 business days. We aim to publish a
correction and an advisory within 90 days of the report; if it takes longer we
will tell you why and agree a disclosure date with you.

## Scope

This repository has the specification, not an implementation. In scope are:

- The text: a rule, or a missing rule, that makes an implementation accept what
  it must refuse, reveal what it must keep secret, or stop working on a crafted
  message
- The test vectors, when they ask for such behaviour
- The scripts and CI workflows of this repository

Please report a problem of an implementation in its own repository:
[sage](https://github.com/SAGE-X-project/sage/security/advisories/new) (Go),
[rs-sage-core](https://github.com/SAGE-X-project/rs-sage-core/security/advisories/new) (Rust),
[sage-contracts](https://github.com/SAGE-X-project/sage-contracts/security/advisories/new) or
[sage-gateway](https://github.com/SAGE-X-project/sage-gateway/security/advisories/new).
If you do not know where the problem is, report it here and we pass it on.

## Versions

Every version is a draft or a design, and none has a release. Corrections go to
`main`.

| Version | Corrections |
|---|---|
| 0.9.0-draft.1.1 (`v1/`) | Yes, with an entry in [`v1/CHANGELOG.md`](v1/CHANGELOG.md) |
| 0.10.0 (`spec/`, `profiles/`) and 0.11.0 (`profiles/sage-0.11.0`) | Yes, with an entry in [`CHANGELOG.md`](CHANGELOG.md) |
| Earlier drafts and the historical vectors in `vectors/` | No |

## Credit

Credit is given to reporters unless they ask otherwise.
