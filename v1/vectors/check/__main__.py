"""Check the test vectors against the text of the specification.

Usage: python3 -B v1/vectors/check/__main__.py [directory]

The exit code is 0 only if every vector is understood and holds, and every
row of errata section 11 has a vector.
"""

import sys
from pathlib import Path

import checker
from harness import MODES


def _table(counts):
    lines = [f"{'suite':<12}" + "".join(f"{mode:>15}" for mode in MODES) + f"{'total':>8}"]
    totals = {mode: sum(row[mode] for row in counts.values()) for mode in MODES}
    for name, row in {**counts, "total": totals}.items():
        cells = "".join(f"{row[mode]:>15}" for mode in MODES)
        lines.append(f"{name:<12}{cells}{sum(row.values()):>8}")
    return "\n".join(lines)


def _list(title, pairs):
    if pairs:
        print(f"\n{title}")
        for name, text in pairs:
            print(f"  {name}: {text}")


def main(arguments):
    if len(arguments) > 1:
        print(__doc__)
        return 2
    directory = Path(arguments[0]) if arguments else checker.HERE.parent
    documents, faults = checker.load(directory)
    counts = {}
    for name in documents:
        counts[name], found = checker.check_suite(documents, name)
        faults += found
    rows, covered, found = checker.check_errata(documents)
    faults += found
    print("Vectors that hold:")
    print(_table(counts))
    print(f"\nErrata section 11: {rows} rows, {len(covered)} vectors belong to them.")
    if not faults:
        _list("Refused by another rule than the one that the vector names:", checker.other_names(documents))
        _list("Breaks more than one rule (second.py):", checker.second_rules())
        _list("Breaks one rule, but a receiver may refuse it for a reason of its own:",
              checker.READERS.items())
        _list("The text leaves room for another reading:", checker.OPEN)
        _list("Taken from the vector, not derived:", checker.TAKEN)
    _list("FAULTS", faults)
    print(f"\n{'FAILED: ' + str(len(faults)) + ' faults' if faults else 'OK'}")
    return 1 if faults else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
