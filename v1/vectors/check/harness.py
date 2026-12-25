"""Runs the vectors of one file and collects every fault.

A positive vector (deterministic or verify) has a function that recomputes or
verifies it. A reject vector has a Case, and four things are checked:

1. the verification path refuses the input, by the rule of the Case;
2. the valid input that the Case starts from is accepted by the same path;
3. the one change of the Case, made to that valid input, gives the input of
   the vector exactly (signatures are recomputed, so they are checked too);
4. with the rule waived, the outcome is the one that the Case states: the
   input is accepted ("only"), or a second rule refuses it.
"""

import json
import re
import traceback
from dataclasses import dataclass
from typing import Callable

from rules import RULES, Reject, VectorError, expect, waive

SPEC_VERSION = "0.9.0-draft.1.1"
MODES = ("deterministic", "verify", "reject")
DOCUMENT_MEMBERS = {"suite", "spec_version", "generator", "description", "vectors"}
VECTOR_MEMBERS = {"name", "mode", "description", "input", "output"}
REF = re.compile(r"E\d\d-\d\d|DP-\d|\d\d §\d+")
STEP = re.compile(r"03 §5 step (\d)")
ONLY = "only"  # no other rule refuses the input
BLOCKED = "blocked"  # the path cannot go on without the rule


@dataclass(frozen=True)
class Case:
    """How a reject vector follows from a valid input.

    pair returns (valid input, input of the vector). then is what happens
    when the rule is waived. names says why the vector names another rule
    than the one that refuses it, if that is so. facts checks something about
    the input of the vector itself, and raises VectorError.
    """

    rule: str
    pair: Callable
    then: str = ONLY
    names: str = ""
    facts: Callable = None


@dataclass
class Suite:
    name: str
    vectors: dict  # name -> vector
    run: Callable = None  # input -> anything, or Reject
    positives: dict = None  # name -> function(input, output)
    rejects: dict = None  # name -> Case

    def input(self, name):
        expect(name in self.vectors, f"needs the vector {name}, which is missing")
        return self.vectors[name]["input"]

    def output(self, name):
        expect(name in self.vectors, f"needs the vector {name}, which is missing")
        return self.vectors[name]["output"]


def shape(value, required, optional=()):
    """The members of an object are exactly those the checker understands."""
    expect(isinstance(value, dict), "an object is expected")
    missing = set(required) - value.keys()
    unknown = value.keys() - set(required) - set(optional)
    expect(not missing, f"missing members {sorted(missing)}")
    expect(not unknown, f"unknown members {sorted(unknown)}")
    return value


def dump(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def compare(found, wanted, what):
    """Compare JSON values with their types (true is not 1)."""
    if dump(found) == dump(wanted):
        return
    if isinstance(found, dict) and isinstance(wanted, dict):
        names = [k for k in sorted(found.keys() | wanted.keys())
                 if dump(found.get(k)) != dump(wanted.get(k))]
        raise VectorError(f"{what} differs in {names}")
    raise VectorError(f"{what} differs: {dump(found)[:80]} is not {dump(wanted)[:80]}")


def _check_references(vector, case):
    """The vector's description names the rule, and for 03 the step."""
    rule, text = RULES[case.rule], vector["description"]
    named = set(REF.findall(text.partition(": ")[0]))
    matches = bool(named & set(rule.refs))
    expect(named, "the description names no rule")
    expect(matches or case.names, f"names {sorted(named)}, but {case.rule} {rule.refs} refuses it")
    expect(not (matches and case.names), "names the rule after all; the note is out of date")
    steps = {int(step) for step in STEP.findall(text)}
    expect(steps <= {rule.step}, f"names step {steps} of 03 §5, but step {rule.step} refuses it")


def _outcome(run, value):
    try:
        run(value)
    except Reject as error:
        return error
    return None


def _outcome_without(run, value, rule):
    with waive(rule):
        try:
            error = _outcome(run, value)
        except VectorError:
            raise
        except Exception:  # the path met what the rule exists to exclude
            return BLOCKED
    if error is None:
        return ONLY
    return BLOCKED if error.rule == rule else error.rule


def _check_reject(suite, vector, case):
    output = shape(vector["output"], {"reject", "code"})
    expect(output["reject"] is True, "output.reject is not true")
    refused = _outcome(suite.run, vector["input"])
    expect(refused is not None, "the input is accepted")
    expect(refused.rule == case.rule, f"refused by {refused}, not by {case.rule}")
    expect(output["code"] == refused.code, f"code {output['code']!r}, but {refused} has {refused.code!r}")
    if case.facts:
        case.facts(vector["input"])
    good, bad = case.pair()
    refused = _outcome(suite.run, good)
    expect(refused is None, f"the valid input it starts from is refused by {refused}")
    compare(vector["input"], bad, "the input, compared with the change made to the valid input,")
    then = _outcome_without(suite.run, vector["input"], case.rule)
    expect(then == case.then, f"without {case.rule} the outcome is {then!r}, not {case.then!r}")
    _check_references(vector, case)


def check_vector(suite, vector):
    """Raise VectorError when the vector does not hold."""
    shape(vector, VECTOR_MEMBERS)
    name, mode = vector["name"], vector["mode"]
    expect(mode in MODES, f"unknown mode {mode!r}")
    expect(isinstance(vector["description"], str) and vector["description"], "no description")
    if mode == "reject":
        expect(name in suite.rejects, "unknown reject vector")
        _check_reject(suite, vector, suite.rejects[name])
        return
    expect(name in suite.positives, f"unknown {mode} vector")
    wanted_mode, function = suite.positives[name]
    expect(mode == wanted_mode, f"mode is {mode}, not {wanted_mode}")
    function(vector["input"], vector["output"])


def guarded(function, *args):
    """The text of the fault, or None."""
    try:
        function(*args)
    except VectorError as error:
        return str(error)
    except Reject as error:
        return f"refused by {error}"
    except Exception as error:  # an input form that the checker does not understand
        where = traceback.extract_tb(error.__traceback__)[-1]
        return f"{type(error).__name__}: {error} ({where.name}, line {where.lineno})"
    return None


def _check_header(document, name):
    shape(document, DOCUMENT_MEMBERS)
    expect(document["suite"] == name, f"suite is {document['suite']!r}")
    expect(document["spec_version"] == SPEC_VERSION, f"spec_version {document['spec_version']!r}")
    for member in ("generator", "description"):
        expect(isinstance(document[member], str) and document[member], f"no {member}")
    names = [vector.get("name") for vector in document["vectors"]]
    expect(len(set(names)) == len(names), "a vector name is repeated")


def make_suite(document, name, factory):
    suite = Suite(name, {vector["name"]: vector for vector in document["vectors"]})
    factory(suite)
    return suite


def check_document(document, name, factory, only=None):
    """Check one file, or the vectors in only. Returns (counts, faults)."""
    faults = []
    problem = guarded(_check_header, document, name)
    if problem:
        return dict.fromkeys(MODES, 0), [(name, problem)]
    suite = make_suite(document, name, factory)
    for missing in sorted((suite.positives.keys() | suite.rejects.keys()) - suite.vectors.keys()):
        faults.append((f"{name}/{missing}", "the vector is missing"))
    counts = dict.fromkeys(MODES, 0)
    for vector in document["vectors"]:
        if only and vector["name"] not in only:
            continue
        problem = guarded(check_vector, suite, vector)
        if problem:
            faults.append((f"{name}/{vector['name']}", problem))
        else:
            counts[vector["mode"]] += 1
    return counts, faults
