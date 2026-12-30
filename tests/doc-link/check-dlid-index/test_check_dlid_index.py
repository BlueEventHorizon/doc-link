import json
import sys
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

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_support import ProjectTestCase, run_json  # noqa: E402

KEY = "k"
ID_A = "DLID-0123456789ab"
ID_B = "DLID-abcdefghjkmn"
A_TEXT = f"---\ndoc_link_id: {ID_A}\n---\n# A DLID-00000000s001\n\nbody\n"
B_TEXT = f"---\ndoc_link_id: {ID_B}\n---\n# B DLID-00000000s002\n"


class CheckDlidIndexTest(ProjectTestCase):
    def setUp(self):
        super().setUp()
        self.write("docs/a.md", A_TEXT)
        self.write("docs/b.md", B_TEXT)

    def args(self):
        return ["--project-root", str(self.root), "--key", KEY, "--dirs", "docs"]

    def check(self):
        return run_json(check_dlid_index.main, self.args())

    def index(self):
        code, _ = run_json(index_dlid.main, self.args())
        self.assertEqual(code, 0)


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
        return run_json(
            check_dlid_index.main, ["--project-root", str(self.root), "--key", key]
        )

    def check_keyless(self):
        return run_json(check_dlid_index.main, ["--project-root", str(self.root)])

    def test_without_a_key_checks_every_recorded_scope(self):
        self.index()
        other = "---\ndoc_link_id: DLID-pqrstvwxyz01\n---\n# C\n"
        self.write("other/c.md", other)
        code, indexed = run_json(
            index_dlid.main,
            ["--project-root", str(self.root), "--key", "k2", "--dirs", "other"],
        )
        self.assertEqual(code, 0, indexed)
        self.write("docs/b.md", B_TEXT + "\n追記\n")
        self.write("other/c.md", other + "\n追記\n")
        for key in (KEY, "k2"):
            _, only = self.check_key_only(key)
            self.assertEqual(only["counts"]["content_changed"], 1)
        code, result = self.check_keyless()
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "update_needed")
        self.assertEqual(result["counts"]["content_changed"], 2)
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

    def test_a_target_different_from_the_record_is_rejected(self):
        self.index()
        before = self.saved_files()
        code, result = run_json(
            check_dlid_index.main,
            ["--project-root", str(self.root), "--key", KEY, "--paths", "docs/a.md"],
        )
        self.assertEqual(code, 1)
        self.assertIn("記録された文書スコープ", "".join(result["errors"]))
        self.assertNotIn("status", result)
        self.assertEqual(self.saved_files(), before)

    def test_key_only_without_a_record_fails_with_the_guidance_and_writes_nothing(self):
        before = self.saved_files()
        code, result = self.check_key_only("no-such-key")
        self.assertEqual(code, 1)
        self.assertIn("index-dlid", "".join(result["errors"]))
        self.assertEqual(self.saved_files(), before)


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
        before = self.saved_files()
        work_before = self.work_files()
        code, result = self.check()
        self.assertEqual((code, result["status"]), (0, "update_needed"))
        self.assertEqual(self.saved_files(), before)
        self.assertEqual(
            [name for name in self.work_files() if name not in work_before],
            [f".temp/doc-link/check-dlid-index/detail-{KEY}.json"],
        )

    def test_stdout_size_does_not_grow_with_the_number_of_documents(self):
        self.index()
        sizes = []
        for total in (1, 200):
            for index in range(total):
                text = f"---\ndoc_link_id: dl-n{index:05d}\n---\n# N\n"
                self.write(f"docs/new{index}.md", text)
            code, result = self.check()
            self.assertEqual(code, 0)
            self.assertEqual(result["counts"]["new"], total)
            sizes.append(len(json.dumps(result, ensure_ascii=False)))
        self.assertLess(abs(sizes[1] - sizes[0]), 20)


class FailureTest(CheckDlidIndexTest):
    def run_rejected(self, *args):
        """拒否される引数で実行し、理由の文を返す。何も書かないことも確かめる。"""
        before = self.saved_files()
        code, result = run_json(
            check_dlid_index.main, ["--project-root", str(self.root), *args]
        )
        self.assertEqual(code, 1)
        self.assertEqual(self.saved_files(), before)
        self.assertFalse((self.root / ".temp").exists())
        return "".join(result["errors"])

    def test_a_rejected_target_is_exit_1(self):
        for args, reason in (
            (("--all",), "廃止した"),
            (("--dirs", "docs"), "--key が必要"),
            (("--key", "all", "--dirs", "docs"), "予約語"),
        ):
            with self.subTest(args=args):
                self.assertIn(reason, self.run_rejected(*args))

    def test_an_unwritable_detail_file_is_exit_1(self):
        self.index()
        self.write(".temp/doc-link/check-dlid-index", "not a directory")
        code, result = self.check()
        self.assertEqual(code, 1)
        self.assertIn("明細ファイルを書けない", "".join(result["errors"]))
        self.assertNotIn("status", result)

    def test_no_arguments_without_a_recorded_scope_is_exit_1(self):
        self.assertIn("1 つも記録されていない", self.run_rejected())

    def test_a_broken_record_is_undeterminable_and_exit_1(self):
        self.index()
        state_store.dlid_record_path(self.root, ID_A).write_bytes(b"{broken")
        code, result = self.check()
        self.assertEqual(code, 1)
        self.assertIn("判定できない", result["errors"][0])


if __name__ == "__main__":
    unittest.main()
