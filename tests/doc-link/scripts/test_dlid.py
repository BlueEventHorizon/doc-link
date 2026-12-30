import inspect
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJECT_ROOT / "plugins" / "doc-link" / "scripts"))

import dlid  # noqa: E402
from markdown_reader import (  # noqa: E402
    CROCKFORD_ALPHABET,
    DLID_FORMATS,
    is_dlid,
    read_document,
)

ID_A = "DLID-0123456789ab"
ID_B = "DLID-abcdefghjkmn"
ID_C = "DLID-pqrstvwxyz01"


class UniqueIssuerTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def sequence(self, values):
        iterator = iter(values)
        return lambda: next(iterator)

    def test_dlids_of_reads_the_document_id_and_heading_ids_only(self):
        text = f'---\ndoc_link_id: {ID_A}\n---\n# T {ID_B}\n\n[x][y]\n\n[y]: a.md "{ID_C}"\n'
        self.assertEqual(dlid.dlids_of(text), {ID_A, ID_B})

    def write(self, path, content):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(
            content if isinstance(content, bytes) else content.encode("utf-8")
        )

    def issuer(self, values, follow_outside=False):
        return dlid.UniqueIssuer(self.root, self.sequence(values), follow_outside)

    def test_skips_values_in_documents_and_already_adopted(self):
        self.write("t.md", f"# T {ID_A}\n")
        issuer = self.issuer([ID_A, ID_B, ID_B, ID_C, "DLID-zzzzzzzzzzzz"])
        self.assertEqual(issuer(), ID_B)
        self.assertEqual(issuer(), ID_C)
        self.assertEqual(issuer(), "DLID-zzzzzzzzzzzz")
        self.assertEqual(issuer.warnings, ())

    def test_every_markdown_below_the_root_is_collated(self):
        self.write("docs/a.md", f"---\ndoc_link_id: {ID_A}\n---\n")
        self.write("other/deep/b.md", f"# B {ID_B}\n")
        # 固定の除外の配下は、プロジェクトルートの下の Markdown に入らない
        self.write("vendor/c.md", f"# C {ID_C}\n")
        self.assertEqual(self.issuer([ID_A, ID_B, ID_C])(), ID_C)

    def test_an_entity_outside_the_root_is_collated_only_when_told_so(self):
        with tempfile.TemporaryDirectory() as outside:
            Path(outside, "x.md").write_text(f"# X {ID_A}\n", encoding="utf-8")
            (self.root / "link").symlink_to(outside)
            for follow_outside, expected in ((False, ID_A), (True, ID_B)):
                with self.subTest(follow_outside=follow_outside):
                    issuer = self.issuer([ID_A, ID_B], follow_outside)
                    self.assertEqual(issuer(), expected)

    def test_nothing_is_listed_before_the_first_issue_and_the_list_is_made_once(self):
        self.write("t.md", f"# T {ID_A}\n")
        real = dlid.markdown_files.list_markdown
        with mock.patch.object(
            dlid.markdown_files, "list_markdown", side_effect=real
        ) as listing:
            issuer = self.issuer([ID_A, ID_B, ID_C])
            self.assertEqual(issuer.warnings, ())
            listing.assert_not_called()
            self.assertEqual([issuer(), issuer()], [ID_B, ID_C])
            listing.assert_called_once()

    def test_the_same_entity_is_read_once(self):
        self.write("docs/a.md", f"# A {ID_A}\n")
        (self.root / "one").symlink_to(self.root / "docs")
        (self.root / "two.md").symlink_to(self.root / "docs" / "a.md")
        with mock.patch.object(dlid, "read_text", side_effect=dlid.read_text) as read:
            self.assertEqual(self.issuer([ID_A, ID_B])(), ID_B)
        read.assert_called_once()

    def test_an_unreadable_document_is_collated_out_with_a_warning(self):
        self.write("bad.md", b"\xff\xfe\x00")
        self.write("ok.md", f"# T {ID_A}\n")
        issuer = self.issuer([ID_A, ID_B])
        self.assertEqual(issuer(), ID_B)
        (warning,) = issuer.warnings
        self.assertTrue(warning.startswith("bad.md: 照合から外した"), warning)
        self.assertIn("UTF-8", warning)

    @unittest.skipIf(
        hasattr(os, "geteuid") and os.geteuid() == 0, "root は権限で読めなくならない"
    )
    def test_an_unreadable_directory_is_collated_out_with_its_cause(self):
        self.write("locked/a.md", f"# A {ID_A}\n")
        locked = self.root / "locked"
        locked.chmod(0)
        self.addCleanup(locked.chmod, 0o755)
        issuer = self.issuer([ID_A])
        self.assertEqual(issuer(), ID_A)
        (warning,) = issuer.warnings
        self.assertTrue(warning.startswith("locked:"), warning)
        self.assertIn("Permission denied", warning)

    def test_raises_after_the_attempt_limit(self):
        self.write("t.md", f"# T {ID_A}\n")
        issuer = self.issuer([ID_A] * dlid.MAX_ISSUE_ATTEMPTS)
        with self.assertRaises(dlid.IssuanceExhausted):
            issuer()


class IssueTest(unittest.TestCase):
    def test_issued_passes_format_check_in_every_format(self):
        for name in DLID_FORMATS:
            for _ in range(100):
                with self.subTest(format=name):
                    self.assertTrue(is_dlid(dlid.issue_dlid(name)))

    def test_default_format_is_short(self):
        self.assertRegex(dlid.issue_dlid(), r"\Adl-[0-9a-hjkmnp-tv-z]{6}\Z")

    def test_long_format(self):
        self.assertRegex(dlid.issue_dlid("long"), r"\ADLID-[0-9a-hjkmnp-tv-z]{12}\Z")

    def test_undefined_format_is_rejected(self):
        for name in ("d~", "SHORT", "", "dl-"):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    dlid.issue_dlid(name)

    def test_ten_thousand_are_unique_in_the_long_format(self):
        issued = {dlid.issue_dlid("long") for _ in range(10000)}
        self.assertEqual(len(issued), 10000)

    def test_value_is_not_derived_from_document_attributes(self):
        # 発行は文書の属性（本文・ファイル名・パス・タイトル・要約）を入力に持たない。入力は形式の名前だけで、
        # 値は乱数だけで決まる
        self.assertEqual(
            list(inspect.signature(dlid.issue_dlid).parameters), ["dlid_format"]
        )
        for name, (prefix, length) in DLID_FORMATS.items():
            for number in (0, 1, (1 << (dlid.BITS_PER_CHAR * length)) - 1):
                with self.subTest(format=name, number=number):
                    with mock.patch.object(
                        dlid.secrets, "randbits", return_value=number
                    ) as randbits:
                        first = dlid.issue_dlid(name)
                        second = dlid.issue_dlid(name)
                    randbits.assert_called_with(dlid.BITS_PER_CHAR * length)
                    self.assertEqual(first, second)
                    self.assertEqual(
                        first,
                        prefix
                        + "".join(
                            CROCKFORD_ALPHABET[(number >> (5 * i)) & 0x1F]
                            for i in reversed(range(length))
                        ),
                    )


class RecognitionTest(unittest.TestCase):
    def doc_id(self, value_line):
        return read_document(f"---\n{value_line}\n---\n# T\n").frontmatter.doc_link_id

    def test_unrecognized_doc_link_id_is_none(self):
        for line in (
            "doc_link_id: DLID-0123456789AB",
            "doc_link_id: DLID-0123456789a",
            "doc_link_id: DLID-0123456789abc",
            "doc_link_id: DLID-0123456789il",
            "doc_link_id:",
            "doc_link_id: null",
            "doc_link_id: [DLID-0123456789ab]",
            "doc_link_id: |",
        ):
            with self.subTest(line=line):
                self.assertIsNone(self.doc_id(line))

    def test_recognized(self):
        self.assertEqual(self.doc_id(f"doc_link_id: {ID_A}"), ID_A)

    def test_unrecognized_heading_word_is_not_section_id(self):
        document = read_document("# T DLID-0123456789AB\n\n## U DLID-0123456789il\n")
        self.assertEqual([h.section_id for h in document.headings], [None, None])

    def test_recognized_heading_word(self):
        document = read_document(f"# T {ID_A}\n")
        self.assertEqual(document.headings[0].section_id, ID_A)


class DuplicateTest(unittest.TestCase):
    def test_no_duplicates(self):
        docs = [
            ("a.md", f"---\ndoc_link_id: {ID_A}\n---\n# T {ID_B}\n"),
            ("b.md", f"---\ndoc_link_id: {ID_C}\n---\n# T\n"),
        ]
        self.assertEqual(dlid.find_duplicates(docs), [])

    def test_same_document_id_in_two_files(self):
        docs = [
            ("a.md", f"---\ndoc_link_id: {ID_A}\n---\n# T\n"),
            ("b.md", f"---\ndoc_link_id: {ID_A}\n---\n# T\n"),
            ("c.md", f"---\ndoc_link_id: {ID_B}\n---\n# T\n"),
        ]
        result = dlid.find_duplicates(docs)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].dlid, ID_A)
        self.assertEqual([loc.path for loc in result[0].locations], ["a.md", "b.md"])
        self.assertTrue(
            all(loc.kind == dlid.KIND_DOCUMENT for loc in result[0].locations)
        )

    def test_same_section_id_in_two_files(self):
        docs = [
            ("a.md", f"# T\n\n## S {ID_A}\n"),
            ("b.md", f"## S2 {ID_A}\n"),
        ]
        result = dlid.find_duplicates(docs)
        self.assertEqual(len(result), 1)
        self.assertEqual(
            [(loc.path, loc.line, loc.heading_text) for loc in result[0].locations],
            [("a.md", 2, f"S {ID_A}"), ("b.md", 0, f"S2 {ID_A}")],
        )

    def test_same_section_id_within_one_document(self):
        result = dlid.find_duplicates([("a.md", f"# A {ID_A}\n\n## B {ID_A}\n")])
        self.assertEqual(len(result), 1)
        self.assertEqual([loc.line for loc in result[0].locations], [0, 2])

    def test_document_id_and_section_id_share_one_space(self):
        docs = [("a.md", f"---\ndoc_link_id: {ID_A}\n---\n# T {ID_A}\n")]
        result = dlid.find_duplicates(docs)
        self.assertEqual(len(result), 1)
        self.assertEqual(
            [loc.kind for loc in result[0].locations],
            [dlid.KIND_DOCUMENT, dlid.KIND_SECTION],
        )

    def test_link_title_dlid_is_not_counted(self):
        docs = [
            ("a.md", f'# T {ID_A}\n\n[x]: b.md "{ID_A}"\n'),
        ]
        self.assertEqual(dlid.find_duplicates(docs), [])

    def test_unrecognized_ids_are_not_counted(self):
        docs = [
            (
                "a.md",
                "---\ndoc_link_id: DLID-0123456789AB\n---\n# T DLID-0123456789AB\n",
            ),
            ("b.md", "---\ndoc_link_id: DLID-0123456789AB\n---\n"),
        ]
        self.assertEqual(dlid.find_duplicates(docs), [])


if __name__ == "__main__":
    unittest.main()
