"""Reads the files of a directory and checks every suite."""

import json
from pathlib import Path

import errata
import harness
from rules import RULES, VectorError
from second import READERS, SECOND
from suites import crypto, did, hpke, jcs, rfc9421, session, transport

SUITES = {
    "crypto": crypto.setup, "jcs": jcs.setup, "rfc9421": rfc9421.setup, "hpke": hpke.setup,
    "session": session.setup, "did": did.setup, "transport": transport.setup,
}
HERE = Path(__file__).resolve().parent
ERRATA = HERE.parent.parent / "docs" / "errata-0.9.0-draft.1.md"
# What the inputs and the specification leave open: these values are taken
# from the vector, so an error in them would not be found.
TAKEN = (
    ("did/chain-aliases", "`generated` has no source in the input"),
    ("did/a2a-card-proof-*", "`description` and `updated` of the card are not in the input"),
    ("did/select-skips-bad-pop, select-ignores-flag, select-no-eligible-key",
     "the registry signature: it is the same in all three, but for v, and it is no proof of 06 §4"),
    ("did/card-33-keys", "the 31 added X25519 keys have no labels"),
    ("jcs/case-variant-member", "the response text it starts from is in no other vector"),
    ("session/stale-seq, shared-key-on-peer-session",
     "the records are in no other vector; they are opened instead of rebuilt"),
    ("hpke/resp-ephs-31-bytes", "the 31 bytes are not a part of the valid ephS"),
)
# Where the text can also be read in another way than the vector does.
OPEN = (
    ("did/select-malformed-fails",
     "06 §3.1 skips an entry whose proof does not verify, and no proof verifies for a key that does not decode"),
    ("transport/created-future",
     "61 s are refused only with the recommended MaxClockSkew of 60 s; 03 §5 allows up to 300 s"),
)


def _unique(pairs):
    names = [name for name, _ in pairs]
    if len(set(names)) != len(names):
        raise VectorError("a member name is repeated in the file")
    return dict(pairs)


def parse(data):
    """The vector files must not depend on how a reader treats duplicates."""
    return json.loads(data.decode("utf-8"), object_pairs_hook=_unique)


def load(directory):
    """Returns (suite -> document, faults)."""
    documents, faults = {}, []
    files = {path.stem: path for path in sorted(Path(directory).glob("*.json"))}
    for name in sorted(files.keys() - SUITES.keys()):
        faults.append((name, "unknown suite"))
    for name in SUITES:
        if name not in files:
            faults.append((name, "the file is missing"))
            continue
        try:
            documents[name] = parse(files[name].read_bytes())
        except (ValueError, VectorError) as error:
            faults.append((name, f"not readable: {error}"))
    return documents, faults


def check_suite(documents, name, only=None):
    try:
        return harness.check_document(documents[name], name, SUITES[name], only)
    except (KeyError, TypeError, AttributeError, VectorError) as error:
        return dict.fromkeys(harness.MODES, 0), [(name, f"unknown form of the file: {error!r}")]


def rule_refs(documents):
    """suite -> vector name -> refs of the rule that refuses the vector."""
    refs = {}
    for name, document in documents.items():
        rejects = harness.make_suite(document, name, SUITES[name]).rejects
        refs[name] = {vector: RULES[case.rule].refs for vector, case in rejects.items()}
    return refs


def other_names(documents):
    """The vectors that name another rule than the one that refuses them."""
    return [(f"{name}/{vector}", case.names) for name, document in documents.items()
            for vector, case in harness.make_suite(document, name, SUITES[name]).rejects.items()
            if case.names]


def second_rules():
    """The vectors that break more than one rule, with the reason."""
    return [(name, entry.reason + (f". Sharper: {entry.note}" if entry.note else ""))
            for name, entry in SECOND.items()]


def check_errata(documents):
    """Returns (rows, names covered, faults)."""
    try:
        return errata.check_rows(ERRATA.read_text(encoding="utf-8"), documents, rule_refs(documents))
    except (KeyError, TypeError, AttributeError, VectorError) as error:
        return 0, set(), [("errata §11", f"cannot be compared: {error!r}")]
