"""The table of new vectors in the errata, section 11.

Every row needs a vector whose name is the name in the row, or starts with it
and a hyphen. A row marked **pos** needs a vector that is not a reject
vector, and every other row needs reject vectors. An item that the row names
must also be named by the description of the vector, or by the rule that
refuses it.
"""

import re
from dataclasses import dataclass

from harness import REF
from rules import VectorError, expect

SECTION = "## 11. New test vectors"
HEADING = re.compile(r"### \d\d (?:card \(in )?`(\w+)`")
CODE = re.compile(r"`([^`]+)`")
# The one row that is not a list of names: it stands for the refused DID forms.
UNNAMED_ROW, UNNAMED_PREFIX, UNNAMED_FORMS = "parse `invalid` additions", "parse-reject", 13


@dataclass(frozen=True)
class Row:
    suite: str
    names: tuple
    positive: bool
    refs: frozenset
    forms: int = 1  # the least number of vectors


def _cells(line):
    """Split a table line at the bars that are outside of code spans."""
    parts, cell, code = [], "", False
    for char in line.strip().strip("|"):
        code ^= char == "`"
        if char == "|" and not code:
            parts.append(cell.strip())
            cell = ""
        else:
            cell += char
    return parts + [cell.strip()]


def _row(suite, line):
    first, _, item = _cells(line)
    refs = frozenset(REF.findall(item))
    expect(refs, f"the row {first} names no item")
    if first == UNNAMED_ROW:
        return Row(suite, (UNNAMED_PREFIX,), False, refs, UNNAMED_FORMS)
    names = tuple(CODE.findall(first))
    expect(names, f"the row {first} names no vector")
    return Row(suite, names, "**pos**" in first, refs)


def rows(text):
    """All rows of section 11, in order."""
    expect(text.count(SECTION) == 1, "the errata has no section 11")
    body = text.split(SECTION)[1].split("\n## ")[0]
    found, suite = [], None
    for line in body.splitlines():
        if line.startswith("### "):
            heading = HEADING.match(line)
            expect(heading, f"unknown heading {line!r}")
            suite = heading[1]
        elif line.startswith("|") and not line.startswith(("| Name |", "|---")):
            found.append(_row(suite, line))
    expect(len(found) > 60, f"only {len(found)} rows found in section 11")
    return found


def _belongs(vector_name, name, names):
    """The longest name of a row that fits is the one that counts."""
    fitting = [other for other in names if vector_name == other or vector_name.startswith(other + "-")]
    return name in fitting and len(name) == max(map(len, fitting))


def _check_name(row, name, vectors, names, refs_of):
    found = [vector for vector in vectors if _belongs(vector["name"], name, names)]
    expect(len(found) >= row.forms, f"{len(found)} vectors for the row, {row.forms} needed")
    for vector in found:
        expect((vector["mode"] == "reject") != row.positive, f"{vector['name']} has mode {vector['mode']}")
        named = set(REF.findall(vector["description"])) | set(refs_of.get(vector["name"], ()))
        expect(named & row.refs,
               f"{vector['name']} names {sorted(named)}, the row {sorted(row.refs)}")
    return {vector["name"] for vector in found}


def check_rows(text, documents, refs):
    """documents: suite -> parsed file; refs: suite -> name -> refs of the rule.

    Returns (number of rows, vectors covered, faults).
    """
    table, covered, faults = rows(text), set(), []
    for row in table:
        vectors = documents.get(row.suite, {}).get("vectors", [])
        names = [name for other in table if other.suite == row.suite for name in other.names]
        for name in row.names:
            try:
                found = _check_name(row, name, vectors, names, refs.get(row.suite, {}))
                covered |= {f"{row.suite}/{vector}" for vector in found}
            except VectorError as error:
                faults.append((f"errata §11 {row.suite}/{name}", str(error)))
    return len(table), covered, faults
