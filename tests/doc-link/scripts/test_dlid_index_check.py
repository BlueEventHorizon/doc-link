"""`dlid_index_check`（[DLID 索引]の鮮度の判定）の試験。入口 script の試験は tests/doc-link/check-dlid-index/ にある。"""

import ast
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS_DIR = PROJECT_ROOT / "plugins" / "doc-link" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import dlid_index  # noqa: E402
import dlid_index_check  # noqa: E402
import state_store  # noqa: E402
import target_spec  # noqa: E402

ID_A = "DLID-0123456789ab"
ID_B = "DLID-abcdefghjkmn"
A_TEXT = f"---\ndoc_link_id: {ID_A}\n---\n# A DLID-00000000s001\n\nbody\n"
B_TEXT = f"---\ndoc_link_id: {ID_B}\n---\n# B DLID-00000000s002\n"


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.write("docs/a.md", A_TEXT)
        self.write("docs/b.md", B_TEXT)
        self.spec = target_spec.TargetSpec(key="k", dirs=("docs",))

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))

    def index(self):
        expansion = target_spec.expand(self.spec, self.root)
        dlid_index.build(self.root, "t", self.spec, expansion.files)

    def check(self):
        return dlid_index_check.check_dlid_index(self.root, self.spec)


class StatusTest(Base):
    def test_not_built(self):
        result = self.check()
        self.assertEqual(result.status, dlid_index_check.STATUS_NOT_BUILT)
        self.assertEqual(result.counts["new"], 2)

    def test_empty_target_is_up_to_date(self):
        spec = target_spec.TargetSpec(key="k", dirs=("docs",), exclude=("docs",))
        result = dlid_index_check.check_dlid_index(self.root, spec)
        self.assertEqual(result.status, dlid_index_check.STATUS_UP_TO_DATE)

    def test_up_to_date_after_indexing(self):
        self.index()
        result = self.check()
        self.assertEqual(result.status, dlid_index_check.STATUS_UP_TO_DATE)
        self.assertEqual(result.documents, ())
        self.assertEqual(result.sections, ())

    def test_a_path_change_needs_an_update(self):
        self.index()
        (self.root / "docs/b.md").rename(self.root / "docs/moved.md")
        result = self.check()
        self.assertEqual(result.status, dlid_index_check.STATUS_UPDATE_NEEDED)
        self.assertEqual(result.counts["path_changed"], 1)

    def test_a_section_change_alone_needs_an_update(self):
        self.index()
        self.write("docs/b.md", B_TEXT.replace("# B", "# B2"))
        result = self.check()
        self.assertEqual(result.status, dlid_index_check.STATUS_UPDATE_NEEDED)
        self.assertEqual(result.counts["sections"], 1)

    def test_a_departed_document_is_not_counted(self):
        self.index()
        (self.root / "docs/b.md").unlink()
        result = self.check()
        self.assertEqual(result.status, dlid_index_check.STATUS_UP_TO_DATE)
        self.assertNotIn("departed", result.counts)

    def test_a_duplicate_id_is_reported_and_alone_is_not_stale(self):
        self.index()
        self.write("docs/c.md", B_TEXT)
        result = self.check()
        self.assertEqual(result.counts["duplicate_id"], 2)
        self.assertEqual(result.status, dlid_index_check.STATUS_UP_TO_DATE)

    def test_a_missing_id_alone_is_not_stale(self):
        self.index()
        self.write("docs/c.md", "# C\n")
        result = self.check()
        self.assertEqual(result.status, dlid_index_check.STATUS_UP_TO_DATE)
        self.assertEqual(result.counts["missing_id"], 1)


class UndeterminableTest(Base):
    def test_a_broken_record(self):
        self.index()
        state_store.dlid_record_path(self.root, ID_A).write_bytes(b"{broken")
        result = self.check()
        self.assertEqual(result.status, dlid_index_check.STATUS_UNDETERMINABLE)
        self.assertEqual(result.causes[0].kind, state_store.KIND_CORRUPT)

    def test_an_unreadable_directory(self):
        problem = target_spec.Problem("docs/x", target_spec.PROBLEM_UNREADABLE)
        expansion = target_spec.Expansion(["docs/a.md"], [problem], [])
        with mock.patch.object(target_spec, "expand", return_value=expansion):
            result = self.check()
        self.assertEqual(result.status, dlid_index_check.STATUS_UNDETERMINABLE)

    def test_an_expansion_error(self):
        with mock.patch.object(target_spec, "expand", side_effect=OSError("boom")):
            result = self.check()
        self.assertEqual(result.status, dlid_index_check.STATUS_UNDETERMINABLE)
        self.assertEqual(result.causes[0].kind, dlid_index_check.CAUSE_EXPANSION)

    def test_an_unreadable_document(self):
        self.write("docs/bad.md", "x")
        (self.root / "docs/bad.md").write_bytes(b"\xff\xfe\x00")
        result = self.check()
        self.assertEqual(result.status, dlid_index_check.STATUS_UNDETERMINABLE)


class WritesNothingTest(Base):
    def test_state_and_documents_are_unchanged(self):
        self.index()
        self.write("docs/b.md", B_TEXT + "\nx\n")
        before = {
            str(p): p.read_bytes() for p in sorted(self.root.rglob("*")) if p.is_file()
        }
        self.check()
        after = {
            str(p): p.read_bytes() for p in sorted(self.root.rglob("*")) if p.is_file()
        }
        self.assertEqual(before, after)


class DependencyDirectionTest(unittest.TestCase):
    def test_does_not_import_toc_modules(self):
        tree = ast.parse(
            (SCRIPTS_DIR / "dlid_index_check.py").read_text(encoding="utf-8")
        )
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
        self.assertNotIn(
            "load_confirmed_toc",
            (SCRIPTS_DIR / "dlid_index_check.py").read_text(encoding="utf-8"),
        )


if __name__ == "__main__":
    unittest.main()
