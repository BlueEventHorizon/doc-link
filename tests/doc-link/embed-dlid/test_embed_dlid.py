import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SKILL_SCRIPTS_DIR = (
    PROJECT_ROOT / "plugins" / "doc-link" / "skills" / "embed-dlid" / "scripts"
)
sys.path.insert(0, str(SKILL_SCRIPTS_DIR))

import embed_dlid  # noqa: E402
import dlid  # noqa: E402
from markdown_reader import read_document  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_support import ProjectTestCase, run_json  # noqa: E402

ID_A = "DLID-0123456789ab"
ID_B = "DLID-abcdefghjkmn"
DOC = f"---\ndoc_link_id: {ID_A}\n---\n# T {ID_B}\n\nbody\n"


def counts(document_ids, section_ids, replaced=0):
    """付与する（書き込んだ）[DLID]の件数。明細は返さない（要件 D-040）。"""
    return {
        "document_ids": document_ids,
        "section_ids": section_ids,
        "replaced": replaced,
    }


class EntryTestBase(ProjectTestCase):
    def read(self, path):
        return (self.root / path).read_bytes().decode("utf-8")

    def run_main(self, *args):
        """入口 script を同じプロセスで実行し、（終了コード、標準出力の JSON）を返す。"""
        return run_json(
            embed_dlid.main, [args[0], "--project-root", str(self.root), *args[1:]]
        )


class PlanCommandTest(EntryTestBase):
    def test_plan_without_duplicates_is_confirmed_and_writes_nothing(self):
        self.write("a.md", "# T\n\n## U\n")
        before = self.snapshot()
        code, result = self.run_main("plan", "--key", "k", "--paths", "a.md")
        self.assertEqual(code, 0)
        self.assertEqual(result["state"], "計画確定")
        self.assertFalse(result["needs_origin"])
        self.assertEqual(result["planned_counts"], counts(1, 2))
        self.assertNotIn("items", result)
        self.assertEqual(self.snapshot(), before)

    def test_plan_with_duplicates_awaits_origin_and_shows_origin_args(self):
        self.write("orig.md", DOC)
        self.write("copy.md", DOC)
        before = self.snapshot()
        code, result = self.run_main(
            "plan", "--key", "k", "--paths", "orig.md", "copy.md"
        )
        self.assertEqual(code, 0)
        self.assertEqual(result["state"], "原本確認待ち")
        self.assertTrue(result["needs_origin"])
        by_dlid = {d["dlid"]: d for d in result["duplicates"]}
        self.assertEqual(set(by_dlid), {ID_A, ID_B})
        self.assertTrue(all(d["needs_origin"] for d in by_dlid.values()))
        self.assertEqual(
            [loc["origin_args"] for loc in by_dlid[ID_A]["locations"]],
            [[ID_A, "copy.md", "document", "-"], [ID_A, "orig.md", "document", "-"]],
        )
        self.assertEqual(
            [loc["origin_args"] for loc in by_dlid[ID_B]["locations"]],
            [[ID_B, "copy.md", "section", "4"], [ID_B, "orig.md", "section", "4"]],
        )
        self.assertEqual(self.snapshot(), before)

    def test_no_target_is_rejected_and_nothing_is_written(self):
        self.write("docs/a.md", "# T\n")
        before = self.snapshot()
        for command in ("plan", "apply"):
            for args in ((), ("--all",)):
                with self.subTest(command=command, args=args):
                    code, result = self.run_main(command, *args)
                    self.assertEqual(code, 1)
                    self.assertIn("--dirs .", "".join(result["errors"]))
        self.assertEqual(self.snapshot(), before)

    def test_a_key_alone_without_a_record_is_rejected_and_nothing_is_written(self):
        self.write("docs/a.md", "# T\n")
        before = self.snapshot()
        for command in ("plan", "apply"):
            with self.subTest(command=command):
                code, result = self.run_main(command, "--key", "k")
                self.assertEqual(code, 1)
                self.assertIn("記録されていない", "".join(result["errors"]))
        self.assertEqual(self.snapshot(), before)

    def test_a_key_alone_applies_to_the_recorded_scope(self):
        self.write("docs/a.md", "# T\n")
        self.write("docs/old/b.md", "# U\n")
        code, result = self.run_main(
            "apply", "--key", "k", "--dirs", "docs", "--exclude", "docs/old"
        )
        self.assertEqual(code, 0, result)
        self.write("docs/c.md", "# V\n")
        code, result = self.run_main("apply", "--key", "k")
        self.assertEqual(code, 0, result)
        self.assertIsNone(result["scope_changed"])
        self.assertIn("doc_link_id", self.read("docs/c.md"))
        self.assertNotIn("doc_link_id", self.read("docs/old/b.md"))

    def test_directory_dot_skips_the_fixed_excluded_directories(self):
        self.write("docs/a.md", "# T\n")
        self.write(".temp/x/ignored.md", "# I\n")
        code, result = self.run_main("plan", "--key", "k", "--dirs", ".")
        self.assertEqual(code, 0)
        # .temp 配下は対象に入らないので、docs/a.md の 1 文書・1 見出しだけを数える
        self.assertEqual(result["planned_counts"], counts(1, 1))

    def test_missing_target_is_reported_and_processing_continues(self):
        self.write("a.md", "# T\n")
        code, result = self.run_main("plan", "--key", "k", "--paths", "a.md", "nope.md")
        self.assertEqual(code, 0)
        self.assertEqual(result["problems"], [{"path": "nope.md", "reason": "missing"}])
        self.assertEqual(result["planned_counts"], counts(1, 1))


class MalformedInputTest(EntryTestBase):
    """Issue #64: 不正な入力は、終了コード 1 と `errors` の JSON で拒否し、何も書き込まない。"""

    def assertRejected(self, args, *expected):
        before = self.snapshot()
        for command in ("plan", "apply"):
            if command == "plan" and "--origin" in args:
                continue  # --origin は apply だけが受け取る
            with self.subTest(command=command, args=args):
                code, result = self.run_main(command, *args)
                self.assertEqual(code, 1, result)
                for text in expected:
                    self.assertIn(text, "".join(result["errors"]))
        self.assertEqual(self.snapshot(), before)

    def test_an_origin_line_that_is_not_a_positive_ascii_integer_is_rejected(self):
        self.write("a.md", "# A\n")
        for line in ("²", "٣", "１", "0", "-1", "1.5", "", "9" * 5000):
            self.assertRejected(
                (
                    "--key",
                    "k",
                    "--paths",
                    "a.md",
                    "--origin",
                    "dl-000001",
                    "a.md",
                    "section",
                    line,
                ),
                "LINE",
            )

    def test_an_origin_line_of_ascii_digits_is_still_accepted_as_an_argument(self):
        self.write("a.md", "# A\n")
        code, result = self.run_main(
            "apply", "--key", "k", "--paths", "a.md",
            "--origin", "dl-000001", "a.md", "section", "1",
        )  # fmt: skip
        # 重複が無いので、原本の指定が当たらないことを報告する。引数の形は受理されている
        self.assertEqual(code, 1, result)
        self.assertIn("重複していない", "".join(result["errors"]))

    def test_a_paths_file_that_is_not_utf8_is_rejected(self):
        self.write("a.md", "# A\n")
        (self.root / "bad.json").write_bytes(b'["\xff"]')
        self.assertRejected(
            ("--key", "k", "--paths-file", str(self.root / "bad.json")), "--paths-file"
        )


class RejectedArgumentsTest(EntryTestBase):
    def test_conflicting_target_arguments_are_rejected_with_exit_1(self):
        self.write("a.md", "# T\n")
        before = self.snapshot()
        for args, reason in (
            (("--paths", "a.md"), "--key が必要"),
            (("--key", "all", "--paths", "a.md"), "予約語"),
            (("--key", "k"), "記録されていない"),
            (("--key", "k", "--all", "--paths", "a.md"), "廃止した"),
        ):
            for command in ("plan", "apply"):
                with self.subTest(command=command, args=args):
                    code, result = self.run_main(command, *args)
                    self.assertEqual(code, 1)
                    self.assertIn(reason, "".join(result["errors"]))
        self.assertEqual(self.snapshot(), before)

    def test_unknown_argument_exits_2(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as caught:
                embed_dlid.main(["plan", "--unknown"])
        self.assertEqual(caught.exception.code, 2)

    def test_subcommand_is_required(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as caught:
                embed_dlid.main([])
        self.assertEqual(caught.exception.code, 2)

    def test_malformed_origin_exits_2(self):
        self.write("a.md", "# T\n")
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as caught:
                embed_dlid.main(
                    [
                        "apply",
                        "--project-root",
                        str(self.root),
                        "--key",
                        "k",
                        "--paths",
                        "a.md",
                        "--origin",
                        "only-one-value",
                    ]
                )
        self.assertEqual(caught.exception.code, 2)

    def test_invalid_origin_values_exit_1_and_write_nothing(self):
        self.write("orig.md", DOC)
        self.write("copy.md", DOC)
        before = self.snapshot()
        cases = (
            ([ID_A, "orig.md", "bogus", "-"], "KIND は"),
            (["not-a-dlid", "orig.md", "document", "-"], "の形式でない"),
            ([ID_A, "orig.md", "document", "3"], "document の LINE は"),
            ([ID_B, "orig.md", "section", "0"], "section の LINE は"),
            ([ID_B, "orig.md", "section", "x"], "section の LINE は"),
            ([ID_A, "elsewhere.md", "document", "-"], "どれにも当たらない原本"),
            (["DLID-zzzzzzzzzzzz", "orig.md", "document", "-"], "重複していない"),
            ([ID_B, "orig.md", "section", "5"], "どれにも当たらない原本"),
        )
        for origin, reason in cases:
            with self.subTest(origin=origin):
                code, result = self.run_main(
                    "apply",
                    "--key",
                    "k",
                    "--paths",
                    "orig.md",
                    "copy.md",
                    "--origin",
                    *origin,
                )
                self.assertEqual(code, 1)
                self.assertIn(reason, "".join(result["errors"]))
                self.assertEqual(self.snapshot(), before)

    def test_same_origin_twice_exit_1(self):
        self.write("orig.md", DOC)
        self.write("copy.md", DOC)
        code, result = self.run_main(
            "apply",
            "--key",
            "k",
            "--paths",
            "orig.md",
            "copy.md",
            "--origin",
            ID_A,
            "orig.md",
            "document",
            "-",
            "--origin",
            ID_A,
            "copy.md",
            "document",
            "-",
        )
        self.assertEqual(code, 1)
        self.assertIn("原本が複数指定された", "".join(result["errors"]))

    def test_unreadable_document_exits_1(self):
        self.write("a.md", "# T\n")
        (self.root / "bad.md").write_bytes(b"\xff\xfe\x00bad\n")
        code, result = self.run_main("apply", "--key", "k", "--paths", "a.md", "bad.md")
        self.assertEqual(code, 1)
        self.assertEqual(result["state"], "失敗")
        self.assertIn("bad.md", result["errors"][0])
        self.assertEqual(self.read("a.md"), "# T\n")


class ApplyCommandTest(EntryTestBase):
    def test_apply_writes_and_reports(self):
        self.write("a.md", "# T\n")
        code, result = self.run_main("apply", "--key", "k", "--paths", "a.md")
        self.assertEqual(code, 0)
        self.assertEqual(result["state"], "完了")
        self.assertEqual(result["written_counts"], counts(1, 1))
        self.assertNotIn("written", result)
        self.assertRegex(
            self.read("a.md"),
            r"\A---\ndoc_link_id: dl-[0-9a-z]{6}\n---\n\n# T<!-- dl-[0-9a-z]{6} -->\n\Z",
        )

    def test_apply_writes_only_the_scope_record_to_management_state(self):
        self.write("a.md", "# T\n")
        code, _ = self.run_main("apply", "--key", "k", "--paths", "a.md")
        self.assertEqual(code, 0)
        state = sorted(
            str(p.relative_to(self.root))
            for p in (self.root / ".doc-link").rglob("*")
            if p.is_file()
        )
        self.assertEqual(state, [".doc-link/scopes/k.json"])

    def test_apply_is_idempotent(self):
        self.write("a.md", "# T\n\n## U\n")
        self.run_main("apply", "--key", "k", "--paths", "a.md")
        after_first = self.snapshot()
        code, result = self.run_main("apply", "--key", "k", "--paths", "a.md")
        self.assertEqual(code, 0)
        self.assertEqual(result["written_counts"], counts(0, 0))
        self.assertEqual(self.snapshot(), after_first)

    def test_apply_with_duplicates_and_no_origin_exits_3_and_writes_nothing(self):
        self.write("orig.md", DOC)
        self.write("copy.md", DOC)
        before = self.snapshot()
        code, result = self.run_main(
            "apply", "--key", "k", "--paths", "orig.md", "copy.md"
        )
        self.assertEqual(code, embed_dlid.EXIT_AWAITING_ORIGIN)
        self.assertEqual(result["state"], "失敗")
        self.assertIn("原本", "".join(result["errors"]))
        self.assertEqual({d["dlid"] for d in result["duplicates"]}, {ID_A, ID_B})
        self.assertEqual(self.snapshot(), before)

    def test_origin_args_from_the_exit_3_output_are_enough_to_apply(self):
        # SKILL は plan を呼ばず、apply の終了コード 3 の出力だけで原本を確定して、もう一度 apply を呼ぶ
        self.write("orig.md", DOC)
        self.write("copy.md", DOC)
        target = ("--key", "k", "--paths", "orig.md", "copy.md")
        code, awaiting = self.run_main("apply", *target)
        self.assertEqual(code, embed_dlid.EXIT_AWAITING_ORIGIN)
        origin_options = []
        for duplicate in awaiting["duplicates"]:
            self.assertTrue(duplicate["needs_origin"])
            location = next(
                loc for loc in duplicate["locations"] if loc["path"] == "orig.md"
            )
            origin_options += ["--origin", *location["origin_args"]]
        code, result = self.run_main("apply", *target, *origin_options)
        self.assertEqual(code, 0, result)
        self.assertEqual(self.read("orig.md"), DOC)
        self.assertEqual(result["written_counts"], counts(1, 1, replaced=2))

    def test_apply_reports_problems_and_writes_the_rest(self):
        # plan を呼ばなくても、存在しない指定は apply の結果で届く
        self.write("a.md", "# T\n")
        code, result = self.run_main(
            "apply", "--key", "k", "--paths", "a.md", "nope.md"
        )
        self.assertEqual(code, 0, result)
        self.assertEqual(result["problems"], [{"path": "nope.md", "reason": "missing"}])
        self.assertEqual(result["written_counts"], counts(1, 1))

    def test_apply_with_origin_args_from_plan_reissues_the_copy(self):
        self.write("orig.md", DOC)
        self.write("copy.md", DOC)
        _, plan = self.run_main("plan", "--key", "k", "--paths", "orig.md", "copy.md")
        origin_options = []
        for duplicate in plan["duplicates"]:
            location = next(
                loc for loc in duplicate["locations"] if loc["path"] == "orig.md"
            )
            origin_options += ["--origin", *location["origin_args"]]
        code, result = self.run_main(
            "apply", "--key", "k", "--paths", "orig.md", "copy.md", *origin_options
        )
        self.assertEqual(code, 0, result)
        self.assertEqual(self.read("orig.md"), DOC)
        self.assertEqual(result["written_counts"], counts(1, 1, replaced=2))
        copy = self.read("copy.md")
        self.assertNotIn(ID_A, copy)
        self.assertNotIn(ID_B, copy)
        self.assertEqual(len(re.findall(r"dl-[0-9a-z]{6}", copy)), 2)

    @unittest.skipIf(
        hasattr(os, "geteuid") and os.geteuid() == 0, "root は読み取り専用を迂回する"
    )
    def test_partial_failure_exits_4_and_keeps_issued_dlids(self):
        self.write("a.md", "# A\n")
        self.write("b.md", "# B\n")
        (self.root / "a.md").chmod(0o444)
        code, result = self.run_main("apply", "--key", "k", "--paths", "a.md", "b.md")
        self.assertEqual(code, embed_dlid.EXIT_NOT_WRITTEN)
        self.assertEqual(result["state"], "失敗")
        self.assertEqual([f["path"] for f in result["failed"]], ["a.md"])
        self.assertEqual(
            set(result["failed"][0]), {"path", "location", "cause", "reverted"}
        )
        self.assertEqual(result["written_counts"], counts(1, 1))
        self.assertTrue(result["errors"][0].startswith("a.md: "))
        self.assertEqual(self.read("a.md"), "# A\n")
        self.assertTrue(self.read("b.md").startswith("---\ndoc_link_id: dl-"))

        # 再実行は、書き込み済みの[DLID]を既存の[DLID]として照合し直し、残りの文書だけを処理する
        (self.root / "a.md").chmod(0o644)
        code, result = self.run_main("apply", "--key", "k", "--paths", "a.md", "b.md")
        self.assertEqual(code, 0)
        self.assertEqual(result["written_counts"], counts(1, 1))

    def test_unclosed_frontmatter_exits_4(self):
        self.write("a.md", "---\ntitle: x\n# T\n")
        code, result = self.run_main("apply", "--key", "k", "--paths", "a.md")
        self.assertEqual(code, embed_dlid.EXIT_NOT_WRITTEN)
        self.assertEqual(result["written_counts"], counts(0, 0))
        self.assertEqual(result["failed"][0]["location"], "frontmatter")
        self.assertEqual(self.read("a.md"), "---\ntitle: x\n# T\n")


@unittest.skipUnless(shutil.which("uv"), "uv が使えない環境では実行しない")
class EntryScriptWithUvTest(EntryTestBase):
    SCRIPT = SKILL_SCRIPTS_DIR / "embed_dlid.py"

    def uv_run(self, *args):
        return subprocess.run(
            [
                "uv",
                "run",
                "--locked",
                str(self.SCRIPT),
                *args,
            ],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_plan_exits_0_with_json(self):
        self.write("a.md", "# T\n")
        completed = self.uv_run(
            "plan", "--project-root", str(self.root), "--key", "k", "--paths", "a.md"
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(json.loads(completed.stdout)["state"], "計画確定")

    def test_apply_exits_0_and_writes(self):
        self.write("a.md", "# T\n")
        completed = self.uv_run(
            "apply", "--project-root", str(self.root), "--key", "k", "--paths", "a.md"
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(json.loads(completed.stdout)["state"], "完了")
        self.assertTrue(self.read("a.md").startswith("---\ndoc_link_id: dl-"))

    def test_apply_exits_3_when_origin_is_needed(self):
        self.write("orig.md", DOC)
        self.write("copy.md", DOC)
        completed = self.uv_run(
            "apply",
            "--project-root",
            str(self.root),
            "--key",
            "k",
            "--paths",
            "orig.md",
            "copy.md",
        )
        self.assertEqual(completed.returncode, 3, completed.stderr)
        self.assertIn("errors", json.loads(completed.stdout))
        self.assertEqual(self.read("copy.md"), DOC)

    def test_rejected_target_exits_1(self):
        completed = self.uv_run(
            "plan", "--project-root", str(self.root), "--paths", "a.md"
        )
        self.assertEqual(completed.returncode, 1)
        self.assertIn("--key が必要", "".join(json.loads(completed.stdout)["errors"]))

    def test_invalid_argument_exits_2(self):
        completed = self.uv_run("plan", "--unknown")
        self.assertEqual(completed.returncode, 2)


class AnchorAndLinkTest(EntryTestBase):
    """リンクは書き換えず、調べず、警告しない（REQ-008「DLID の発行」）。

    付与と、直前に空白の無いコメントの再発行は、アンカーを保つ。旧形式（平文）と、直前に空白のある
    コメントの再発行は、アンカーを変える。
    """

    LEGACY_ANCHOR = f"example-{ID_B.lower()}"
    ORIGIN = ("--origin", ID_B, "orig.md", "section", "4")

    def anchors(self, path):
        return [heading.anchor for heading in read_document(self.read(path)).headings]

    def apply(self, *args):
        return self.run_main("apply", "--key", "k", "--paths", "a.md", *args)

    def write_duplicate_section(self, section_id, body=""):
        self.write(
            "a.md", f"---\ndoc_link_id: dl-aaaaaa\n---\n# Example{section_id}\n{body}"
        )
        self.write("orig.md", f"---\ndoc_link_id: {ID_A}\n---\n# Example{section_id}\n")

    def test_new_ids_keep_the_anchors_and_the_link_lines(self):
        self_link = "\n[self](#example)\n"
        self.write("a.md", f"# A\n\n## Example\n{self_link}")
        code, result = self.apply()
        self.assertEqual(code, 0, result)
        self.assertEqual(result["written_counts"], counts(1, 2))
        self.assertEqual(self.anchors("a.md"), ["a", "example"])
        self.assertTrue(self.read("a.md").endswith(self_link))
        self.assertEqual(result["warnings"], [])

    def test_a_legacy_reissue_that_changes_the_anchor_does_not_warn_about_links(self):
        self_link = f"\n[self](#{self.LEGACY_ANCHOR})\n"
        other_links = (
            "---\ndoc_link_id: dl-bbbbbb\n---\n"
            f"[x](a.md#{self.LEGACY_ANCHOR}) and [y][r]\n\n"
            f"[r]: a.md#{self.LEGACY_ANCHOR}\n"
        )
        self.write_duplicate_section(f" {ID_B}", self_link)
        self.write("b.md", other_links)
        self.assertEqual(self.anchors("a.md"), [self.LEGACY_ANCHOR])
        code, result = self.apply("orig.md", "b.md", *self.ORIGIN)
        self.assertEqual(code, 0, result)
        self.assertEqual(result["written_counts"], counts(0, 1, replaced=1))
        self.assertEqual(self.anchors("a.md"), ["example"])
        self.assertEqual(result["warnings"], [])
        # リンクは、変わる前のアンカーを指したまま残る
        self.assertTrue(self.read("a.md").endswith(self_link))
        self.assertEqual(self.read("b.md"), other_links)

    def test_the_other_documents_are_not_written(self):
        self.write("a.md", "# A\n\n## Example\n")
        self.write("b.md", "# B\n\n[x](a.md#example)\n")
        other = self.read("b.md")
        code, result = self.apply()
        self.assertEqual(code, 0, result)
        self.assertEqual(result["written_counts"], counts(1, 2))
        self.assertEqual(self.read("b.md"), other)

    def test_reissuing_a_comment_id_after_a_space_changes_the_anchor_without_a_warning(
        self,
    ):
        self_link = "\n[self](#example-)\n"
        self.write_duplicate_section(f" <!-- {ID_B} -->", self_link)
        self.assertEqual(self.anchors("a.md"), ["example-"])
        code, result = self.apply("orig.md", *self.ORIGIN)
        self.assertEqual(code, 0, result)
        self.assertEqual(result["written_counts"], counts(0, 1, replaced=1))
        self.assertEqual(self.anchors("a.md"), ["example"])
        self.assertEqual(result["warnings"], [])
        self.assertTrue(self.read("a.md").endswith(self_link))

    def test_reissuing_a_comment_id_without_a_space_keeps_the_anchor(self):
        self.write_duplicate_section(f"<!-- {ID_B} -->")
        self.assertEqual(self.anchors("a.md"), ["example"])
        code, result = self.apply("orig.md", *self.ORIGIN)
        self.assertEqual(code, 0, result)
        self.assertEqual(result["written_counts"], counts(0, 1, replaced=1))
        self.assertEqual(self.anchors("a.md"), ["example"])


class IssuanceFormatTest(EntryTestBase):
    """発行する形式は設定ファイルが決め（既定は短縮形式）、照合は、
    プロジェクトルートの下の Markdown で行う（D-076・D-077）。"""

    SHORT = re.compile(r"dl-[0-9a-z]{6}")

    def config(self, text):
        self.write(".doc-link/config.json", text)

    def test_default_issues_the_short_format(self):
        self.write("a.md", "# T\n")
        code, _ = self.run_main("apply", "--key", "k", "--paths", "a.md")
        self.assertEqual(code, 0)
        self.assertRegex(
            self.read("a.md"),
            r"\A---\ndoc_link_id: dl-[0-9a-z]{6}\n---\n\n# T<!-- dl-[0-9a-z]{6} -->\n\Z",
        )

    def test_long_format_setting_issues_the_long_format(self):
        self.config('{"dlid_format": "long"}')
        self.write("a.md", "# T\n")
        code, _ = self.run_main("apply", "--key", "k", "--paths", "a.md")
        self.assertEqual(code, 0)
        self.assertRegex(
            self.read("a.md"),
            r"\A---\ndoc_link_id: DLID-[0-9a-z]{12}\n---\n\n# T<!-- DLID-[0-9a-z]{12} -->\n\Z",
        )

    def test_existing_dlids_are_kept_when_formats_are_mixed(self):
        self.write("a.md", f"---\ndoc_link_id: {ID_A}\n---\n# T\n\n## U\n")
        code, result = self.run_main("apply", "--key", "k", "--paths", "a.md")
        self.assertEqual(code, 0)
        self.assertEqual(result["written_counts"], counts(0, 2))
        text = self.read("a.md")
        self.assertTrue(text.startswith(f"---\ndoc_link_id: {ID_A}\n---\n"))
        self.assertEqual(len(self.SHORT.findall(text)), 2)

    def test_plan_reports_counts_only_and_does_not_write(self):
        self.write("a.md", "# T\n")
        before = self.snapshot()
        code, result = self.run_main("plan", "--key", "k", "--paths", "a.md")
        self.assertEqual(code, 0)
        self.assertEqual(result["planned_counts"], counts(1, 1))
        self.assertEqual(self.snapshot(), before)

    def test_an_unacceptable_config_stops_before_writing(self):
        self.config('{"dlid_format": "d~"}')
        self.write("a.md", "# T\n")
        before = self.snapshot()
        code, result = self.run_main("apply", "--key", "k", "--paths", "a.md")
        self.assertEqual(code, 1)
        self.assertIn("dlid_format", result["errors"][0])
        self.assertEqual(self.snapshot(), before)

    def test_a_candidate_equal_to_an_id_in_another_target_is_redrawn(self):
        self.write("a.md", "# T\n")
        self.write("other.md", f"---\ndoc_link_id: {ID_A}\n---\n")
        with mock.patch.object(
            embed_dlid, "issue_dlid", side_effect=[ID_A, ID_B, "DLID-zzzzzzzzzzzy"]
        ):
            code, _ = self.run_main(
                "apply", "--key", "k", "--paths", "a.md", "other.md"
            )
        self.assertEqual(code, 0)
        self.assertIn(ID_B, self.read("a.md"))
        self.assertNotIn(ID_A, self.read("a.md"))
        self.assertIn(ID_A, self.read("other.md"))

    def test_a_document_outside_the_target_is_collated_and_not_written(self):
        self.write("a.md", "# T\n")
        other = f"---\ndoc_link_id: {ID_A}\n---\n# O\n"
        self.write("other.md", other)
        self.root.joinpath("bad.md").write_bytes(b"\xff\xfe\x00")
        with mock.patch.object(
            embed_dlid, "issue_dlid", side_effect=[ID_A, ID_B, "DLID-zzzzzzzzzzzy"]
        ):
            code, result = self.run_main("apply", "--key", "k", "--paths", "a.md")
        self.assertEqual(code, 0, result)
        self.assertNotIn(ID_A, self.read("a.md"))
        self.assertIn(ID_B, self.read("a.md"))
        self.assertEqual(self.read("other.md"), other)
        (warning,) = result["warnings"]
        self.assertTrue(warning.startswith("bad.md:"), warning)
        self.assertEqual(self.root.joinpath("bad.md").read_bytes(), b"\xff\xfe\x00")

    def test_failing_to_issue_writes_nothing(self):
        self.write("a.md", "# T\n")
        self.write("other.md", f"---\ndoc_link_id: {ID_A}\n---\n# O\n")
        before = self.snapshot()
        with mock.patch.object(embed_dlid, "issue_dlid", return_value=ID_A):
            code, result = self.run_main(
                "apply", "--key", "k", "--paths", "a.md", "other.md"
            )
        self.assertEqual(code, 1)
        # 文書に結びつかない失敗なので、文は理由だけで始まる
        self.assertIn("100", result["errors"][0])
        self.assertNotIn("None", result["errors"][0])
        self.assertEqual(self.snapshot(), before)


class ScopeRecordTest(EntryTestBase):
    """成功した `apply` が[文書スコープ]を記録する（AC-060）。"""

    RECORD = ".doc-link/scopes/k.json"

    def test_apply_records_the_key_and_the_target_spec(self):
        self.write("docs/a.md", "# T\n")
        code, result = self.run_main(
            "apply", "--key", "k", "--dirs", "docs", "--exclude", "docs/old"
        )
        self.assertEqual(code, 0, result)
        self.assertEqual(
            json.loads(self.read(self.RECORD)),
            {"key": "k", "paths": [], "dirs": ["docs"], "exclude": ["docs/old"]},
        )

    def test_a_first_record_and_the_same_content_do_not_report_a_scope_change(self):
        self.write("docs/a.md", "# T\n")
        _, first = self.run_main("apply", "--key", "k", "--dirs", "docs")
        _, again = self.run_main("apply", "--key", "k", "--dirs", "docs")
        self.assertIsNone(first["scope_changed"])
        self.assertIsNone(again["scope_changed"])

    def test_apply_with_another_spec_reports_the_scope_change_to_the_user(self):
        self.write("docs/a.md", "# T\n")
        self.run_main("apply", "--key", "k", "--dirs", "docs")
        code, result = self.run_main(
            "apply", "--key", "k", "--dirs", "docs", "--exclude", "docs/old"
        )
        self.assertEqual(code, 0, result)
        self.assertEqual(result["scope_changed"]["before"]["exclude"], [])
        self.assertEqual(result["scope_changed"]["after"]["exclude"], ["docs/old"])
        self.assertTrue(any("文書スコープ" in w for w in result["warnings"]))

    def test_plan_does_not_record(self):
        self.write("a.md", "# T\n")
        code, result = self.run_main("plan", "--key", "k", "--paths", "a.md")
        self.assertEqual((code, result["planned_counts"]), (0, counts(1, 1)))
        self.assertFalse((self.root / ".doc-link").exists())

    def test_the_same_content_is_not_rewritten(self):
        self.write("a.md", "# T\n")
        self.run_main("apply", "--key", "k", "--paths", "a.md")
        record = self.root / self.RECORD
        os.utime(record, ns=(1_000_000_000, 1_000_000_000))
        code, _ = self.run_main("apply", "--key", "k", "--paths", "a.md")
        self.assertEqual(code, 0)
        self.assertEqual(record.stat().st_mtime_ns, 1_000_000_000)

    def test_a_run_that_awaits_an_origin_does_not_record(self):
        self.write("orig.md", DOC)
        self.write("copy.md", DOC)
        code, _ = self.run_main("apply", "--key", "k", "--paths", "orig.md", "copy.md")
        self.assertEqual(code, 3)
        self.assertFalse((self.root / ".doc-link").exists())

    def test_a_failure_to_record_is_a_warning_and_the_run_still_completes(self):
        self.write("a.md", "# T\n")
        failure = embed_dlid.scope_registry.state_store.StateStoreError(
            "write", "書けない"
        )
        with mock.patch.object(
            embed_dlid.scope_registry.state_store,
            "save_document_scope",
            side_effect=failure,
        ):
            code, result = self.run_main("apply", "--key", "k", "--paths", "a.md")
        self.assertEqual(code, 0, result)
        self.assertEqual(result["state"], "完了")
        self.assertTrue(any("書けない" in w for w in result["warnings"]))
        self.assertIn("dl-", self.read("a.md"))


class CollationTest(EntryTestBase):
    """照合する文書は、[文書スコープ]の記録と対象の指定に依らず、書き込まない（REQ-008「DLID の発行」）。"""

    def setUp(self):
        super().setUp()
        self.write("specs/a.md", "# T\n")

    def record_rules(self):
        self.write("rules/r.md", f"---\ndoc_link_id: {ID_A}\n---\n# R\n")
        code, result = self.run_main("apply", "--key", "rules", "--dirs", "rules")
        self.assertEqual(code, 0, result)

    def run_specs(self, command="apply", *args):
        """`ID_A` を最初の候補として、`specs` に付与する。"""
        with mock.patch.object(
            embed_dlid, "issue_dlid", side_effect=[ID_A, ID_B, "DLID-zzzzzzzzzzzy"]
        ):
            return self.run_main(command, "--key", "specs", "--dirs", "specs", *args)

    def assertRedrawn(self, *args):
        code, result = self.run_specs("apply", *args)
        self.assertEqual(code, 0, result)
        self.assertNotIn(ID_A, self.read("specs/a.md"))
        self.assertIn(ID_B, self.read("specs/a.md"))
        return result

    def test_a_candidate_equal_to_an_id_in_another_key_is_redrawn(self):
        self.record_rules()
        rules_before = self.read("rules/r.md")
        self.assertRedrawn()
        self.assertEqual(self.read("rules/r.md"), rules_before)

    def test_a_document_in_no_recorded_scope_is_collated(self):
        self.write("other/o.md", f"---\ndoc_link_id: {ID_A}\n---\n# O\n")
        self.assertRedrawn()

    def test_an_excluded_document_is_collated_and_not_written(self):
        excluded = f"# O {ID_A}\n"
        self.write("specs/old/o.md", excluded)
        self.assertRedrawn("--exclude", "specs/old")
        self.assertEqual(self.read("specs/old/o.md"), excluded)

    def test_the_target_of_a_link_is_collated(self):
        with tempfile.TemporaryDirectory() as outside:
            Path(outside, "x.md").write_text(f"# X {ID_A}\n", encoding="utf-8")
            (self.root / "link").symlink_to(outside)
            self.write(".doc-link/config.json", '{"symlinks": "follow"}')
            self.assertRedrawn()

    def test_plan_collates_but_writes_nothing(self):
        self.record_rules()
        before = self.snapshot()
        with mock.patch.object(
            embed_dlid, "issue_dlid", side_effect=[ID_A, ID_B, "DLID-zzzzzzzzzzzy"]
        ) as issue:
            code, _ = self.run_main("plan", "--key", "specs", "--dirs", "specs")
        self.assertEqual(code, 0)
        self.assertEqual(issue.call_count, 3)
        self.assertEqual(self.snapshot(), before)

    @unittest.skipIf(
        hasattr(os, "geteuid") and os.geteuid() == 0, "root は権限で読めなくならない"
    )
    def test_what_cannot_be_read_is_a_warning(self):
        self.write("rules/bad.md", b"\xff\xfe\x00")
        self.write("rules/locked/b.md", "# B\n")
        locked = self.root / "rules" / "locked"
        locked.chmod(0)
        self.addCleanup(locked.chmod, 0o755)
        code, result = self.run_specs()
        self.assertEqual(code, 0, result)
        self.assertEqual(
            sorted(warning.split(":")[0] for warning in result["warnings"]),
            ["rules/bad.md", "rules/locked"],
        )
        for warning in result["warnings"]:
            self.assertIn("照合から外した", warning)
        self.assertEqual(
            self.root.joinpath("rules/bad.md").read_bytes(), b"\xff\xfe\x00"
        )

    def test_a_run_that_issues_nothing_does_not_read_the_other_documents(self):
        self.write("done/a.md", f"---\ndoc_link_id: {ID_A}\n---\n# T {ID_B}\n")
        self.write("other/bad.md", b"\xff\xfe\x00")
        listing = mock.patch.object(dlid.markdown_files, "list_markdown")
        with listing as listed:
            code, result = self.run_main("apply", "--key", "k", "--dirs", "done")
        self.assertEqual(code, 0, result)
        self.assertEqual(result["written_counts"], counts(0, 0))
        self.assertEqual(result["warnings"], [])
        listed.assert_not_called()

    def test_the_list_is_made_once_even_when_an_origin_is_given(self):
        text = f"---\ndoc_link_id: {ID_A}\n---\n# T\n"
        self.write("k/orig.md", text)
        self.write("k/copy.md", text)
        real = dlid.markdown_files.list_markdown
        with mock.patch.object(
            dlid.markdown_files, "list_markdown", side_effect=real
        ) as listed:
            code, result = self.run_main(
                "apply", "--key", "k", "--dirs", "k",
                "--origin", ID_A, "k/orig.md", "document", "-",
            )  # fmt: skip
        self.assertEqual(code, 0, result)
        self.assertEqual(result["written_counts"], counts(1, 2, replaced=1))
        listed.assert_called_once()

    def test_a_target_is_embedded_even_when_a_record_is_broken(self):
        self.record_rules()
        broken = self.root / ".doc-link/scopes/rules.json"
        broken.write_text("{", encoding="utf-8")
        result = self.assertRedrawn()
        self.assertEqual(result["warnings"], [])
        self.assertEqual(broken.read_text(encoding="utf-8"), "{")

    def test_a_broken_record_of_the_same_key_is_replaced_with_a_warning(self):
        self.write("other/o.md", f"# O {ID_A}\n")
        self.write(".doc-link/scopes/specs.json", "{")
        result = self.assertRedrawn()
        self.assertTrue(any("読めなかった" in w for w in result["warnings"]))
        record = json.loads(self.read(".doc-link/scopes/specs.json"))
        self.assertEqual(record["dirs"], ["specs"])

    def test_a_key_alone_with_a_broken_record_writes_nothing(self):
        self.record_rules()
        self.write("rules/new.md", "# N\n")
        self.root.joinpath(".doc-link/scopes/rules.json").write_text("{")
        before = self.snapshot()
        for command in ("plan", "apply"):
            with self.subTest(command=command):
                code, result = self.run_main(command, "--key", "rules")
                self.assertEqual(code, 1)
                errors = "".join(result["errors"])
                self.assertIn("scopes/rules.json", errors)
                self.assertIn("index-dlid", errors)  # 記録の方法を案内する
        self.assertEqual(self.snapshot(), before)

    def test_links_in_a_recorded_scope_are_neither_warned_about_nor_rewritten(self):
        anchor = f"example-{ID_B.lower()}"
        self.write("rules/r.md", f"[y](../docs/a.md#{anchor})\n")
        self.write("docs/a.md", f"---\ndoc_link_id: dl-aaaaaa\n---\n# Example {ID_B}\n")
        self.write("orig.md", f"---\ndoc_link_id: {ID_A}\n---\n# Example {ID_B}\n")
        code, result = self.run_main("apply", "--key", "rules", "--dirs", "rules")
        self.assertEqual(code, 0, result)
        rules_before = self.read("rules/r.md")
        code, result = self.run_main(
            "apply",
            "--key",
            "docs",
            "--paths",
            "docs/a.md",
            "orig.md",
            "--origin",
            ID_B,
            "orig.md",
            "section",
            "4",
        )
        self.assertEqual(code, 0, result)
        self.assertEqual(result["written_counts"], counts(0, 1, replaced=1))
        self.assertEqual(result["warnings"], [])
        self.assertEqual(self.read("rules/r.md"), rules_before)


class SymlinkScopeTest(EntryTestBase):
    """設定 `symlinks` が `skip`（既定）ならリンクへ書かず、`follow` ならリンクの実体へ書く。"""

    def setUp(self):
        super().setUp()
        self.write("real/a.md", "# T\n")
        (self.root / "link").symlink_to(self.root / "real", target_is_directory=True)
        (self.root / "file_link.md").symlink_to(self.root / "real" / "a.md")

    def follow(self):
        self.write(".doc-link/config.json", '{"symlinks": "follow"}')

    def test_links_are_neither_read_nor_written_by_default(self):
        before = self.snapshot()
        code, result = self.run_main("apply", "--key", "k", "--dirs", ".")
        self.assertEqual(code, 0)
        self.assertEqual(result["problems"], [])
        self.assertTrue((self.root / "link").is_symlink())
        self.assertTrue((self.root / "file_link.md").is_symlink())
        # 書かれたのは実体の real/a.md だけ（リンク経由では 2 回書かれず、通常ファイルへの置き換えも無い）
        self.assertEqual(self.read("real/a.md").count("doc_link_id"), 1)
        self.assertNotEqual(self.snapshot(), before)

    def test_a_directly_named_link_is_reported_and_left_untouched(self):
        code, result = self.run_main("apply", "--key", "k", "--paths", "file_link.md")
        self.assertEqual(code, 0)
        self.assertEqual(
            result["problems"], [{"path": "file_link.md", "reason": "symlink_skipped"}]
        )
        self.assertEqual(self.read("real/a.md"), "# T\n")
        self.assertTrue((self.root / "file_link.md").is_symlink())

    def test_following_writes_to_the_real_file_and_keeps_the_link(self):
        self.follow()
        code, _ = self.run_main("apply", "--key", "k", "--paths", "file_link.md")
        self.assertEqual(code, 0)
        self.assertTrue((self.root / "file_link.md").is_symlink())
        self.assertIn("doc_link_id", self.read("real/a.md"))

    def test_following_does_not_write_a_document_whose_real_path_is_excluded(self):
        self.follow()
        before = self.read("real/a.md")
        code, result = self.run_main(
            "apply", "--key", "k", "--paths", "file_link.md", "--exclude", "real"
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            result["problems"], [{"path": "file_link.md", "reason": "excluded"}]
        )
        self.assertEqual(self.read("real/a.md"), before)

    def test_an_unacceptable_setting_fails_before_any_document_is_touched(self):
        for text in ('{"symlinks": "maybe"}', "{broken"):
            self.write(".doc-link/config.json", text)
            before = self.snapshot()
            for command in ("plan", "apply"):
                with self.subTest(text=text, command=command):
                    code, result = self.run_main(command, "--key", "k", "--dirs", ".")
                    self.assertEqual(code, 1)
                    self.assertIn("config.json", "".join(result["errors"]))
                    self.assertEqual(set(result), {"errors", "state"})
            self.assertEqual(self.snapshot(), before)


if __name__ == "__main__":
    unittest.main()
