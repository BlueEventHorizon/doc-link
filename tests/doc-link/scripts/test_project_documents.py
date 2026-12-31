"""`project_documents`（プロジェクトの文書の読み取りと、[DLID]の箇所）のテスト。"""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_support import ProjectTestCase  # noqa: E402

import document_reading  # noqa: E402
import link_check  # noqa: E402
import markdown_files  # noqa: E402
import project_documents  # noqa: E402
import section_lookup  # noqa: E402
from content_hash import document_content_hash, section_content_hashes  # noqa: E402
from project_documents import (  # noqa: E402
    KIND_DOCUMENT,
    KIND_SECTION,
    DlidLocation,
    ProjectDocuments,
)
from target_spec import UnreadableDirectory  # noqa: E402

DOC_A = "dl-00000a"
SEC_1 = "dl-000001"
SEC_2 = "dl-000002"
A = f"---\ndoc_link_id: {DOC_A}\n---\n# 一<!-- {SEC_1} -->\n\n本文\n\n## 二<!-- {SEC_2} -->\n"


class ProjectDocumentsTest(ProjectTestCase):
    def documents(self, follow=False):
        return ProjectDocuments(self.root, follow)

    def read_all(self):
        """一覧を作り、すべて読んだ（文書、読めなかったもの）。"""
        project = self.documents()
        return project, [*project.list_paths(), *project.read_all()]

    def test_the_places_of_documents_and_sections(self):
        self.write("docs/a.md", A)
        self.write("docs/plain.md", "# 識別子なし\n")
        project, unread = self.read_all()
        self.assertEqual(unread, [])
        self.assertEqual(project.searched_documents, 2)
        self.assertEqual(sorted(project.places), sorted([DOC_A, SEC_1, SEC_2]))
        self.assertEqual(
            project.locations(DOC_A), (DlidLocation("docs/a.md", KIND_DOCUMENT, None),)
        )
        self.assertEqual(
            project.locations(SEC_2), (DlidLocation("docs/a.md", KIND_SECTION, 8),)
        )
        self.assertEqual(project.locations("dl-zzzzzz"), ())

    def test_every_place_is_kept_in_the_order_of_the_list(self):
        self.write("b.md", f"# 一<!-- {SEC_1} -->\n\n# 二<!-- {SEC_1} -->\n")
        self.write("a.md", f"---\ndoc_link_id: {SEC_1}\n---\n")
        project, _unread = self.read_all()
        self.assertEqual(
            project.locations(SEC_1),
            (
                DlidLocation("a.md", KIND_DOCUMENT, None),
                DlidLocation("b.md", KIND_SECTION, 1),
                DlidLocation("b.md", KIND_SECTION, 3),
            ),
        )

    def test_paths_to_the_same_entity_are_one_place_with_the_first_path(self):
        self.write("z.md", A)
        (self.root / "b.md").symlink_to(self.root / "z.md")
        project, _unread = self.read_all()
        self.assertEqual(project.searched_documents, 1)
        self.assertEqual(
            project.locations(SEC_1), (DlidLocation("b.md", KIND_SECTION, 4),)
        )
        self.assertEqual(project.paths_of[project.entity("z.md")], ["b.md", "z.md"])
        self.assertEqual(project.listed, {"b.md", "z.md"})
        self.assertIs(project.read("z.md"), project.read("b.md"))

    def test_the_first_listed_path_is_shown_even_when_another_path_was_read(self):
        self.write("z.md", A)
        (self.root / "b.md").symlink_to(self.root / "z.md")
        project = self.documents()
        project.read("z.md")
        project.list_paths()
        project.read_all()
        self.assertEqual(project.locations(DOC_A)[0].path, "b.md")

    def test_an_entity_outside_the_root_depends_on_the_setting(self):
        self.write("outside/a.md", A)
        self.write("project/b.md", "# B\n")
        self.root = self.root / "project"
        (self.root / "a.md").symlink_to(self.root.parent / "outside/a.md")
        for follow, expected in ((False, 0), (True, 1)):
            with self.subTest(follow=follow):
                project = self.documents(follow)
                project.list_paths()
                project.read_all()
                self.assertEqual(len(project.locations(DOC_A)), expected)

    def test_unreadable_documents_are_returned_and_the_rest_is_read(self):
        self.write("a.md", A)
        self.write("bad.md", b"\xff\xfe\x00")
        (self.root / "bad2.md").symlink_to(self.root / "bad.md")
        project, unread = self.read_all()
        self.assertEqual([entry["path"] for entry in unread], ["bad.md"])
        self.assertIn("UTF-8", unread[0]["reason"])
        self.assertEqual(project.unreadable_paths, ["bad.md", "bad2.md"])
        self.assertEqual(project.searched_documents, 1)
        self.assertEqual(len(project.locations(DOC_A)), 1)
        self.assertIsNone(project.readable("bad.md"))
        self.assertEqual(project.readable("a.md").doc_id, DOC_A)

    def test_unreadable_directories_are_returned(self):
        self.write("a.md", A)
        listing = markdown_files.MarkdownList(
            ("a.md",), (UnreadableDirectory("locked", PermissionError(13, "拒否")),)
        )
        with mock.patch.object(markdown_files, "list_markdown", return_value=listing):
            (unread,) = self.documents().list_paths()
        self.assertEqual(unread["path"], "locked")
        self.assertIn("拒否", unread["reason"])

    def test_listing_reads_no_document_and_each_entity_is_read_once(self):
        self.write("a.md", A)
        self.write("c.md", "# C\n")
        (self.root / "b.md").symlink_to(self.root / "a.md")
        with mock.patch.object(
            document_reading, "read_text", wraps=document_reading.read_text
        ) as read:
            project = self.documents()
            project.list_paths()
            self.assertEqual(read.call_count, 0)
            project.read("b.md")
            project.read("a.md")
            self.assertEqual(read.call_count, 1)
            project.read_all()
            self.assertEqual(read.call_count, 2)

    def test_the_hashes_are_the_same_as_the_ones_of_the_text(self):
        self.write("a.md", A + "\n<!-- memo -->\n\n[r]: b.md\n")
        document = self.documents().read("a.md")
        self.assertEqual(
            document.hashes.of_document(), document_content_hash(document.text)
        )
        self.assertEqual(
            [document.hashes.of_section(h) for h in document.parsed.headings],
            section_content_hashes(document.text),
        )

    def test_the_declarations_are_read_once_when_they_are_asked_for(self):
        self.write("a.md", f"# 一\n\n<!-- satisfies: {SEC_2} -->\n")
        with mock.patch.object(
            project_documents,
            "read_declarations",
            wraps=project_documents.read_declarations,
        ) as read:
            document = self.documents().read("a.md")
            self.assertEqual(read.call_count, 0)
            (declaration,) = document.declarations.declarations
            self.assertEqual(declaration.targets[0].dlid, SEC_2)
            self.assertIs(document.declarations, document.declarations)
            self.assertEqual(read.call_count, 1)

    def test_the_source_bytes_are_the_original(self):
        content = "\ufeff# 題\r\n本文".encode()
        self.write("a.md", content)
        self.assertEqual(self.documents().read("a.md").source_bytes, content)

    def test_the_check_and_the_lookup_get_the_places_from_here(self):
        for module in (link_check, section_lookup):
            with self.subTest(module=module.__name__):
                self.assertIs(module.ProjectDocuments, ProjectDocuments)


if __name__ == "__main__":
    unittest.main()
