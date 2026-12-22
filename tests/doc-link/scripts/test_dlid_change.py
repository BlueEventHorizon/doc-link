"""`dlid_change`（[DLID 索引]との照合）の試験。比べる元が[DLID 索引]で、[ToC]を読まないことを確かめる。"""

import ast
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS_DIR = PROJECT_ROOT / "plugins" / "doc-link" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import change_set  # noqa: E402
import dlid_change  # noqa: E402
import dlid_index  # noqa: E402
import state_store  # noqa: E402
from content_hash import document_content_hash  # noqa: E402
from markdown_reader import read_document  # noqa: E402
from reference_check import DirectoryScanner, check_document  # noqa: E402

ID_A = "DLID-0123456789ab"
ID_B = "DLID-abcdefghjkmn"
S1 = "DLID-00000000s001"
WHEN = "2026-11-13T00:00:00+00:00"

A_TEXT = f"""---
doc_link_id: {ID_A}
---
# A {S1}

本文
"""

B_TEXT = f"""---
doc_link_id: {ID_B}
---
# B
"""


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.write("docs/a.md", A_TEXT)
        self.write("docs/b.md", B_TEXT)

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))

    def changes(self, files=("docs/a.md", "docs/b.md")):
        return dlid_change.build_dlid_change_set(self.root, list(files))

    def publish(self, files=("docs/a.md", "docs/b.md")):
        """現在の文書を[DLID 索引]へ公開する（`dlid_index` の部品を使う）。"""
        files = list(files)
        cs = self.changes(files)
        current = {}
        for item in cs.confirmed_documents:
            text = (self.root / item.path).read_text(encoding="utf-8")
            current[item.doc_link_id] = (item.path, read_document(text), text)
        scanner = DirectoryScanner(self.root, files)
        results = {
            item.doc_link_id: check_document(
                self.root, item.path, checked_at=WHEN, scanner=scanner
            )
            for item in cs.confirmed_documents
        }
        facts = dlid_index.assemble_facts(
            self.root, cs.confirmed_documents, current, results
        )
        hashes = {
            item.doc_link_id: document_content_hash(current[item.doc_link_id][2])
            for item in cs.confirmed_documents
        }
        dlid_index.publish_records(
            self.root, "t", cs.confirmed_documents, hashes, facts
        )

    def kinds(self, cs):
        return {d.doc_link_id: set(d.kinds) for d in cs.documents}


class NoIndexTest(Base):
    def test_every_document_is_new_without_any_record(self):
        cs = self.changes()
        self.assertTrue(cs.first_build)
        self.assertEqual(
            self.kinds(cs),
            {ID_A: {change_set.CHANGE_NEW}, ID_B: {change_set.CHANGE_NEW}},
        )
        self.assertEqual([c.kinds for c in cs.sections], [("added",)])

    def test_a_record_without_confirmed_facts_is_new(self):
        dlid_index.record_path(self.root, "t", ID_A, "docs/a.md")
        cs = self.changes()
        self.assertEqual(self.kinds(cs)[ID_A], {change_set.CHANGE_NEW})
        self.assertTrue(cs.first_build)

    def test_no_toc_is_needed(self):
        self.assertEqual(state_store.list_toc_keys(self.root), [])
        self.changes()
        self.assertFalse((self.root / ".doc-link" / "toc").exists())


class AfterPublishTest(Base):
    def test_nothing_changes_after_publishing(self):
        self.publish()
        cs = self.changes()
        self.assertFalse(cs.first_build)
        self.assertEqual(self.kinds(cs), {ID_A: set(), ID_B: set()})
        self.assertEqual(cs.sections, ())

    def test_a_body_change_is_content_and_section_body_changed(self):
        self.publish()
        self.write("docs/a.md", A_TEXT.replace("本文", "本文を変えた"))
        cs = self.changes()
        self.assertEqual(self.kinds(cs)[ID_A], {change_set.CHANGE_CONTENT})
        self.assertEqual([c.kinds for c in cs.sections], [("body_changed",)])

    def section_kinds(self, cs):
        return {c.section_id: set(c.kinds) for c in cs.sections}

    def test_a_new_section_is_added(self):
        self.publish()
        self.write("docs/a.md", A_TEXT + "\n## 新 DLID-00000000s002\n")
        cs = self.changes()
        self.assertEqual(self.section_kinds(cs)["DLID-00000000s002"], {"added"})

    def test_a_removed_section_is_deleted(self):
        self.publish()
        self.write("docs/a.md", A_TEXT.replace(f" {S1}", ""))
        cs = self.changes()
        self.assertEqual(self.section_kinds(cs)[S1], {"deleted"})

    def test_a_renamed_heading_is_heading_changed(self):
        self.publish()
        self.write("docs/a.md", A_TEXT.replace(f"# A {S1}", f"# 名前を変えた {S1}"))
        cs = self.changes()
        self.assertIn("heading_changed", self.section_kinds(cs)[S1])

    def test_a_section_pushed_down_by_a_new_one_is_moved(self):
        self.publish()
        self.write(
            "docs/a.md",
            A_TEXT.replace(f"# A {S1}", f"# 先頭 DLID-00000000s002\n\n## A {S1}"),
        )
        cs = self.changes()
        self.assertIn("moved", self.section_kinds(cs)[S1])

    def test_a_move_is_path_changed(self):
        self.publish()
        (self.root / "docs/b.md").rename(self.root / "docs/moved.md")
        cs = self.changes(("docs/a.md", "docs/moved.md"))
        change = next(d for d in cs.documents if d.doc_link_id == ID_B)
        self.assertEqual(change.kinds, (change_set.CHANGE_PATH,))
        self.assertEqual(
            (change.old_path, change.new_path), ("docs/b.md", "docs/moved.md")
        )

    def test_a_new_reference_is_references_changed(self):
        self.publish()
        self.write(
            "docs/a.md",
            A_TEXT + f'\n[b][b]\n\n[b]: b.md "{ID_B}"\n',
        )
        cs = self.changes()
        self.assertIn(change_set.CHANGE_REFERENCES, self.kinds(cs)[ID_A])

    def test_a_document_outside_the_target_is_not_a_departure(self):
        self.publish()
        cs = self.changes(("docs/a.md",))
        self.assertEqual(self.kinds(cs), {ID_A: set()})
        self.assertEqual(cs.sections, ())

    def test_a_broken_record_fails_without_being_replaced(self):
        self.publish()
        state_store.dlid_record_path(self.root, ID_A).write_bytes(b"{broken")
        with self.assertRaises(change_set.ChangeFailure) as caught:
            self.changes()
        self.assertEqual(caught.exception.kind, change_set.FAILURE_STATE_UNREADABLE)


class DependencyDirectionTest(unittest.TestCase):
    def test_dlid_change_does_not_import_toc_modules(self):
        tree = ast.parse((SCRIPTS_DIR / "dlid_change.py").read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        self.assertEqual(
            imported
            & {
                "toc_candidate",
                "toc_check",
                "update_plan",
                "search_prepare",
                "docdb_sync",
            },
            set(),
        )

    def test_the_baseline_never_reads_a_confirmed_toc(self):
        source = (SCRIPTS_DIR / "dlid_change.py").read_text(encoding="utf-8")
        self.assertNotIn("load_confirmed_toc", source)
        self.assertNotIn("load_toc_document", source)


if __name__ == "__main__":
    unittest.main()
