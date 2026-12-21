"""`change_set`（照合の核）の試験。[確定 ToC]との照合は test_toc_change.py、[DLID 索引]との照合は test_dlid_change.py にある。"""

import ast
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS_DIR = PROJECT_ROOT / "plugins" / "doc-link" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import change_set  # noqa: E402
from content_hash import document_content_hash  # noqa: E402

ID_A = "DLID-0123456789ab"
ID_B = "DLID-abcdefghjkmn"
A_TEXT = f"---\ndoc_link_id: {ID_A}\n---\n# A DLID-00000000s001\n\nbody\n"
B_TEXT = f"---\ndoc_link_id: {ID_B}\n---\n# B DLID-00000000s002\n"


def baseline(hashes=None, paths=None, departable=False, first_build=False):
    hashes = hashes or {}
    return change_set.Baseline(
        hashes=hashes,
        paths=paths or {},
        references={doc_id: () for doc_id in hashes},
        sections={},
        first_build=first_build,
        departable=departable,
    )


class CompareTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        for path, text in (("a.md", A_TEXT), ("b.md", B_TEXT)):
            (self.root / path).write_bytes(text.encode("utf-8"))

    def compare(self, base):
        seen = {}

        def load(root, current_ids, excluded_ids):
            seen["args"] = (root, current_ids, excluded_ids)
            return base

        result = change_set.compare_documents(self.root, ["a.md", "b.md"], load)
        return result, seen["args"]

    def kinds(self, result):
        return {d.doc_link_id: d.kinds for d in result.documents}

    def test_the_loader_receives_the_current_and_excluded_ids(self):
        (self.root / "c.md").write_bytes(b"# C\n")
        seen = {}

        def load(root, current_ids, excluded_ids):
            seen["ids"] = (current_ids, excluded_ids)
            return baseline(first_build=True)

        change_set.compare_documents(self.root, ["a.md", "b.md", "c.md"], load)
        self.assertEqual(seen["ids"], ({ID_A, ID_B}, set()))

    def test_first_build_makes_everything_new(self):
        result, _ = self.compare(baseline(first_build=True))
        self.assertTrue(result.first_build)
        self.assertEqual(
            self.kinds(result),
            {ID_A: (change_set.CHANGE_NEW,), ID_B: (change_set.CHANGE_NEW,)},
        )

    def test_unknown_documents_are_new_and_known_unchanged_ones_are_not(self):
        base = baseline(
            hashes={ID_A: document_content_hash(A_TEXT)}, paths={ID_A: "a.md"}
        )
        result, _ = self.compare(base)
        self.assertEqual(self.kinds(result), {ID_A: (), ID_B: (change_set.CHANGE_NEW,)})

    def test_hash_and_path_differences_are_reported(self):
        base = baseline(hashes={ID_A: "0" * 64}, paths={ID_A: "old.md"})
        result, _ = self.compare(base)
        self.assertEqual(
            self.kinds(result)[ID_A],
            (change_set.CHANGE_PATH, change_set.CHANGE_CONTENT),
        )

    def test_departure_is_judged_only_when_the_baseline_asks_for_it(self):
        base = baseline(
            hashes={"DLID-zzzzzzzzzzzz": "0" * 64},
            paths={},
            departable=True,
        )
        result, _ = self.compare(base)
        self.assertEqual(result.documents[-1].kinds, (change_set.CHANGE_DEPARTED,))
        base = baseline(
            hashes={"DLID-zzzzzzzzzzzz": "0" * 64}, paths={}, departable=False
        )
        result, _ = self.compare(base)
        self.assertNotIn(
            change_set.CHANGE_DEPARTED,
            [k for d in result.documents for k in d.kinds],
        )

    def test_section_changes_are_judged_against_the_baseline_sections(self):
        base = baseline(first_build=True)
        base = change_set.Baseline(
            {},
            {},
            {},
            {"DLID-00000000s999": change_set.SectionValue(ID_A, 0, "gone", "0" * 64)},
            True,
            False,
        )
        result, _ = self.compare(base)
        by_id = {c.section_id: c.kinds for c in result.sections}
        self.assertEqual(by_id["DLID-00000000s999"], (change_set.SECTION_DELETED,))
        self.assertEqual(by_id["DLID-00000000s001"], (change_set.SECTION_ADDED,))


class DependencyDirectionTest(unittest.TestCase):
    """照合の核は、[ToC]も[DLID 索引]の管理状態も読まない（比べる元は呼び出し側が渡す）。"""

    def test_change_set_does_not_import_state_or_toc_modules(self):
        tree = ast.parse((SCRIPTS_DIR / "change_set.py").read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        self.assertEqual(
            imported
            & {
                "state_store",
                "toc_change",
                "toc_candidate",
                "toc_check",
                "update_plan",
                "dlid_change",
            },
            set(),
        )


if __name__ == "__main__":
    unittest.main()
