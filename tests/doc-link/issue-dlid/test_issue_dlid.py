"""`issue_dlid`（書き込まない[DLID]の発行の入口 script）のテスト。FR-030・AC-057・AC-060。"""

import contextlib
import io
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SKILL_SCRIPTS_DIR = (
    PROJECT_ROOT / "plugins" / "doc-link" / "skills" / "issue-dlid" / "scripts"
)
sys.path.insert(0, str(SKILL_SCRIPTS_DIR))
sys.path.insert(0, str(PROJECT_ROOT / "plugins" / "doc-link" / "scripts"))

import embed_plan  # noqa: E402
import issue_dlid as entry  # noqa: E402
import scope_registry  # noqa: E402
import state_store  # noqa: E402
import target_spec  # noqa: E402
from dlid import MAX_ISSUE_ATTEMPTS  # noqa: E402
from markdown_reader import is_dlid  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_support import ProjectTestCase, run_json  # noqa: E402

SHORT = r"^dl-[0-9a-hjkmnp-tv-z]{6}$"
LONG = r"^DLID-[0-9a-hjkmnp-tv-z]{12}$"


def sequence(values):
    """`issue_dlid` の代わりに、決めた値を順に返す（形式の引数は受けて捨てる）。"""
    iterator = iter(values)
    return lambda _format: next(iterator)


class IssueTestBase(ProjectTestCase):
    def run_main(self, *args):
        """（終了コード、標準出力の JSON）を返す。"""
        if "--key" not in args:
            # 既定では、プロジェクト全体を対象として明示する
            args = (*args, "--key", "k", "--dirs", ".")
        return self.run_raw(*args)

    def record(self, key, **spec):
        """[文書スコープ]を記録する（`embed-dlid`・`index-docs` が成功したときの記録と同じ）。"""
        scope_registry.record(
            self.root,
            "test",
            target_spec.TargetSpec(
                key=key, **{name: tuple(value) for name, value in spec.items()}
            ),
        )

    def run_raw(self, *args):
        return run_json(entry.main, ["--project-root", str(self.root), *args])


class CountTest(IssueTestBase):
    def test_one_by_default(self):
        code, result = self.run_main()
        self.assertEqual(code, 0)
        self.assertEqual(len(result["dlids"]), 1)
        self.assertTrue(is_dlid(result["dlids"][0]))
        self.assertEqual(result["warnings"], [])

    def test_the_requested_number_of_distinct_values(self):
        code, result = self.run_main("--count", "50")
        self.assertEqual(code, 0)
        self.assertEqual(len(result["dlids"]), 50)
        self.assertEqual(len(set(result["dlids"])), 50)

    def test_zero_negative_and_non_integers_are_rejected_by_argparse(self):
        for value in ("0", "-1", "two", "1.5"):
            with self.subTest(value=value):
                with (
                    contextlib.redirect_stderr(io.StringIO()),
                    self.assertRaises(SystemExit) as caught,
                ):
                    entry.main(
                        ["--project-root", str(self.root), "--count", value]
                        + ["--key", "k", "--dirs", "."]
                    )
                self.assertEqual(caught.exception.code, 2)


class FormatTest(IssueTestBase):
    def test_short_without_a_setting(self):
        code, result = self.run_main("--count", "3")
        self.assertEqual(code, 0)
        self.assertEqual(result["dlid_format"], "short")
        for value in result["dlids"]:
            self.assertRegex(value, SHORT)

    def test_long_when_the_setting_says_so(self):
        self.write(".doc-link/config.json", '{"dlid_format": "long"}')
        code, result = self.run_main("--count", "3")
        self.assertEqual(code, 0)
        self.assertEqual(result["dlid_format"], "long")
        for value in result["dlids"]:
            self.assertRegex(value, LONG)

    def test_an_unacceptable_setting_fails_and_returns_no_value(self):
        self.write(".doc-link/config.json", '{"dlid_format": "medium"}')
        before = self.snapshot()
        code, result = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("dlid_format", "".join(result["errors"]))
        self.assertNotIn("dlids", result)
        self.assertEqual(self.snapshot(), before)


class NoTargetTest(IssueTestBase):
    """対象指定なしの実行。読む範囲は、記録された[文書スコープ]（AC-060）。"""

    def test_without_records_it_fails_with_guidance_and_writes_nothing(self):
        self.write("a.md", "# A dl-aaaaaa\n")
        before = self.snapshot()
        for args in ((), ("--count", "2"), ("--key", "specs")):
            with self.subTest(args=args):
                code, result = self.run_raw(*args)
                self.assertEqual(code, 1)
                message = "".join(result["errors"])
                self.assertIn("embed-dlid", message)
                self.assertIn("index-docs", message)
                self.assertNotIn("dlids", result)
        self.assertEqual(self.snapshot(), before)

    def test_all_flag_is_rejected_even_with_records(self):
        self.record("k", dirs=["."])
        before = self.snapshot()
        code, result = self.run_raw("--all")
        self.assertEqual(code, 1)
        self.assertIn("廃止した", "".join(result["errors"]))
        self.assertNotIn("dlids", result)
        self.assertEqual(self.snapshot(), before)

    def test_the_read_scope_is_every_recorded_scope(self):
        self.write("docs/specs/a.md", "# A dl-aaaaaa\n")
        self.write("docs/rules/b.md", "# B dl-bbbbbb\n")
        self.write("docs/other/c.md", "# C dl-cccccc\n")
        self.record("specs", dirs=["docs/specs"])
        self.record("rules", dirs=["docs/rules"])
        values = ["dl-aaaaaa", "dl-bbbbbb", "dl-cccccc", "dl-dddddd"]
        with mock.patch.object(entry, "issue_dlid", sequence(values)):
            code, result = self.run_raw()
        self.assertEqual(code, 0)
        # 別のキーの文書の値は引き直す。記録の無い範囲（docs/other）は読まないので、衝突にならない
        self.assertEqual(result["dlids"], ["dl-cccccc"])
        self.assertEqual(result["warnings"], [])

    def test_a_key_narrows_the_read_scope_to_that_scope(self):
        self.write("docs/specs/a.md", "# A dl-aaaaaa\n")
        self.write("docs/rules/b.md", "# B dl-bbbbbb\n")
        self.record("specs", dirs=["docs/specs"])
        self.record("rules", dirs=["docs/rules"])
        with mock.patch.object(
            entry, "issue_dlid", sequence(["dl-aaaaaa", "dl-bbbbbb"])
        ):
            code, result = self.run_raw("--key", "specs")
        self.assertEqual(code, 0)
        self.assertEqual(result["dlids"], ["dl-bbbbbb"])

    def test_a_key_without_a_record_fails_with_guidance(self):
        self.record("specs", dirs=["docs/specs"])
        before = self.snapshot()
        code, result = self.run_raw("--key", "rules")
        self.assertEqual(code, 1)
        errors = "".join(result["errors"])
        self.assertIn("'rules'", errors)
        self.assertIn("embed-dlid", errors)  # 記録の方法を案内する
        self.assertIn("index-docs", errors)
        self.assertNotIn("dlids", result)
        self.assertEqual(self.snapshot(), before)

    def test_a_corrupt_record_fails_and_returns_no_value(self):
        self.record("specs", dirs=["docs/specs"])
        state_store.document_scope_path(self.root, "specs").write_text(
            "{", encoding="utf-8"
        )
        before = self.snapshot()
        code, result = self.run_raw()
        self.assertEqual(code, 1)
        errors = "".join(result["errors"])
        self.assertIn("specs.json", errors)
        self.assertIn("embed-dlid", errors)
        self.assertIn("index-docs", errors)
        self.assertNotIn("dlids", result)
        self.assertEqual(self.snapshot(), before)

    def test_an_unreadable_document_in_the_read_scope_is_reported(self):
        self.write("docs/ok.md", "# A dl-aaaaaa\n")
        self.root.joinpath("docs/bad.md").write_bytes(b"\xff\xfe\x00")
        self.record("specs", dirs=["docs"])
        with mock.patch.object(
            entry, "issue_dlid", sequence(["dl-aaaaaa", "dl-bbbbbb"])
        ):
            code, result = self.run_raw()
        self.assertEqual(code, 0)
        self.assertEqual(result["dlids"], ["dl-bbbbbb"])
        self.assertEqual(len(result["warnings"]), 1)
        self.assertTrue(result["warnings"][0].startswith("docs/bad.md:"))

    def test_a_target_is_added_to_the_recorded_scopes(self):
        self.write("docs/specs/a.md", "# A dl-aaaaaa\n")
        self.write("work/w.md", "# W dl-wwwwww\n")
        self.record("specs", dirs=["docs/specs"])
        values = ["dl-aaaaaa", "dl-wwwwww", "dl-dddddd"]
        with mock.patch.object(entry, "issue_dlid", sequence(values)):
            code, result = self.run_raw("--key", "work", "--paths", "work/w.md")
        self.assertEqual(code, 0)
        self.assertEqual(result["dlids"], ["dl-dddddd"])

    def test_it_records_nothing(self):
        self.write("a.md", "# A\n")
        self.record("specs", dirs=["."])
        before = self.snapshot()
        for args in (
            ("--count", "3"),
            ("--count", "3", "--key", "other", "--dirs", "."),
        ):
            code, result = self.run_raw(*args)
            self.assertEqual((code, len(result["dlids"])), (0, 3))
        self.assertEqual(self.snapshot(), before)

    def test_a_target_without_a_key_is_rejected(self):
        before = self.snapshot()
        code, result = self.run_raw("--dirs", ".")
        self.assertEqual(code, 1)
        self.assertIn("--key が必要", "".join(result["errors"]))
        self.assertNotIn("dlids", result)
        self.assertEqual(self.snapshot(), before)


class CollisionTest(IssueTestBase):
    def test_values_in_the_target_documents_are_not_returned(self):
        self.write("a.md", "---\ndoc_link_id: dl-aaaaaa\n---\n# A dl-bbbbbb\n")
        self.write("other/deep/b.md", "# B dl-cccccc\n")
        values = ["dl-aaaaaa", "dl-bbbbbb", "dl-cccccc", "dl-dddddd"]
        with mock.patch.object(entry, "issue_dlid", sequence(values)):
            code, result = self.run_raw("--key", "k", "--dirs", ".")
        self.assertEqual(code, 0)
        self.assertEqual(result["dlids"], ["dl-dddddd"])

    def test_documents_outside_the_target_and_the_records_are_not_read(self):
        self.write("a.md", "---\ndoc_link_id: dl-aaaaaa\n---\n# A dl-bbbbbb\n")
        self.write("other/deep/b.md", "# B dl-cccccc\n")
        self.write("other/bad.md", "")
        self.root.joinpath("other/bad.md").write_bytes(b"\xff\xfe\x00")
        values = ["dl-aaaaaa", "dl-bbbbbb", "dl-cccccc"]
        with mock.patch.object(entry, "issue_dlid", sequence(values)):
            code, result = self.run_raw("--key", "k", "--paths", "a.md")
        self.assertEqual(code, 0)
        # 対象の外で記録も無い b.md の dl-cccccc は照合しない。読まないので bad.md の警告も無い
        self.assertEqual(result["dlids"], ["dl-cccccc"])
        self.assertEqual(result["warnings"], [])

    def test_an_excluded_document_is_not_collated(self):
        self.write("a.md", "# A dl-aaaaaa\n")
        self.write("old/b.md", "# B dl-bbbbbb\n")
        values = ["dl-aaaaaa", "dl-bbbbbb"]
        with mock.patch.object(entry, "issue_dlid", sequence(values)):
            code, result = self.run_raw("--key", "k", "--dirs", ".", "--exclude", "old")
        self.assertEqual(code, 0)
        self.assertEqual(result["dlids"], ["dl-bbbbbb"])

    def test_values_adopted_in_the_same_call_are_not_returned_again(self):
        values = ["dl-aaaaaa", "dl-aaaaaa", "dl-bbbbbb"]
        with mock.patch.object(entry, "issue_dlid", sequence(values)):
            code, result = self.run_main("--count", "2")
        self.assertEqual(code, 0)
        self.assertEqual(result["dlids"], ["dl-aaaaaa", "dl-bbbbbb"])

    def test_fixed_exclusions_are_not_collated(self):
        # 固定の除外の配下は、対象に入らないので読まない
        self.write("node_modules/x.md", "# X dl-aaaaaa\n")
        with mock.patch.object(entry, "issue_dlid", sequence(["dl-aaaaaa"])):
            code, result = self.run_main()
        self.assertEqual(code, 0)
        self.assertEqual(result["dlids"], ["dl-aaaaaa"])

    def test_a_recorded_scope_outside_the_target_is_collated_and_not_written(self):
        self.write("a.md", "# A dl-aaaaaa\n")
        self.write("docs/rules/b.md", "# B dl-bbbbbb\n")
        self.record("rules", dirs=["docs/rules"])
        before = self.snapshot()
        with mock.patch.object(
            entry, "issue_dlid", sequence(["dl-bbbbbb", "dl-cccccc"])
        ):
            code, result = self.run_raw("--key", "k", "--paths", "a.md")
        self.assertEqual(code, 0)
        self.assertEqual(result["dlids"], ["dl-cccccc"])
        self.assertEqual(self.snapshot(), before)

    def test_the_state_is_not_collated(self):
        # [確定 ToC]と管理状態には頼らない。記録にだけある[DLID]は衝突にならない
        self.write(".doc-link/toc/all.json", '{"documents": ["dl-aaaaaa"]}')
        with mock.patch.object(entry, "issue_dlid", sequence(["dl-aaaaaa"])):
            code, result = self.run_main()
        self.assertEqual(code, 0)
        self.assertEqual(result["dlids"], ["dl-aaaaaa"])

    def test_failure_after_the_attempt_limit_returns_no_value(self):
        self.write("a.md", "# A dl-aaaaaa\n")
        values = ["dl-bbbbbb"] + ["dl-aaaaaa"] * MAX_ISSUE_ATTEMPTS
        with mock.patch.object(entry, "issue_dlid", sequence(values)):
            code, result = self.run_main("--count", "2")
        self.assertEqual(code, 1)
        self.assertIn("100 回続けて発行できなかった", "".join(result["errors"]))
        self.assertNotIn("dlids", result)

    def test_an_unreadable_document_is_reported_without_stopping(self):
        self.root.joinpath("bad.md").write_bytes(b"\xff\xfe\x00")
        code, result = self.run_main()
        self.assertEqual(code, 0)
        self.assertEqual(len(result["dlids"]), 1)
        self.assertEqual(len(result["warnings"]), 1)
        self.assertTrue(result["warnings"][0].startswith("bad.md:"))

    @unittest.skipIf(
        hasattr(os, "geteuid") and os.geteuid() == 0, "root は権限で読めなくならない"
    )
    def test_an_unreadable_directory_is_reported_without_stopping(self):
        self.write("locked/a.md", "# A\n")
        locked = self.root / "locked"
        locked.chmod(0)
        self.addCleanup(locked.chmod, 0o755)
        code, result = self.run_main()
        self.assertEqual(code, 0)
        self.assertEqual(len(result["dlids"]), 1)
        self.assertEqual(len(result["warnings"]), 1)
        self.assertTrue(result["warnings"][0].startswith("locked:"))


class WritesNothingTest(IssueTestBase):
    def test_documents_state_and_setting_are_unchanged(self):
        self.write("a.md", "---\ndoc_link_id: dl-aaaaaa\n---\n# A\n\n## S\n")
        self.write(".doc-link/config.json", '{"dlid_format": "short"}')
        self.write(".doc-link/toc/all.json", "{}")
        before = self.snapshot()
        code, _ = self.run_main("--count", "5")
        self.assertEqual(code, 0)
        self.assertEqual(self.snapshot(), before)


class WrittenValuesTest(IssueTestBase):
    def test_embedding_keeps_written_values_and_fills_only_the_gaps(self):
        code, result = self.run_main("--count", "2")
        self.assertEqual(code, 0)
        doc_id, section_id = result["dlids"]
        self.write(
            "a.md",
            f"---\ndoc_link_id: {doc_id}\n---\n# A {section_id}\n\n## 付けていない見出し\n",
        )
        plan = embed_plan.build_plan(self.root, ["a.md"])
        self.assertEqual(plan.duplicates, ())
        self.assertEqual(
            [(i.kind, i.replaces) for i in plan.items], [("section", None)]
        )
        self.assertNotIn(plan.items[0].dlid, (doc_id, section_id))


if __name__ == "__main__":
    unittest.main()
