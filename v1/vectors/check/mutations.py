"""Small changes to vector files, to test that the checker reports them.

Every change returns a new document; the original is not modified.
"""

import copy

import checker

SWAP = {"0": "1", "1": "0", "a": "b", "A": "B"}


def leaves(value, path=()):
    """The paths of all scalars inside a value."""
    if isinstance(value, dict):
        return [leaf for key, item in value.items() for leaf in leaves(item, path + (key,))]
    if isinstance(value, list):
        return [leaf for key, item in enumerate(value) for leaf in leaves(item, path + (key,))]
    return [path]


def containers(value, path=()):
    """The paths of all objects inside a value, itself included."""
    if isinstance(value, dict):
        inner = [p for key, item in value.items() for p in containers(item, path + (key,))]
        return [path] + inner
    if isinstance(value, list):
        return [p for key, item in enumerate(value) for p in containers(item, path + (key,))]
    return []


def changed(value):
    """The scalar with one bit, digit or letter changed."""
    if isinstance(value, bool):
        return not value
    if isinstance(value, int):
        return value + 1
    if value is None or value == "":
        return "x"
    at = len(value) // 2
    return value[:at] + SWAP.get(value[at], "0") + value[at + 1:]


def edit(document, name, path, function):
    """Replace the value at a path of one vector by function(value)."""
    out = copy.deepcopy(document)
    target = vector(out, name)
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = function(target[path[-1]])
    return out


def vector(document, name):
    return next(item for item in document["vectors"] if item["name"] == name)


def flip(document, name, path):
    return edit(document, name, path, changed)


def drop_member(document, name, path):
    return edit(document, name, path[:-1],
                lambda parent: {key: item for key, item in parent.items() if key != path[-1]})


def add_member(document, name, path):
    if not path:
        out = copy.deepcopy(document)
        vector(out, name)["extra"] = "x"
        return out
    return edit(document, name, path, lambda parent: {**parent, "extra": "x"})


def remove_vector(document, name):
    return {**document, "vectors": [item for item in document["vectors"] if item["name"] != name]}


def undo(document, suite, name):
    """A reject vector whose input is the valid one it starts from."""
    case = checker.harness.make_suite(document, suite, checker.SUITES[suite]).rejects[name]
    good, _ = case.pair()
    return edit(document, name, ("input",), lambda _: good)


def is_reported(document, suite, name=None):
    """Check the changed file, or only one vector and the file around it."""
    _, faults = checker.check_suite({suite: document}, suite, {name} if name else None)
    return bool(faults)
