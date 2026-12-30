"""`issue_dlid`（書き込まない[DLID]の発行の入口 script）のテスト。FR-030・AC-057、REQ-008「DLID の発行」。"""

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
    PROJECT_ROOT / "plugins" / "doc-link" / "skills" / "issue-dlid" / "scripts"
)
sys.path.insert(0, str(SKILL_SCRIPTS_DIR))
sys.path.insert(0, str(PROJECT_ROOT / "plugins" / "doc-link" / "scripts"))

import embed_plan  # noqa: E402
import issue_dlid as entry  # noqa: E402
import scope_registry  # noqa: E402
import state_store  # noqa: E402
import target_spec  # noqa: E402
from dlid import MAX_ISSUE_ATTEMPTS, issue_dlid  # noqa: E402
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
        return run_json(entry.main, ["--project-root", str(self.root), *args])

    def run_with(self, values, *args):
        """`values` を順に候補として、入口 script を実行する。"""
        with mock.patch.object(entry, "issue_dlid", sequence(values)):
            return self.run_main(*args)

    def record(self, key, **spec):
        """[文書スコープ]を記録する（`embed-dlid`・`index-docs` が成功したときの記録と同じ）。"""
        scope_registry.record(
            self.root,
            "test",
            target_spec.TargetSpec(
                key=key, **{name: tuple(value) for name, value in spec.items()}
            ),
        )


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
                    entry.main(["--project-root", str(self.root), "--count", value])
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

    def test_an_unusable_symlinks_setting_fails_and_returns_no_value(self):
        self.write("a.md", "# A\n")
        for text in ('{"symlinks": "maybe"}', "{broken"):
            self.write(".doc-link/config.json", text)
            before = self.snapshot()
            for args in ((), ("--key", "k", "--dirs", ".")):
                with self.subTest(text=text, args=args):
                    code, result = self.run_main(*args)
                    self.assertEqual(code, 1)
                    self.assertEqual(set(result), {"errors"})
            self.assertEqual(self.snapshot(), before)


#: 受理される `--key` と対象の指定。どれを渡しても、結果は変わらない
ACCEPTED_ARGUMENTS = (
    (),
    ("--key", "specs"),
    ("--key", "no-such-record"),
    ("--key", "specs", "--dirs", "docs/specs"),
    ("--key", "work", "--paths", "none.md"),
    ("--key", "work", "--dirs", ".", "--exclude", "docs"),
)


class ArgumentTest(IssueTestBase):
    """`--key` と対象の指定は、書式だけを確かめ、結果に影響しない。"""

    def setUp(self):
        super().setUp()
        self.write("docs/specs/a.md", "# A dl-aaaaaa\n")
        self.write("docs/rules/b.md", "# B dl-bbbbbb\n")
        self.write("docs/other/c.md", "# C dl-cccccc\n")
        self.record("specs", dirs=["docs/specs"])
        self.record("rules", dirs=["docs/rules"], exclude=["docs/other"])

    def assertRejected(self, message, *args):
        before = self.snapshot()
        code, result = self.run_main(*args)
        self.assertEqual(code, 1)
        self.assertEqual(set(result), {"errors"})
        self.assertIn(message, "".join(result["errors"]))
        self.assertEqual(self.snapshot(), before)

    def test_the_target_does_not_change_the_result(self):
        values = ["dl-aaaaaa", "dl-bbbbbb", "dl-cccccc", "dl-dddddd"]
        expected = {"dlids": ["dl-dddddd"], "dlid_format": "short", "warnings": []}
        for args in ACCEPTED_ARGUMENTS:
            with self.subTest(args=args):
                self.assertEqual(self.run_with(values, *args), (0, expected))

    def test_the_target_is_not_expanded(self):
        with mock.patch.object(target_spec, "expand") as expand:
            code, _result = self.run_main("--key", "k", "--dirs", "none")
        self.assertEqual(code, 0)
        expand.assert_not_called()

    def test_all_flag_is_rejected_even_with_records(self):
        self.assertRejected("廃止した", "--all")

    def test_a_target_without_a_key_is_rejected(self):
        self.assertRejected("--key が必要", "--dirs", ".")

    def test_an_empty_key_and_the_reserved_key_are_rejected(self):
        for target in ((), ("--dirs", ".")):
            with self.subTest(target=target):
                self.assertRejected("--key が空", "--key", "", *target)
                self.assertRejected("予約語", "--key", "all", *target)

    def test_malformed_targets_are_rejected(self):
        self.assertRejected("--key", "--key", "k", "--exclude", "docs")
        self.assertRejected("--paths-json", "--key", "k", "--paths-json", "{")
        self.assertRejected("外に出る", "--key", "k", "--paths", "../a.md")


class ScopeRecordTest(IssueTestBase):
    """[文書スコープ]の記録が無くても、壊れていても、発行する。記録しない。"""

    VALUES = ("dl-aaaaaa", "dl-bbbbbb")

    def assertIssued(self):
        before = self.snapshot()
        for args in ACCEPTED_ARGUMENTS:
            with self.subTest(args=args):
                code, result = self.run_with(self.VALUES, *args)
                self.assertEqual((code, result["dlids"]), (0, ["dl-bbbbbb"]))
                self.assertEqual(result["warnings"], [])
        self.assertEqual(self.snapshot(), before)

    def test_without_records(self):
        self.write("a.md", "# A dl-aaaaaa\n")
        self.assertIssued()

    def test_with_a_broken_record(self):
        self.write("a.md", "# A dl-aaaaaa\n")
        self.record("specs", dirs=["docs/specs"])
        state_store.document_scope_path(self.root, "specs").write_text(
            "{", encoding="utf-8"
        )
        self.assertIssued()

    def test_the_requested_number_is_returned_without_a_usable_record(self):
        for name in ("無い", "壊れている"):
            with self.subTest(record=name):
                code, result = self.run_main("--count", "3")
                self.assertEqual((code, len(result["dlids"])), (0, 3))
            self.write(".doc-link/scopes/specs.json", "{")


class CollisionTest(IssueTestBase):
    def test_values_in_the_documents_are_not_returned(self):
        self.write("a.md", "---\ndoc_link_id: dl-aaaaaa\n---\n# A dl-bbbbbb\n")
        self.write("other/deep/b.md", "# B dl-cccccc\n")
        values = ["dl-aaaaaa", "dl-bbbbbb", "dl-cccccc", "dl-dddddd"]
        code, result = self.run_with(values)
        self.assertEqual(code, 0)
        self.assertEqual(result["dlids"], ["dl-dddddd"])

    def test_a_document_in_no_recorded_scope_is_collated(self):
        self.write("docs/a.md", "# A dl-aaaaaa\n")
        self.write("other/b.md", "# B dl-bbbbbb\n")
        self.record("k", dirs=["docs"])
        for args in ((), ("--key", "k"), ("--key", "k", "--dirs", "docs")):
            with self.subTest(args=args):
                _code, result = self.run_with(["dl-bbbbbb", "dl-cccccc"], *args)
                self.assertEqual(result["dlids"], ["dl-cccccc"])

    def test_an_excluded_document_is_collated(self):
        self.write("a.md", "# A dl-aaaaaa\n")
        self.write("old/b.md", "# B dl-bbbbbb\n")
        self.record("k", dirs=["."], exclude=["old"])
        for args in ((), ("--key", "k", "--dirs", ".", "--exclude", "old")):
            with self.subTest(args=args):
                _code, result = self.run_with(["dl-bbbbbb", "dl-cccccc"], *args)
                self.assertEqual(result["dlids"], ["dl-cccccc"])

    def test_the_target_of_a_link_is_collated(self):
        with tempfile.TemporaryDirectory() as outside:
            Path(outside, "x.md").write_text("# X dl-aaaaaa\n", encoding="utf-8")
            (self.root / "link").symlink_to(outside)
            for setting, expected in (("skip", "dl-aaaaaa"), ("follow", "dl-bbbbbb")):
                with self.subTest(setting=setting):
                    self.write(
                        ".doc-link/config.json", json.dumps({"symlinks": setting})
                    )
                    _code, result = self.run_with(["dl-aaaaaa", "dl-bbbbbb"])
                    self.assertEqual(result["dlids"], [expected])

    def test_values_adopted_in_the_same_call_are_not_returned_again(self):
        values = ["dl-aaaaaa", "dl-aaaaaa", "dl-bbbbbb"]
        code, result = self.run_with(values, "--count", "2")
        self.assertEqual(code, 0)
        self.assertEqual(result["dlids"], ["dl-aaaaaa", "dl-bbbbbb"])

    def test_fixed_exclusions_are_not_collated(self):
        self.write("node_modules/x.md", "# X dl-aaaaaa\n")
        code, result = self.run_with(["dl-aaaaaa"])
        self.assertEqual(code, 0)
        self.assertEqual(result["dlids"], ["dl-aaaaaa"])

    def test_the_state_is_not_collated(self):
        # [確定 ToC]と管理状態には頼らない。記録にだけある[DLID]は衝突にならない
        self.write(".doc-link/toc/all.json", '{"documents": ["dl-aaaaaa"]}')
        code, result = self.run_with(["dl-aaaaaa"])
        self.assertEqual(code, 0)
        self.assertEqual(result["dlids"], ["dl-aaaaaa"])

    def test_failure_after_the_attempt_limit_returns_no_value(self):
        self.write("a.md", "# A dl-aaaaaa\n")
        values = ["dl-bbbbbb"] + ["dl-aaaaaa"] * MAX_ISSUE_ATTEMPTS
        code, result = self.run_with(values, "--count", "2")
        self.assertEqual(code, 1)
        self.assertIn("100 回続けて発行できなかった", "".join(result["errors"]))
        self.assertNotIn("dlids", result)

    def test_an_unreadable_document_is_reported_without_stopping(self):
        self.root.joinpath("bad.md").write_bytes(b"\xff\xfe\x00")
        self.write("ok.md", "# A dl-aaaaaa\n")
        code, result = self.run_with(["dl-aaaaaa", "dl-bbbbbb"])
        self.assertEqual(code, 0)
        self.assertEqual(result["dlids"], ["dl-bbbbbb"])
        self.assertEqual(len(result["warnings"]), 1)
        self.assertTrue(result["warnings"][0].startswith("bad.md:"))
        self.assertIn("照合から外した", result["warnings"][0])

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
        self.assertIn("照合から外した", result["warnings"][0])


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
        plan = embed_plan.build_plan(self.root, ["a.md"], issue=issue_dlid)
        self.assertEqual(plan.duplicates, ())
        self.assertEqual(
            [(i.kind, i.replaces) for i in plan.items], [("section", None)]
        )
        self.assertNotIn(plan.items[0].dlid, (doc_id, section_id))


if __name__ == "__main__":
    unittest.main()
