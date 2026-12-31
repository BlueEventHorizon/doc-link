"""`named_documents`（値を並べる引数の読み取りと、名指しされた文書を決めること）のテスト。

理由ごとの区別と、節の範囲の細かい例は、使う側の `list-sections` のテストが持つ。
"""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_support import ProjectTestCase  # noqa: E402

from document_reading import Problem, read_text  # noqa: E402
from markdown_reader import read_document  # noqa: E402
from named_documents import (  # noqa: E402
    MAX_DOCUMENTS,
    UNRESOLVED_ID,
    NamedDocuments,
    Unexamined,
    locate_all,
    requested_documents,
    requested_values,
    sections_of,
)
from target_spec import TargetSpecError  # noqa: E402


class LocateAllTest(ProjectTestCase):
    def setUp(self):
        super().setUp()
        self.root = self.root.resolve()
        self.read_paths = []
        self.write("a.md", "A")
        self.write("b.md", "B")
        self.write("bad.md", b"\xff")
        (self.root / "link.md").symlink_to(self.root / "a.md")

    def read(self, path):
        self.read_paths.append(path)
        return read_text(self.root, path)

    def locate(self, *values, ids=None):
        def locate_by_id(dlid):
            if dlid not in (ids or {}):
                raise Unexamined(UNRESOLVED_ID, f"決まらない: {dlid}")
            return ids[dlid]

        documents = NamedDocuments(self.root, False, self.read)
        named, unexamined = locate_all(values, documents, locate_by_id)
        return [(n.path, n.document, n.requested) for n in named], unexamined

    def test_the_same_entity_is_one_document_and_is_read_once(self):
        values = ["b.md", "link.md", "dl-aaaaaa", str(self.root / "a.md")]
        named, unexamined = self.locate(*values, ids={"dl-aaaaaa": "a.md"})
        self.assertEqual(named, [("b.md", "B", ["b.md"]), ("link.md", "A", values[1:])])
        self.assertEqual(unexamined, [])
        self.assertEqual(self.read_paths, ["b.md", "link.md"])

    def test_what_cannot_be_examined_is_returned_with_the_rest(self):
        named, unexamined = self.locate("none.md", "dl-bbbbbb", "", "bad.md", "b.md")
        self.assertEqual([path for path, _document, _requested in named], ["b.md"])
        self.assertEqual(
            [(item["requested"], item["reason"]) for item in unexamined],
            [
                ("none.md", "not_found"),
                ("dl-bbbbbb", "unresolved_id"),
                ("", "not_found"),
                ("bad.md", "unreadable"),
            ],
        )
        self.assertEqual(unexamined[1]["message"], "決まらない: dl-bbbbbb")
        self.assertEqual(self.read_paths, ["bad.md", "b.md"])

    def test_the_problem_of_the_reader_is_shown(self):
        documents = NamedDocuments(self.root, False, lambda p: Problem(p, "理由"))
        with self.assertRaises(Unexamined) as caught:
            documents.read("a.md")
        self.assertIn("a.md: 理由", str(caught.exception))


class SectionsTest(unittest.TestCase):
    def test_every_heading_has_its_range(self):
        document = read_document("# a\n\n## b<!-- dl-aaaaaa -->\n\n# c\n")
        self.assertEqual(
            [tuple(section.values()) for section in sections_of(document)],
            [
                (None, "a", 1, 1, 4, False),
                ("dl-aaaaaa", "b", 2, 3, 4, True),
                (None, "c", 1, 5, 5, True),
            ],
        )


class RequestedDocumentsTest(unittest.TestCase):
    def test_the_limit_and_the_names_of_the_options(self):
        values = [str(number) for number in range(MAX_DOCUMENTS)]
        self.assertEqual(requested_documents(values, None), values)
        for given, needle in (
            ([*values, "x"], f"{MAX_DOCUMENTS} 件まで"),
            ([], "`--documents-file`"),
        ):
            with self.subTest(needle=needle):
                with self.assertRaises(TargetSpecError) as caught:
                    requested_documents(given, None)
                self.assertIn(needle, caught.exception.errors[0])


class RequestedValuesTest(ProjectTestCase):
    def read(self, values=(), file=None, limit=None):
        return requested_values(
            list(values),
            None if file is None else str(self.root / file),
            option="--things",
            subject="物",
            accepted="物の名前",
            limit=limit,
        )

    def assertRejected(self, *needles, **given):
        with self.assertRaises(TargetSpecError) as caught:
            self.read(**given)
        message = "\n".join(caught.exception.errors)
        for needle in needles:
            self.assertIn(needle, message)

    def test_the_arguments_and_the_file_are_joined_without_duplicates(self):
        self.write("v.json", json.dumps(["c", "a", "d", "c"]))
        self.assertEqual(self.read(["b", "a", "b"]), ["b", "a"])
        self.assertEqual(self.read(file="v.json"), ["c", "a", "d"])
        self.assertEqual(self.read(["b", "a"], "v.json"), ["b", "a", "c", "d"])

    def test_the_given_list_is_not_changed(self):
        self.write("v.json", '["b"]')
        given = ["a"]
        requested_values(
            given,
            str(self.root / "v.json"),
            option="--things",
            subject="物",
            accepted="名前",
        )
        self.assertEqual(given, ["a"])

    def test_no_value_is_rejected_with_the_names_of_the_options(self):
        self.write("empty.json", "[]")
        needles = ("物が 1 つも", "`--things`", "`--things-file`", "物の名前")
        self.assertRejected(*needles)
        self.assertRejected(*needles, file="empty.json")

    def test_a_joined_option_is_rejected(self):
        self.assertRejected("--key specs", "別々の引数", values=["a", "--key specs"])

    def test_a_file_that_is_not_an_array_of_strings_is_rejected(self):
        for text in ("{}", '"a"', "[1]", "[", b"\xff"):
            self.write("bad.json", text)
            with self.subTest(text=text):
                self.assertRejected("--things-file", values=["a"], file="bad.json")
        self.assertRejected("--things-file", file="none.json")

    def test_the_limit_counts_the_values_without_duplicates(self):
        self.assertEqual(self.read(["a", "b", "a"], limit=2), ["a", "b"])
        self.assertRejected("2 件まで", "3 件", values=["a", "b", "c"], limit=2)

    def test_there_is_no_limit_unless_given(self):
        values = [str(number) for number in range(2000)]
        self.assertEqual(self.read(values), values)


if __name__ == "__main__":
    unittest.main()
