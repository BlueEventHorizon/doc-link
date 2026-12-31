"""`section_lookup`（[DLID]から節・文書の所在・原文・今の内容ハッシュを得る）のテスト。"""

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_support import ProjectTestCase  # noqa: E402

import content_hash  # noqa: E402
import document_reading  # noqa: E402
from content_hash import document_content_hash, section_content_hashes  # noqa: E402
from project_documents import (  # noqa: E402
    KIND_DOCUMENT,
    KIND_SECTION,
    DlidLocation,
)
from section_lookup import (  # noqa: E402
    RESULT_DUPLICATED,
    RESULT_FOUND,
    RESULT_NOT_FOUND,
    Lookup,
    SectionLookup,
)

DOC_A = "dl-00000a"
SEC_1 = "dl-000001"
SEC_2 = "dl-000002"
SEC_3 = "dl-000003"
GONE = "dl-zzzzzz"

FRONTMATTER = f"---\ndoc_link_id: {DOC_A}\n---\n"
PARENT = f"# 親<!-- {SEC_1} -->\n\n<!-- memo -->\n\n本文\n\n"
CHILD = f"## 子<!-- {SEC_2} -->\n\n子の本文\n\n"
NEXT = f"# 次 {SEC_3}\n\n[r]: b.md\n"
A = FRONTMATTER + PARENT + CHILD + NEXT


class SectionLookupTestCase(ProjectTestCase):
    def lookup(self, follow=False):
        return SectionLookup(self.root, follow_outside=follow)

    def located(self, dlid):
        found = self.lookup().find(dlid)
        self.assertEqual(found.result, RESULT_FOUND)
        self.assertEqual(len(found.locations), 1)
        return found.located


class ResultTest(SectionLookupTestCase):
    """見つかった・無い・2 か所以上の区別。"""

    def test_a_section(self):
        self.write("docs/a.md", A)
        located = self.located(SEC_2)
        self.assertEqual(located.kind, KIND_SECTION)
        self.assertEqual(located.path, "docs/a.md")
        self.assertEqual(located.heading_text, "子")
        self.assertEqual((located.start_line, located.end_line), (10, 13))
        self.assertEqual(located.heading.section_id, SEC_2)
        self.assertIn(located.heading, located.document.parsed.headings)

    def test_a_document(self):
        self.write("docs/a.md", A)
        located = self.located(DOC_A)
        self.assertEqual(located.kind, KIND_DOCUMENT)
        self.assertEqual(located.path, "docs/a.md")
        self.assertIsNone(located.heading)
        self.assertIsNone(located.heading_text)
        self.assertEqual((located.start_line, located.end_line), (1, 16))
        self.assertEqual(located.content, A)

    def test_what_is_nowhere_and_what_is_not_a_dlid(self):
        self.write("docs/a.md", A)
        lookup = self.lookup()
        for value in (GONE, "", "docs/a.md", "dl-", SEC_1.upper()):
            with self.subTest(value=value):
                self.assertEqual(lookup.find(value), Lookup(RESULT_NOT_FOUND))

    def test_a_dlid_only_in_the_text_is_not_found(self):
        self.write("a.md", f"# 題\n\n{GONE}\n\n<!-- satisfies: {GONE} -->\n")
        self.assertEqual(self.lookup().find(GONE).result, RESULT_NOT_FOUND)

    def assert_duplicated(self, dlid, *locations):
        self.assertEqual(
            self.lookup().find(dlid),
            Lookup(RESULT_DUPLICATED, locations=tuple(locations)),
        )

    def test_a_section_twice_in_one_document(self):
        self.write("a.md", f"# 一<!-- {SEC_1} -->\n\n## 二<!-- {SEC_1} -->\n")
        self.assert_duplicated(
            SEC_1,
            DlidLocation("a.md", KIND_SECTION, 1),
            DlidLocation("a.md", KIND_SECTION, 3),
        )

    def test_a_section_in_several_documents(self):
        for path in ("c.md", "a.md", "b/b.md"):
            self.write(path, f"\n# 節<!-- {SEC_1} -->\n")
        self.assert_duplicated(
            SEC_1,
            *(DlidLocation(p, KIND_SECTION, 2) for p in ("a.md", "b/b.md", "c.md")),
        )

    def test_a_document_id_in_several_documents(self):
        self.write("a.md", FRONTMATTER)
        self.write("b.md", FRONTMATTER)
        self.assert_duplicated(
            DOC_A,
            DlidLocation("a.md", KIND_DOCUMENT, None),
            DlidLocation("b.md", KIND_DOCUMENT, None),
        )

    def test_a_document_and_a_section_in_one_document(self):
        self.write("a.md", FRONTMATTER + f"# 節<!-- {DOC_A} -->\n")
        self.assert_duplicated(
            DOC_A,
            DlidLocation("a.md", KIND_DOCUMENT, None),
            DlidLocation("a.md", KIND_SECTION, 4),
        )

    def test_paths_to_the_same_entity_are_not_duplicates(self):
        self.write("shared/z.md", A)
        (self.root / "b.md").symlink_to(self.root / "shared/z.md")
        (self.root / "dir").symlink_to(self.root / "shared")
        for dlid in (DOC_A, SEC_1):
            with self.subTest(dlid=dlid):
                self.assertEqual(self.located(dlid).path, "b.md")

    def test_an_entity_outside_the_root_depends_on_the_setting(self):
        self.write("outside/a.md", A)
        (self.root / "project").mkdir()
        self.root = self.root / "project"
        (self.root / "a.md").symlink_to(self.root.parent / "outside/a.md")
        self.assertEqual(self.lookup().find(SEC_1).result, RESULT_NOT_FOUND)
        self.assertEqual(self.lookup(follow=True).find(SEC_1).result, RESULT_FOUND)


class DescriptionTest(SectionLookupTestCase):
    """1 か所に決まらない理由の説明。"""

    def test_every_place_is_shown(self):
        self.write("a.md", FRONTMATTER)
        self.write("b.md", f"# 一<!-- {DOC_A} -->\n\n# 二<!-- {DOC_A} -->\n")
        message = self.lookup().find(DOC_A).describe_failure(DOC_A)
        for part in (DOC_A, "a.md（文書 ID）", "b.md:1", "b.md:3"):
            with self.subTest(part=part):
                self.assertIn(part, message)

    def test_what_is_nowhere_and_what_is_found(self):
        self.write("a.md", A)
        lookup = self.lookup()
        self.assertIn(GONE, lookup.find(GONE).describe_failure(GONE))
        self.assertIsNone(lookup.find(SEC_1).describe_failure(SEC_1))


class UnreadableTest(SectionLookupTestCase):
    def test_nothing_is_unread(self):
        self.write("a.md", A)
        lookup = self.lookup()
        self.assertEqual((lookup.unsearched_documents, lookup.warnings), ([], []))

    def test_unreadable_documents_and_directories_are_returned_with_the_rest(self):
        self.write("a.md", A)
        self.write("bad.md", b"\xff\xfe\x00")
        self.write("locked/b.md", f"# 節<!-- {GONE} -->\n")
        locked = os.path.realpath(self.root / "locked")
        real = os.listdir

        def listdir(path="."):
            if os.path.realpath(path) == locked:
                raise PermissionError(13, "Permission denied")
            return real(path)

        with mock.patch.object(os, "listdir", listdir):
            lookup = self.lookup()
        self.assertEqual(
            [entry["path"] for entry in lookup.unsearched_documents],
            ["locked", "bad.md"],
        )
        self.assertIn("Permission denied", lookup.unsearched_documents[0]["reason"])
        self.assertIn("UTF-8", lookup.unsearched_documents[1]["reason"])
        (warning,) = lookup.warnings
        self.assertIn("2 件", warning)
        self.assertEqual(lookup.find(SEC_1).result, RESULT_FOUND)
        self.assertEqual(lookup.find(GONE).result, RESULT_NOT_FOUND)


class ContentTest(SectionLookupTestCase):
    """節の原文が、現物の該当する行と一致すること。"""

    def assert_content(self, dlid, expected):
        located = self.located(dlid)
        self.assertEqual(located.content, expected)
        lines = (self.root / located.path).read_bytes().splitlines(keepends=True)
        self.assertEqual(
            located.content.encode("utf-8"),
            b"".join(lines[located.start_line - 1 : located.end_line]),
        )
        return located

    def test_the_children_and_the_comments_are_included(self):
        self.write("a.md", A)
        self.assert_content(SEC_1, PARENT + CHILD)
        self.assert_content(SEC_2, CHILD)
        self.assert_content(SEC_3, NEXT)

    def test_crlf_and_no_line_end_at_the_end(self):
        self.write("a.md", A.replace("\n", "\r\n").removesuffix("\r\n"))
        self.assert_content(SEC_1, (PARENT + CHILD).replace("\n", "\r\n"))
        self.assert_content(SEC_3, NEXT.replace("\n", "\r\n").removesuffix("\r\n"))
        self.assert_content(DOC_A, A.replace("\n", "\r\n").removesuffix("\r\n"))

    def test_a_byte_order_mark_is_kept(self):
        text = f"\ufeff題\n\n# 節<!-- {SEC_1} -->\n"
        self.write("a.md", text)
        self.assert_content(SEC_1, f"# 節<!-- {SEC_1} -->\n")

    def test_a_heading_in_a_quotation(self):
        quoted = f"> ## 引用<!-- {SEC_1} -->\n>\n> 文\n\n外の文\n\n"
        self.write("a.md", "# 題\n\n" + quoted + f"## 次<!-- {SEC_2} -->\n")
        located = self.assert_content(SEC_1, quoted)
        self.assertEqual(located.heading_text, "引用")

    def test_a_setext_heading_starts_at_the_first_line(self):
        section = f"一\n二<!-- {SEC_1} -->\n===\n\n文\n"
        self.write("a.md", "前\n\n" + section)
        self.assert_content(SEC_1, section)


class ContentHashTest(SectionLookupTestCase):
    def test_the_values_are_the_same_as_the_ones_of_the_text(self):
        for text in (A, A.replace("\n", "\r\n").removesuffix("\r\n")):
            with self.subTest(crlf="\r" in text):
                self.write("a.md", text)
                lookup = self.lookup()
                sections = [
                    lookup.find(dlid).located.content_hash()
                    for dlid in (SEC_1, SEC_2, SEC_3)
                ]
                self.assertEqual(sections, section_content_hashes(text))
                self.assertEqual(
                    lookup.find(DOC_A).located.content_hash(),
                    document_content_hash(text),
                )

    def test_only_the_requested_sections_are_calculated(self):
        self.write("a.md", A)
        self.write("b.md", "# B\n")
        with (
            mock.patch.object(
                content_hash, "hash_bytes", wraps=content_hash.hash_bytes
            ) as calculated,
            mock.patch.object(
                content_hash, "_hashed_lines", wraps=content_hash._hashed_lines
            ) as removed,
        ):
            lookup = self.lookup()
            section, child = (lookup.find(dlid).located for dlid in (SEC_1, SEC_2))
            self.assertTrue(section.content)
            self.assertEqual((calculated.call_count, removed.call_count), (0, 0))
            section.content_hash()
            self.assertEqual((calculated.call_count, removed.call_count), (1, 1))
            child.content_hash()
            self.assertEqual((calculated.call_count, removed.call_count), (2, 1))


class ReadingTest(SectionLookupTestCase):
    def test_every_document_is_read_only_when_the_lookup_is_made(self):
        self.write("a.md", A)
        self.write("b.md", "# B\n")
        with mock.patch.object(
            document_reading, "read_text", wraps=document_reading.read_text
        ) as read:
            lookup = self.lookup()
            self.assertEqual(read.call_count, 2)
            sections = [lookup.find(dlid).located for dlid in (DOC_A, SEC_1, SEC_2)]
            self.assertTrue(all(located.content for located in sections))
            self.assertEqual(read.call_count, 2)
        self.assertIs(sections[0].document, sections[2].document)

    def test_a_document_named_by_its_path_is_not_read_again(self):
        self.write("a.md", A)
        self.write("bad.md", b"\xff")
        (self.root / "link.md").symlink_to(self.root / "a.md")
        lookup = self.lookup()
        with mock.patch.object(document_reading, "read_text") as read:
            document = lookup.read("link.md")
            self.assertIsInstance(lookup.read("bad.md"), document_reading.Problem)
        read.assert_not_called()
        self.assertIs(document, lookup.find(SEC_1).located.document)

    def test_a_document_just_written_is_found(self):
        self.assertEqual(self.lookup().find(SEC_1).result, RESULT_NOT_FOUND)
        self.write("a.md", A)
        self.assertEqual(self.lookup().find(SEC_1).result, RESULT_FOUND)

    def test_the_project_without_an_index_is_not_changed(self):
        self.write("a.md", A)
        before = self.snapshot()
        located = self.located(SEC_1)
        self.assertTrue(located.content and located.content_hash())
        self.assertEqual(self.snapshot(), before)
        self.assertFalse((self.root / ".doc-link").exists())

    def test_the_records_in_the_project_are_neither_used_nor_changed(self):
        self.write("a.md", A)
        # 読めば失敗する、壊れた記録を置く
        for path in ("documents/x.json", "scopes/k.json", "toc/k.json"):
            self.write(f".doc-link/{path}", "{")
        before = self.snapshot()
        lookup = self.lookup()
        self.assertEqual(lookup.find(SEC_1).result, RESULT_FOUND)
        self.assertEqual(lookup.unsearched_documents, [])
        self.assertEqual(self.snapshot(), before)


if __name__ == "__main__":
    unittest.main()
