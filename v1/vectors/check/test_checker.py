"""The checker accepts the published files and reports every small change."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

import checker
import codec
import ed25519
import errata
import handshake
import mutations as m
import strictjson

DOCUMENTS, UNREADABLE = checker.load(checker.HERE.parent)
MODE = {"deterministic": "verify", "verify": "deterministic", "reject": "verify"}


def every_vector():
    for suite, document in DOCUMENTS.items():
        for vector in document["vectors"]:
            yield suite, document, vector


class PublishedFiles(unittest.TestCase):
    def test_every_vector_holds(self):
        self.assertEqual(UNREADABLE, [])
        for suite in DOCUMENTS:
            self.assertEqual(checker.check_suite(DOCUMENTS, suite)[1], [])
        self.assertEqual(checker.check_errata(DOCUMENTS)[2], [])


class ChangesOfOneVector(unittest.TestCase):
    """One change of each kind in every vector."""

    def assert_reported(self, document, suite, name, change):
        self.assertTrue(m.is_reported(document, suite, name), f"{suite}/{name}: {change} is not reported")

    def flip_one(self, part, number):
        for suite, document, vector in every_vector():
            paths = m.leaves(vector[part], (part,))
            if paths:
                path = paths[number % len(paths)]
                changed = m.flip(document, vector["name"], path)
                self.assert_reported(changed, suite, vector["name"], f"a change of {path}")

    def test_changed_input(self):
        self.flip_one("input", 0)
        self.flip_one("input", 5)

    def test_changed_output(self):
        self.flip_one("output", 3)

    def test_undone(self):
        for suite, document, vector in every_vector():
            if vector["mode"] == "reject":
                changed = m.undo(document, suite, vector["name"])
                self.assert_reported(changed, suite, vector["name"], "the valid input")

    def test_swapped_code(self):
        codes = sorted({v["output"]["code"] for _, _, v in every_vector() if v["mode"] == "reject"})
        for suite, document, vector in every_vector():
            if vector["mode"] == "reject":
                path = ("output", "code")
                changed = m.edit(document, vector["name"], path, lambda c: codes[codes.index(c) - 1])
                self.assert_reported(changed, suite, vector["name"], "another code")

    def test_extra_member(self):
        for suite, document, vector in every_vector():
            for path in ((), ("input",), ("output",)):
                changed = m.add_member(document, vector["name"], path)
                self.assert_reported(changed, suite, vector["name"], f"an extra member in {path}")

    def test_removed_vector_and_other_mode(self):
        for suite, document, vector in every_vector():
            name = vector["name"]
            self.assert_reported(m.remove_vector(document, name), suite, name, "the removal")
            changed = m.edit(document, name, ("mode",), MODE.get)
            self.assert_reported(changed, suite, name, "another mode")


class ChangesOfAFile(unittest.TestCase):
    def reported(self, suite, change):
        document = copy.deepcopy(DOCUMENTS[suite])
        change(document)
        return m.is_reported(document, suite, "none")

    def test_header(self):
        for suite in DOCUMENTS:
            for member in ("suite", "spec_version"):
                self.assertTrue(self.reported(suite, lambda d: d.update({member: d[member] + "0"})))
            for member in ("generator", "description", "vectors"):
                self.assertTrue(self.reported(suite, lambda d: d.pop(member)))
            self.assertTrue(self.reported(suite, lambda d: d.update(extra="x")))

    def test_unknown_or_repeated_vector(self):
        for suite in DOCUMENTS:
            self.assertTrue(self.reported(suite, lambda d: d["vectors"].append(d["vectors"][0])))
            renamed = m.edit(DOCUMENTS[suite], DOCUMENTS[suite]["vectors"][0]["name"], ("name",), str.upper)
            self.assertTrue(m.is_reported(renamed, suite))

    def test_unknown_and_missing_file(self):
        with tempfile.TemporaryDirectory() as directory:
            for suite in list(DOCUMENTS)[1:]:
                source = checker.HERE.parent / f"{suite}.json"
                (Path(directory) / source.name).write_bytes(source.read_bytes())
            (Path(directory) / "other.json").write_text("{}")
            faults = dict(checker.load(directory)[1])
        self.assertEqual(faults, {"other": "unknown suite", list(DOCUMENTS)[0]: "the file is missing"})

    def test_repeated_member_in_the_file(self):
        with self.assertRaises(checker.VectorError):
            checker.parse(b'{"suite":"jcs","suite":"jcs"}')

    def test_wrong_reference_in_a_description(self):
        for suite, name in (("rfc9421", "too-old"), ("hpke", "resp-task"), ("jcs", "bom")):
            changed = m.edit(DOCUMENTS[suite], name, ("description",),
                             lambda text: "E99-99" + text[text.index(":"):])
            self.assertTrue(m.is_reported(changed, suite, name))


class ResponsesOfAHandshake(unittest.TestCase):
    """A changed response of 04 §6 must break one rule and no other."""

    def setUp(self):
        self.document = DOCUMENTS["hpke"]
        self.suite = checker.harness.make_suite(self.document, "hpke", checker.SUITES["hpke"])

    def test_other_rules_accept(self):
        others = {name: case.then for name, case in self.suite.rejects.items()
                  if name.startswith("resp-") and case.then != checker.harness.ONLY}
        self.assertEqual(others, {"resp-ephs-31-bytes": "04.r.ack"})

    def fault(self, name, change):
        """The fault that is reported when members of the response change."""
        def replaced(text):
            response = json.loads(text)
            return strictjson.canonical({**response, **change(response)}).decode()

        changed = m.edit(self.document, name, ("input", "response"), replaced)
        return dict(checker.check_suite({"hpke": changed}, "hpke", {name})[1])[f"hpke/{name}"]

    def test_malformed_signature(self):
        """A signature with an R that is no point breaks a second rule."""
        def no_point(response):
            for bit in range(256):
                data = bytearray(codec.unb64url(response["sigB64"]))
                data[bit // 8] ^= 1 << bit % 8
                if ed25519.decode(bytes(data[:32])) is None:
                    return {"sigB64": codec.b64url(bytes(data))}
            raise AssertionError("no such change")

        def large_s(response):
            data = codec.unb64url(response["sigB64"])
            number = int.from_bytes(data[32:], "little") + ed25519.L
            return {"sigB64": codec.b64url(data[:32] + number.to_bytes(32, "little"))}

        for change in (no_point, large_s):
            self.assertIn("no well-formed signature", self.fault("resp-sig-bad", change))

    def test_ack_tag_of_the_valid_response(self):
        """With the tag of the valid response, the ackTag is wrong as well."""
        valid = json.loads(self.suite.output("response-envelope")["response"])
        label = self.suite.input("response-envelope")["key_label"]
        for name in ("resp-kid-129-characters", "resp-ephs-low-order"):
            found = self.fault(name, lambda response: handshake.sign_response(
                {**response, "ackTagB64": valid["ackTagB64"]}, label))
            self.assertIn("compared with the change", found)


class ErrataTable(unittest.TestCase):
    def test_every_row_needs_its_vector(self):
        """Without the vectors that carry its name, a row is reported."""
        table = errata.rows(checker.ERRATA.read_text(encoding="utf-8"))
        refs = checker.rule_refs(DOCUMENTS)
        text = checker.ERRATA.read_text(encoding="utf-8")
        for row in table:
            document = DOCUMENTS[row.suite]
            kept = [v for v in document["vectors"] if not v["name"].startswith(row.names[0])]
            changed = {**DOCUMENTS, row.suite: {**document, "vectors": kept}}
            faults = errata.check_rows(text, changed, refs)[2]
            self.assertTrue(faults, f"{row.suite}/{row.names[0]}")


if __name__ == "__main__":
    unittest.main()
