import contextlib
import io
import json
import os
import sys
import tempfile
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

KEY = "k"
ID_A = "DLID-0123456789ab"
ID_B = "DLID-abcdefghjkmn"
A_TEXT = f"---\ndoc_link_id: {ID_A}\n---\n# A DLID-00000000s001\n\nbody\n"
B_TEXT = f"---\ndoc_link_id: {ID_B}\n---\n# B DLID-00000000s002\n"


class IndexDlidTest(unittest.TestCase):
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

    def run_cli(self, *extra):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = index_dlid.main(
                [
                    "--project-root",
                    str(self.root),
                    "--key",
                    KEY,
                    "--dirs",
                    "docs",
                    *extra,
                ]
            )
        return code, json.loads(out.getvalue())

    def state(self):
        return {
            str(p.relative_to(self.root)): p.read_bytes()
            for p in sorted((self.root / ".doc-link").rglob("*"))
            if p.is_file()
        }

    def documents(self):
        return {
            str(p.relative_to(self.root)): p.read_bytes()
            for p in sorted((self.root / "docs").rglob("*"))
            if p.is_file()
        }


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
        before = self.documents()
        self.run_cli()
        self.assertEqual(self.documents(), before)

    def test_stdout_has_counts_and_the_detail_has_the_findings(self):
        _, result = self.run_cli()
        self.assertNotIn("change_set", result)
        self.assertNotIn("reference_findings", result)
        detail = json.loads(Path(result["detail_path"]).read_bytes().decode("utf-8"))
        self.assertEqual(set(detail), {"key", "change_set", "reference_findings"})
        self.assertEqual(len(detail["change_set"]["documents"]), 2)

    def test_a_second_run_does_not_rewrite_anything(self):
        self.run_cli()
        before = self.state()
        code, result = self.run_cli()
        self.assertEqual(code, 0)
        self.assertFalse(result["published"])
        self.assertEqual(self.state(), before)

    def test_excluded_documents_are_counted_and_not_recorded(self):
        self.write("docs/c.md", "# C\n")
        _, result = self.run_cli()
        self.assertEqual(result["excluded_counts"], {"missing": 1, "duplicate": 0})
        self.assertEqual(len(state_store.list_dlid_ids(self.root)), 2)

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


class MultiKeyTest(IndexDlidTest):
    """同じ文書を複数のキーが持つとき、記録は文書ごとに 1 つで、キーごとに[文書スコープ]を持つ。"""

    def run_key(self, key, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = index_dlid.main(
                ["--project-root", str(self.root), "--key", key, *args]
            )
        return code, json.loads(out.getvalue())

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
        self.run_key("k2", "--paths", "docs/a.md")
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
    def test_the_documents_published_before_a_failure_stay_and_the_rest_converges(self):
        real = os.replace
        calls = {"n": 0}

        def second_replace_fails(src, dst, *args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 2:
                raise OSError("boom")
            return real(src, dst, *args, **kwargs)

        with mock.patch("state_store.os.replace", side_effect=second_replace_fails):
            code, result = self.run_cli()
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
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = index_dlid.main(["--project-root", str(self.root), "--key", key])
        return code, json.loads(out.getvalue())

    def test_a_key_alone_rebuilds_with_the_recorded_scope(self):
        self.run_cli("--exclude", "docs/b.md")
        self.write("docs/a.md", A_TEXT + "\n追記\n")
        code, result = self.run_key_only()
        self.assertEqual(code, 0, result)
        self.assertIsNone(result["scope_changed"])
        self.assertEqual(
            state_store.load_document_scope(self.root, KEY)["exclude"], ["docs/b.md"]
        )

    def test_a_key_alone_without_a_record_is_rejected_and_writes_nothing(self):
        before = self.state()
        code, result = self.run_key_only()
        self.assertEqual(code, 1)
        self.assertIn("記録されていない", "".join(result["errors"]))
        self.assertEqual(self.state(), before)


class FailureTest(IndexDlidTest):
    def test_a_rejected_target_is_exit_1_and_writes_nothing(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = index_dlid.main(["--project-root", str(self.root), "--key", KEY])
        self.assertEqual(code, 1)
        self.assertIn("errors", json.loads(out.getvalue()))
        self.assertFalse((self.root / ".doc-link").exists())

    def test_a_publish_failure_is_exit_3_with_stage_and_problems(self):
        with mock.patch("state_store.os.replace", side_effect=OSError("boom")):
            code, result = self.run_cli()
        self.assertEqual(code, 3)
        self.assertEqual(result["stage"], dlid_index.STAGE_PUBLISH)
        self.assertTrue(result["problems"])
        self.assertTrue(result["errors"])
        self.assertFalse(state_store.document_scope_path(self.root, KEY).exists())

    def test_rerunning_after_a_failure_converges(self):
        with mock.patch("state_store.os.replace", side_effect=OSError("boom")):
            self.run_cli()
        code, result = self.run_cli()
        self.assertEqual(code, 0)
        self.assertEqual(
            sorted(state_store.list_dlid_ids(self.root)), sorted([ID_A, ID_B])
        )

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
