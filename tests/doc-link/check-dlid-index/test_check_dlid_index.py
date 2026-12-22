import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
CHECK_SCRIPTS_DIR = (
    PROJECT_ROOT / "plugins" / "doc-link" / "skills" / "check-dlid-index" / "scripts"
)
INDEX_SCRIPTS_DIR = (
    PROJECT_ROOT / "plugins" / "doc-link" / "skills" / "index-dlid" / "scripts"
)
sys.path.insert(0, str(CHECK_SCRIPTS_DIR))
sys.path.insert(0, str(INDEX_SCRIPTS_DIR))

import check_dlid_index  # noqa: E402
import index_dlid  # noqa: E402

sys.path.insert(0, str(PROJECT_ROOT / "plugins" / "doc-link" / "scripts"))
import state_store  # noqa: E402

KEY = "k"
ID_A = "DLID-0123456789ab"
ID_B = "DLID-abcdefghjkmn"
A_TEXT = f"---\ndoc_link_id: {ID_A}\n---\n# A DLID-00000000s001\n\nbody\n"
B_TEXT = f"---\ndoc_link_id: {ID_B}\n---\n# B DLID-00000000s002\n"


class CheckDlidIndexTest(unittest.TestCase):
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

    def args(self):
        return ["--project-root", str(self.root), "--key", KEY, "--dirs", "docs"]

    def check(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = check_dlid_index.main(self.args())
        return code, json.loads(out.getvalue())

    def index(self):
        with contextlib.redirect_stdout(io.StringIO()):
            return index_dlid.main(self.args())

    def snapshot(self):
        return {
            str(p.relative_to(self.root)): p.read_bytes()
            for p in sorted(self.root.rglob("*"))
            if p.is_file() and ".temp" not in p.relative_to(self.root).parts
        }


class StatusTest(CheckDlidIndexTest):
    def test_not_built_without_any_record(self):
        code, result = self.check()
        self.assertEqual((code, result["status"]), (0, "not_built"))

    def test_up_to_date_right_after_indexing(self):
        self.index()
        code, result = self.check()
        self.assertEqual((code, result["status"]), (0, "up_to_date"))
        self.assertEqual(result["counts"]["new"], 0)

    def test_update_needed_after_a_content_change(self):
        self.index()
        self.write("docs/b.md", B_TEXT + "\n追記\n")
        code, result = self.check()
        self.assertEqual((code, result["status"]), (0, "update_needed"))
        self.assertEqual(result["counts"]["content_changed"], 1)

    def test_update_needed_for_a_new_document(self):
        self.index()
        self.write("docs/c.md", "---\ndoc_link_id: DLID-pqrstvwxyz01\n---\n# C\n")
        _, result = self.check()
        self.assertEqual(result["status"], "update_needed")
        self.assertEqual(result["counts"]["new"], 1)

    def test_a_new_reference_is_counted_as_references_changed(self):
        self.index()
        self.write("docs/a.md", A_TEXT + f'\n[b][b]\n\n[b]: b.md "{ID_B}"\n')
        _, result = self.check()
        self.assertEqual(result["status"], "update_needed")
        self.assertEqual(result["counts"]["references_changed"], 1)

    def test_a_renamed_heading_is_counted_in_sections(self):
        self.index()
        self.write("docs/b.md", B_TEXT.replace("# B ", "# 改名 "))
        _, result = self.check()
        self.assertEqual(result["status"], "update_needed")
        self.assertGreaterEqual(result["counts"]["sections"], 1)

    def test_a_document_without_an_id_alone_does_not_make_it_stale(self):
        self.index()
        self.write("docs/c.md", "# C\n")
        _, result = self.check()
        self.assertEqual(result["status"], "up_to_date")
        self.assertEqual(result["counts"]["missing_id"], 1)

    def test_a_toc_is_neither_needed_nor_read(self):
        self.index()
        toc = self.root / ".doc-link" / "toc" / "k.json"
        toc.parent.mkdir(parents=True)
        toc.write_bytes(b"{broken")
        _, result = self.check()
        self.assertEqual(result["status"], "up_to_date")


class KeyOnlyTest(CheckDlidIndexTest):
    """`--key` だけを渡したとき、そのキーの記録された[文書スコープ]を使う（要件 AC-064）。"""

    def check_key_only(self, key=KEY):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = check_dlid_index.main(
                ["--project-root", str(self.root), "--key", key]
            )
        return code, json.loads(out.getvalue())

    def check_keyless(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = check_dlid_index.main(["--project-root", str(self.root)])
        return code, json.loads(out.getvalue())

    def test_without_a_key_gives_the_same_result_as_the_recorded_key(self):
        self.index()
        self.write("docs/b.md", B_TEXT + "\n追記\n")
        _, only = self.check_key_only()
        code, result = self.check_keyless()
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], only["status"])
        self.assertEqual(result["counts"], only["counts"])
        self.assertIsNone(result["target_spec"]["key"])

    def test_key_only_gives_the_same_result_as_the_explicit_target(self):
        self.index()
        self.write("docs/b.md", B_TEXT + "\n追記\n")
        _, explicit = self.check()
        code, result = self.check_key_only()
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "update_needed")
        self.assertEqual(result["counts"], explicit["counts"])

    def test_key_only_sees_a_document_added_inside_the_recorded_scope(self):
        self.index()
        self.write("docs/c.md", "---\ndoc_link_id: DLID-pqrstvwxyz01\n---\n# C\n")
        _, result = self.check_key_only()
        self.assertEqual(result["counts"]["new"], 1)

    def test_key_only_ignores_a_document_outside_the_recorded_scope(self):
        self.index()
        self.write("other/c.md", "---\ndoc_link_id: DLID-pqrstvwxyz01\n---\n# C\n")
        _, result = self.check_key_only()
        self.assertEqual(result["status"], "up_to_date")

    def test_key_only_without_a_record_fails_with_the_guidance_and_writes_nothing(self):
        before = self.snapshot()
        code, result = self.check_key_only("no-such-key")
        self.assertEqual(code, 1)
        self.assertIn("index-dlid", "".join(result["errors"]))
        self.assertEqual(self.snapshot(), before)


class OutputTest(CheckDlidIndexTest):
    def test_stdout_has_counts_and_the_detail_has_the_documents(self):
        self.index()
        self.write("docs/b.md", B_TEXT + "\n追記\n")
        _, result = self.check()
        self.assertNotIn("documents", result)
        detail = json.loads(Path(result["detail_path"]).read_bytes().decode("utf-8"))
        self.assertEqual(
            [(d["doc_link_id"], d["kinds"]) for d in detail["documents"]],
            [(ID_B, ["content_changed"])],
        )

    def test_writes_nothing_but_the_detail_file(self):
        self.index()
        self.write("docs/b.md", B_TEXT + "\n追記\n")
        before = self.snapshot()
        self.check()
        self.assertEqual(self.snapshot(), before)


class FailureTest(CheckDlidIndexTest):
    def test_a_rejected_target_is_exit_1(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = check_dlid_index.main(["--project-root", str(self.root)])
        self.assertEqual(code, 1)
        self.assertIn("errors", json.loads(out.getvalue()))

    def test_a_broken_record_is_undeterminable_and_exit_1(self):
        self.index()
        state_store.dlid_record_path(self.root, ID_A).write_bytes(b"{broken")
        code, result = self.check()
        self.assertEqual(code, 1)
        self.assertIn("判定できない", result["errors"][0])


if __name__ == "__main__":
    unittest.main()
