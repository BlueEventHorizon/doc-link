"""`issue_dlid`（書き込まない[DLID]の発行の入口 script）のテスト。FR-030・AC-057。"""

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
from dlid import MAX_ISSUE_ATTEMPTS  # noqa: E402
from markdown_reader import is_dlid  # noqa: E402

SHORT = r"^dl-[0-9a-hjkmnp-tv-z]{6}$"
LONG = r"^DLID-[0-9a-hjkmnp-tv-z]{12}$"


def sequence(values):
    """`issue_dlid` の代わりに、決めた値を順に返す（形式の引数は受けて捨てる）。"""
    iterator = iter(values)
    return lambda _format: next(iterator)


class IssueTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))

    def run_main(self, *args):
        """（終了コード、標準出力の JSON）を返す。"""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = entry.main(["--project-root", str(self.root), *args])
        return code, json.loads(out.getvalue())

    def snapshot(self):
        return {
            str(p.relative_to(self.root)): p.read_bytes()
            for p in sorted(self.root.rglob("*"))
            if p.is_file()
        }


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
        code, result = self.run_main()
        self.assertEqual(code, 1)
        self.assertTrue(result["errors"])
        self.assertNotIn("dlids", result)


class CollisionTest(IssueTestBase):
    def test_values_in_any_markdown_under_the_root_are_not_returned(self):
        # 索引に入っていない文書、別の[ToC 識別キー]になりうるディレクトリの文書を含む
        self.write("a.md", "---\ndoc_link_id: dl-aaaaaa\n---\n# A dl-bbbbbb\n")
        self.write("other/deep/b.md", "# B dl-cccccc\n")
        values = ["dl-aaaaaa", "dl-bbbbbb", "dl-cccccc", "dl-dddddd"]
        with mock.patch.object(entry, "issue_dlid", sequence(values)):
            code, result = self.run_main()
        self.assertEqual(code, 0)
        self.assertEqual(result["dlids"], ["dl-dddddd"])

    def test_values_adopted_in_the_same_call_are_not_returned_again(self):
        values = ["dl-aaaaaa", "dl-aaaaaa", "dl-bbbbbb"]
        with mock.patch.object(entry, "issue_dlid", sequence(values)):
            code, result = self.run_main("--count", "2")
        self.assertEqual(code, 0)
        self.assertEqual(result["dlids"], ["dl-aaaaaa", "dl-bbbbbb"])

    def test_fixed_exclusions_are_not_collated(self):
        # 照合の範囲は --all と同じ走査であり、固定の除外の配下は読まない
        self.write("node_modules/x.md", "# X dl-aaaaaa\n")
        with mock.patch.object(entry, "issue_dlid", sequence(["dl-aaaaaa"])):
            code, result = self.run_main()
        self.assertEqual(code, 0)
        self.assertEqual(result["dlids"], ["dl-aaaaaa"])

    def test_the_state_is_not_collated(self):
        # [確定 ToC]と管理状態には頼らない。記録にだけある[DLID]は衝突にならない
        self.write(".doc-link/tocs/all/current.json", '{"documents": ["dl-aaaaaa"]}')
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
        self.assertTrue(result["errors"])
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
        self.write(".doc-link/tocs/all/current.json", "{}")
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
        plan = embed_plan.build_plan(self.root, ["a.md"], reserved_files=["a.md"])
        self.assertEqual(plan.duplicates, ())
        self.assertEqual(
            [(i.kind, i.replaces) for i in plan.items], [("section", None)]
        )
        self.assertNotIn(plan.items[0].dlid, (doc_id, section_id))


if __name__ == "__main__":
    unittest.main()
