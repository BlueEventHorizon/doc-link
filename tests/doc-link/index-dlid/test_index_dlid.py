import os
import sys
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SKILL_SCRIPTS_DIR = (
    PROJECT_ROOT / "plugins" / "doc-link" / "skills" / "index-dlid" / "scripts"
)
sys.path.insert(0, str(SKILL_SCRIPTS_DIR))

import index_dlid  # noqa: E402

sys.path.insert(0, str(PROJECT_ROOT / "plugins" / "doc-link" / "scripts"))
import dlid_index  # noqa: E402
import state_store  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_support import (  # noqa: E402
    ProjectTestCase,
    read_detail,
    run_json,
    unreadable_reference_source,
)

KEY = "k"
ID_A = "DLID-0123456789ab"
ID_B = "DLID-abcdefghjkmn"
A_TEXT = f"---\ndoc_link_id: {ID_A}\n---\n# A DLID-00000000s001\n\nbody\n"
B_TEXT = f"---\ndoc_link_id: {ID_B}\n---\n# B DLID-00000000s002\n"


class IndexDlidTest(ProjectTestCase):
    def setUp(self):
        super().setUp()
        self.write("docs/a.md", A_TEXT)
        self.write("docs/b.md", B_TEXT)

    def run_cli(self, *extra):
        return run_json(
            index_dlid.main,
            [
                "--project-root",
                str(self.root),
                "--key",
                KEY,
                "--dirs",
                "docs",
                *extra,
            ],
        )


class BuildTest(IndexDlidTest):
    def test_builds_the_index_and_the_scope_without_a_toc(self):
        code, result = self.run_cli()
        self.assertEqual(code, 0)
        self.assertEqual(result["key"], KEY)
        self.assertTrue(result["published"])
        self.assertEqual(result["change_summary"]["documents"]["new"], 2)
        self.assertEqual(result["excluded_counts"], {"missing": 0, "duplicate": 0})
        self.assertEqual(
            sorted(state_store.list_dlid_ids(self.root)), sorted([ID_A, ID_B])
        )
        self.assertEqual(state_store.list_toc_keys(self.root), [])
        self.assertTrue(state_store.document_scope_path(self.root, KEY).is_file())
        self.assertFalse((self.root / ".doc-link" / "toc").exists())

    def test_does_not_write_the_documents(self):
        before = self.snapshot("docs")
        code, result = self.run_cli()
        self.assertEqual((code, result["published"]), (0, True))
        self.assertEqual(self.snapshot("docs"), before)

    def test_stdout_has_counts_and_the_detail_has_the_findings(self):
        _, result = self.run_cli()
        self.assertNotIn("change_set", result)
        self.assertNotIn("reference_findings", result)
        detail = read_detail(result)
        self.assertEqual(
            set(detail),
            {"key", "change_set", "reference_findings", *dlid_index.REPORTED_ITEMS},
        )
        self.assertEqual(
            result["reference_check"],
            {"summary": {}, **{name: 0 for name in dlid_index.REPORTED_ITEMS}},
        )
        self.assertEqual(len(detail["change_set"]["documents"]), 2)
        self.assertEqual(detail["reference_findings"], [])

    def test_a_reference_finding_is_counted_and_listed_in_the_detail(self):
        self.write("docs/a.md", A_TEXT + '\n[x]: gone.md "DLID-zzzzzzzzzzzz"\n')
        code, result = self.run_cli()
        self.assertEqual(code, 0)
        self.assertEqual(result["reference_check"]["summary"]["absent"], 1)
        detail = read_detail(result)
        self.assertEqual(
            [(f["source_path"], f["category"]) for f in detail["reference_findings"]],
            [("docs/a.md", "absent")],
        )

    def test_a_second_run_does_not_rewrite_anything(self):
        self.run_cli()
        before = self.snapshot(".doc-link")
        code, result = self.run_cli()
        self.assertEqual(code, 0)
        self.assertFalse(result["published"])
        self.assertEqual(self.snapshot(".doc-link"), before)

    def test_a_corrupt_record_of_another_key_is_reported_and_the_build_completes(self):
        self.write(".doc-link/scopes/other.json", "{")
        code, result = self.run_cli()
        self.assertEqual(code, 0, result)
        self.assertTrue(result["published"])
        self.assertEqual(result["reference_check"]["unreadable_scopes"], 1)
        self.assertTrue(any("unreadable_scopes" in w for w in result["warnings"]))
        self.assertEqual(
            [s["key"] for s in read_detail(result)["unreadable_scopes"]], ["other"]
        )

    def test_an_unreadable_reference_source_fails_and_writes_nothing(self):
        before = self.saved_files()
        with unreadable_reference_source("docs/a.md"):
            code, result = self.run_cli()
        self.assertEqual(code, 3)
        self.assertEqual(result["stage"], dlid_index.STAGE_REFERENCES)
        (problem,) = result["problems"]
        self.assertEqual((problem["doc_link_id"], problem["path"]), (ID_A, "docs/a.md"))
        self.assertIn("読めない", problem["cause"])
        self.assertEqual(self.saved_files(), before)

    def test_excluded_documents_are_counted_and_not_recorded(self):
        self.write("docs/c.md", "# C\n")
        _, result = self.run_cli()
        self.assertEqual(result["excluded_counts"], {"missing": 1, "duplicate": 0})
        self.assertEqual(len(state_store.list_dlid_ids(self.root)), 2)

    def test_documents_with_the_same_id_are_counted_and_not_recorded(self):
        self.write("docs/c.md", f"---\ndoc_link_id: {ID_A}\n---\n# C\n")
        code, result = self.run_cli()
        self.assertEqual(code, 0)
        self.assertEqual(result["excluded_counts"], {"missing": 0, "duplicate": 2})
        self.assertEqual(state_store.list_dlid_ids(self.root), [ID_B])

    def test_a_change_is_reported_against_the_previous_index(self):
        self.run_cli()
        self.write("docs/b.md", B_TEXT + "\n追記\n")
        _, result = self.run_cli()
        self.assertTrue(result["published"])
        self.assertEqual(result["change_summary"]["documents"]["content_changed"], 1)

    def test_a_toc_that_exists_is_neither_read_nor_changed(self):
        toc = self.root / ".doc-link" / "toc" / "k.json"
        toc.parent.mkdir(parents=True)
        toc.write_bytes(b"{broken")
        before = {p: p.read_bytes() for p in toc.parent.rglob("*") if p.is_file()}
        code, result = self.run_cli()
        # 読んでいれば壊れた ToC で失敗する。読まないので完了し、ToC は変わらない
        self.assertEqual(code, 0)
        self.assertTrue(result["published"])
        after = {p: p.read_bytes() for p in toc.parent.rglob("*") if p.is_file()}
        self.assertEqual(after, before)

    def test_no_ai_field_is_made_and_no_generation_is_requested(self):
        code, result = self.run_cli()
        self.assertEqual(code, 0)
        # `toc-updater` への依頼（`action`・`batches`）を返さない
        self.assertEqual({"action", "batches"} & set(result), set())
        self.assertFalse((self.root / ".temp" / "doc-link" / "index-docs").exists())
        for doc_id in (ID_A, ID_B):
            record = state_store.load_dlid_record(self.root, doc_id)
            self.assertEqual(
                {"purpose", "summary", "tasks", "keywords"} & set(record), set()
            )


class MultiKeyTest(IndexDlidTest):
    """同じ文書を複数のキーが持つとき、記録は文書ごとに 1 つで、キーごとに[文書スコープ]を持つ。"""

    def run_key(self, key, *args):
        return run_json(
            index_dlid.main, ["--project-root", str(self.root), "--key", key, *args]
        )

    def test_two_keys_share_one_record_per_document(self):
        self.run_cli()
        records = {
            doc_id: state_store.dlid_record_path(self.root, doc_id).read_bytes()
            for doc_id in (ID_A, ID_B)
        }
        code, result = self.run_key("k2", "--paths", "docs/a.md")
        self.assertEqual(code, 0)
        self.assertFalse(result["published"])
        self.assertEqual(
            {
                doc_id: state_store.dlid_record_path(self.root, doc_id).read_bytes()
                for doc_id in (ID_A, ID_B)
            },
            records,
        )
        self.assertEqual(
            sorted(state_store.list_scope_keys(self.root)), sorted([KEY, "k2"])
        )

    def test_the_second_key_does_not_change_the_first_scope(self):
        self.run_cli()
        scope = state_store.document_scope_path(self.root, KEY).read_bytes()
        code, _ = self.run_key("k2", "--paths", "docs/a.md")
        self.assertEqual(code, 0)
        self.assertEqual(
            state_store.document_scope_path(self.root, KEY).read_bytes(), scope
        )

    def test_a_change_seen_through_one_key_is_not_a_change_for_the_other(self):
        self.run_cli()
        self.write("docs/a.md", A_TEXT + "\n追記\n")
        self.run_key("k2", "--paths", "docs/a.md")
        _, result = self.run_cli()
        self.assertEqual(result["change_summary"]["documents"]["content_changed"], 0)


class PartialFailureTest(IndexDlidTest):
    def run_with_a_failure_on_the_second_write(self):
        """2 回目の書き込みだけが失敗する。ほかの書き込みは、成功する状態のままである。"""
        real = os.replace
        calls = {"n": 0}

        def second_replace_fails(src, dst, *args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 2:
                raise OSError("boom")
            return real(src, dst, *args, **kwargs)

        with mock.patch("state_store.os.replace", side_effect=second_replace_fails):
            return self.run_cli()

    def test_a_failure_leaves_the_toc_unchanged(self):
        toc = self.root / ".doc-link" / "toc" / "k.json"
        toc.parent.mkdir(parents=True)
        toc.write_bytes(b"toc")
        code, _ = self.run_with_a_failure_on_the_second_write()
        self.assertEqual(code, 3)
        self.assertEqual([p.name for p in toc.parent.rglob("*")], ["k.json"])
        self.assertEqual(toc.read_bytes(), b"toc")

    def test_the_documents_published_before_a_failure_stay_and_the_rest_converges(self):
        code, result = self.run_with_a_failure_on_the_second_write()
        self.assertEqual(code, 3)
        self.assertEqual(result["stage"], dlid_index.STAGE_PUBLISH)
        self.assertEqual(len(state_store.list_dlid_ids(self.root)), 1)
        self.assertFalse(state_store.document_scope_path(self.root, KEY).exists())
        code, result = self.run_cli()
        self.assertEqual(code, 0)
        self.assertTrue(result["published"])
        self.assertEqual(
            sorted(state_store.list_dlid_ids(self.root)), sorted([ID_A, ID_B])
        )
        self.assertTrue(state_store.document_scope_path(self.root, KEY).is_file())


class ScopeChangeTest(IndexDlidTest):
    """同じキーの[文書スコープ]を、違う指定で置き換えたとき、変更前後と警告を返す（AC-065）。"""

    def test_a_first_build_does_not_report_a_scope_change(self):
        code, result = self.run_cli()
        self.assertEqual(code, 0)
        self.assertIsNone(result["scope_changed"])
        self.assertEqual(result["warnings"], [])

    def test_rebuilding_with_the_same_scope_does_not_report_a_change(self):
        self.run_cli()
        _, result = self.run_cli()
        self.assertIsNone(result["scope_changed"])

    def test_rebuilding_with_another_scope_reports_before_and_after(self):
        self.run_cli()
        code, result = self.run_cli("--exclude", "docs/b.md")
        self.assertEqual(code, 0)
        self.assertEqual(result["scope_changed"]["before"]["exclude"], [])
        self.assertEqual(result["scope_changed"]["after"]["exclude"], ["docs/b.md"])
        self.assertTrue(any("文書スコープ" in w for w in result["warnings"]))
        self.assertEqual(
            state_store.load_document_scope(self.root, KEY)["exclude"], ["docs/b.md"]
        )


class KeyOnlyTest(IndexDlidTest):
    """`--key` だけの実行は、記録された[文書スコープ]を使う。記録が無いキーは拒否する。"""

    def run_key_only(self, key=KEY):
        return run_json(
            index_dlid.main, ["--project-root", str(self.root), "--key", key]
        )

    def test_a_key_alone_rebuilds_with_the_recorded_scope(self):
        self.run_cli("--exclude", "docs/b.md")
        self.write("docs/a.md", A_TEXT + "\n追記\n")
        code, result = self.run_key_only()
        self.assertEqual(code, 0, result)
        self.assertTrue(result["published"])
        self.assertEqual(result["change_summary"]["documents"]["content_changed"], 1)
        self.assertEqual(state_store.list_dlid_ids(self.root), [ID_A])
        self.assertIsNone(result["scope_changed"])
        self.assertEqual(
            state_store.load_document_scope(self.root, KEY)["exclude"], ["docs/b.md"]
        )

    def test_a_key_alone_without_a_record_is_rejected_and_writes_nothing(self):
        before = self.snapshot()
        code, result = self.run_key_only()
        self.assertEqual(code, 1)
        self.assertIn("記録されていない", "".join(result["errors"]))
        self.assertEqual(self.snapshot(), before)


class FailureTest(IndexDlidTest):
    def test_a_rejected_target_is_exit_1_and_writes_nothing(self):
        before = self.snapshot()
        for args, reason in (
            ((), "対象の指定がない"),
            (("--all",), "廃止した"),
            (("--dirs", "docs"), "--key が必要"),
            (("--key", "all", "--dirs", "docs"), "予約語"),
        ):
            with self.subTest(args=args):
                code, result = run_json(
                    index_dlid.main, ["--project-root", str(self.root), *args]
                )
                self.assertEqual(code, 1)
                self.assertIn(reason, "".join(result["errors"]))
                self.assertEqual(self.snapshot(), before)

    def test_a_publish_failure_is_exit_3_with_stage_and_problems(self):
        with mock.patch("state_store.os.replace", side_effect=OSError("boom")):
            code, result = self.run_cli()
        self.assertEqual(code, 3)
        self.assertEqual(result["stage"], dlid_index.STAGE_PUBLISH)
        self.assertEqual([p["doc_link_id"] for p in result["problems"]], [ID_A])
        self.assertIn("boom", "".join(result["errors"]))
        self.assertFalse(state_store.document_scope_path(self.root, KEY).exists())

    def test_rerunning_after_a_failure_converges(self):
        with mock.patch("state_store.os.replace", side_effect=OSError("boom")):
            self.assertEqual(self.run_cli()[0], 3)
        code, result = self.run_cli()
        self.assertEqual((code, result["published"]), (0, True))
        self.assertEqual(
            sorted(state_store.list_dlid_ids(self.root)), sorted([ID_A, ID_B])
        )

    @unittest.skipIf(os.geteuid() == 0, "root は権限で読めなくならない")
    def test_an_unreadable_directory_is_exit_3_and_writes_nothing(self):
        locked = self.root / "docs" / "locked"
        locked.mkdir()
        before = self.snapshot()
        locked.chmod(0)
        self.addCleanup(locked.chmod, 0o755)
        code, result = self.run_cli()
        self.assertEqual(code, 3)
        self.assertEqual(result["stage"], "target_scope")
        self.assertEqual([p["path"] for p in result["problems"]], ["docs/locked"])
        self.assertEqual(self.snapshot(), before)

    def test_a_broken_record_is_exit_3_and_is_not_replaced(self):
        self.run_cli()
        path = state_store.dlid_record_path(self.root, ID_A)
        path.write_bytes(b"{broken")
        code, result = self.run_cli()
        self.assertEqual(code, 3)
        self.assertEqual(result["stage"], dlid_index.STAGE_CHANGES)
        self.assertEqual(path.read_bytes(), b"{broken")


if __name__ == "__main__":
    unittest.main()
