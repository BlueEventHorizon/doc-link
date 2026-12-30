import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SKILL_SCRIPTS_DIR = (
    PROJECT_ROOT / "plugins" / "doc-link" / "skills" / "check-dlid" / "scripts"
)
sys.path.insert(0, str(SKILL_SCRIPTS_DIR))

import check_dlid  # noqa: E402
import dlid  # noqa: E402

sys.path.insert(0, str(PROJECT_ROOT / "plugins" / "doc-link" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_support import ProjectTestCase, run_json, with_detail  # noqa: E402
import state_fixtures  # noqa: E402
import scope_registry  # noqa: E402
import state_store  # noqa: E402
import target_spec  # noqa: E402

ID_A = "DLID-0123456789ab"
ID_B = "DLID-abcdefghjkmn"
DOC = f"---\ndoc_link_id: {ID_A}\n---\n# T {ID_B}\n\nbody\n"


class CheckTestBase(ProjectTestCase):
    def record(self, key, doc_id, path, section_ids):
        """管理状態に、文書とその[セクション ID]を記録する（`state_store` の検証を通る最小の内容）。"""
        state_fixtures.save_document(
            self.root,
            "embed-dlid",
            {
                "doc_link_id": doc_id,
                "path": path,
                "title": "t",
                "purpose": "p",
                "summary": [],
                "tasks": [],
                "keywords": [],
                "content_hash": "h",
            },
        )
        state_fixtures.save_confirmed_toc(
            self.root,
            "embed-dlid",
            {
                "toc_key": key,
                "version": 1,
                "documents": [{"doc_link_id": doc_id, "applied_hash": "h"}],
                "sections": [
                    {
                        "doc_link_id": doc_id,
                        "section_id": sid,
                        "heading": "h",
                        "position": index,
                        "content_hash": "h",
                    }
                    for index, sid in enumerate(section_ids)
                ],
                "references": [],
                "reverse_references": [],
                "last_checks": [{"doc_link_id": doc_id, "result": "unprocessed"}],
            },
        )

    def run_stdout(self, *args):
        """（終了コード、標準出力の JSON）を返す。"""
        return run_json(check_dlid.main, ["--project-root", str(self.root), *args])

    def run_main(self, *args):
        """（終了コード、標準出力の JSON に明細ファイルの全件を重ねたもの）を返す。"""
        code, stdout = self.run_stdout(*args)
        return code, with_detail(stdout)


class DetectionTest(CheckTestBase):
    def test_missing_document_and_section_ids(self):
        self.write("a.md", "# T\n\n## U\n")
        self.write("b.md", f"---\ndoc_link_id: {ID_A}\n---\n# T {ID_B}\n")
        code, result = self.run_main("--key", "k", "--paths", "a.md", "b.md")
        self.assertEqual(code, 0)
        self.assertFalse(result["clean"])
        self.assertEqual(
            result["missing_document_id"],
            [{"path": "a.md", "unclosed_frontmatter": False}],
        )
        self.assertEqual(
            result["missing_section_id"],
            [
                {"path": "a.md", "line": 1, "heading": "T"},
                {"path": "a.md", "line": 3, "heading": "U"},
            ],
        )
        self.assertEqual(result["duplicates"], [])
        self.assertEqual(
            result["counts"],
            {
                "missing_document_id": 1,
                "missing_section_id": 2,
                "duplicates": 0,
                "unclosed_frontmatter": 0,
            },
        )

    def test_unrecognized_doc_link_id_is_missing_document_id(self):
        for value in (
            "",
            "null",
            '""',
            '"   "',
            "[a, b]",
            "not-a-dlid",
            "DLID-short",
        ):
            with self.subTest(value=value):
                self.write("a.md", f"---\ndoc_link_id: {value}\n---\n# T {ID_B}\n")
                _, result = self.run_main("--key", "k", "--paths", "a.md")
                self.assertEqual(
                    [d["path"] for d in result["missing_document_id"]], ["a.md"]
                )
                self.assertEqual(result["missing_section_id"], [])
                self.assertEqual(result["duplicates"], [])

    def test_document_and_section_duplicates_carry_all_paths(self):
        self.write("orig.md", DOC)
        self.write("copy.md", DOC)
        code, result = self.run_main("--key", "k", "--paths", "orig.md", "copy.md")
        self.assertEqual(code, 0)
        by_dlid = {d["dlid"]: d for d in result["duplicates"]}
        self.assertEqual(set(by_dlid), {ID_A, ID_B})
        self.assertEqual(
            [
                (loc["path"], loc["kind"], loc["line"])
                for loc in by_dlid[ID_A]["locations"]
            ],
            [("copy.md", "document", None), ("orig.md", "document", None)],
        )
        self.assertEqual(
            [
                (loc["path"], loc["kind"], loc["line"], loc["heading"])
                for loc in by_dlid[ID_B]["locations"]
            ],
            [
                ("copy.md", "section", 4, f"T {ID_B}"),
                ("orig.md", "section", 4, f"T {ID_B}"),
            ],
        )
        self.assertEqual(result["counts"]["duplicates"], 2)
        self.assertEqual(result["missing_document_id"], [])

    def test_section_duplicate_within_the_same_document(self):
        self.write(
            "a.md", f"---\ndoc_link_id: {ID_A}\n---\n# T {ID_B}\n\n## U {ID_B}\n"
        )
        _, result = self.run_main("--key", "k", "--paths", "a.md")
        self.assertEqual(len(result["duplicates"]), 1)
        locations = result["duplicates"][0]["locations"]
        self.assertEqual(
            [(l["path"], l["line"]) for l in locations], [("a.md", 4), ("a.md", 6)]
        )

    def test_candidates_come_from_the_recorded_paths(self):
        self.write("orig.md", DOC)
        self.write("copy.md", DOC)
        self.record("k", ID_A, "orig.md", [ID_B])
        _, result = self.run_main("--key", "k", "--paths", "orig.md", "copy.md")
        by_dlid = {d["dlid"]: d for d in result["duplicates"]}
        for duplicate in by_dlid.values():
            self.assertEqual(duplicate["recorded_paths"], ["orig.md"])
            self.assertEqual([c["path"] for c in duplicate["candidates"]], ["orig.md"])
        self.assertEqual(len(by_dlid[ID_A]["locations"]), 2)

    def test_unclosed_frontmatter_is_noted(self):
        self.write("a.md", "---\ntitle: x\n# T\n")
        _, result = self.run_main("--key", "k", "--paths", "a.md")
        self.assertEqual(
            result["missing_document_id"],
            [{"path": "a.md", "unclosed_frontmatter": True}],
        )
        self.assertTrue(
            any("frontmatter" in line for line in result["guidance"]), result
        )

    def test_clean_result_exits_0(self):
        self.write("a.md", DOC)
        code, result = self.run_main("--key", "k", "--paths", "a.md")
        self.assertEqual(code, 0)
        self.assertTrue(result["clean"])
        self.assertEqual(result["missing_document_id"], [])
        self.assertEqual(result["missing_section_id"], [])
        self.assertEqual(result["duplicates"], [])
        self.assertEqual(result["guidance"], [])

    def test_findings_still_exit_0(self):
        self.write("a.md", "# T\n")
        code, result = self.run_main("--key", "k", "--paths", "a.md")
        self.assertEqual(code, 0)
        self.assertFalse(result["clean"])
        self.assertEqual(result["guidance"], [check_dlid.GUIDANCE_DETAIL])

    def test_missing_target_is_reported_and_processing_continues(self):
        self.write("a.md", "# T\n")
        code, result = self.run_main("--key", "k", "--paths", "a.md", "nope.md")
        self.assertEqual(code, 0)
        self.assertEqual(result["problems"], [{"path": "nope.md", "reason": "missing"}])
        self.assertEqual([d["path"] for d in result["missing_document_id"]], ["a.md"])

    def test_a_target_that_does_not_exist_does_not_make_the_result_not_clean(self):
        self.write("a.md", DOC)
        code, result = self.run_main("--key", "k", "--paths", "a.md", "nope.md")
        self.assertEqual(code, 0)
        self.assertEqual(result["missing_document_id"], [])
        self.assertEqual(result["problems"], [{"path": "nope.md", "reason": "missing"}])
        self.assertTrue(result["clean"])
        self.assertEqual(result["guidance"], [])

    def test_a_directory_not_made_yet_does_not_make_the_result_not_clean(self):
        self.write("docs/a.md", DOC)
        code, result = self.run_main(
            "--key", "k", "--dirs", "docs", "later", "docs/**/plan"
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            sorted((p["path"], p["reason"]) for p in result["problems"]),
            [("docs/**/plan", "no_match"), ("later", "missing")],
        )
        self.assertTrue(result["clean"])

    def test_an_existing_target_with_findings_is_still_not_clean_when_another_is_missing(
        self,
    ):
        self.write("a.md", "# T\n")
        code, result = self.run_main("--key", "k", "--paths", "a.md", "nope.md")
        self.assertEqual(code, 0)
        self.assertFalse(result["clean"])
        self.assertEqual([d["path"] for d in result["missing_document_id"]], ["a.md"])

    def test_a_file_that_is_not_markdown_makes_the_result_not_clean(self):
        self.write("a.md", DOC)
        self.write("b.txt", "x\n")
        code, result = self.run_main("--key", "k", "--paths", "a.md", "b.txt")
        self.assertEqual(code, 0)
        self.assertEqual(
            result["problems"], [{"path": "b.txt", "reason": "not_markdown"}]
        )
        self.assertFalse(result["clean"])

    def test_directory_with_a_fixed_excluded_name_is_reported_and_not_clean(self):
        self.write("docs/build/x.md", DOC)
        code, result = self.run_main("--key", "k", "--dirs", "docs/build")
        self.assertEqual(code, 0)
        self.assertEqual(
            result["problems"], [{"path": "docs/build", "reason": "fixed_excluded"}]
        )
        self.assertFalse(result["clean"])

    def test_unreadable_directory_makes_the_result_not_clean(self):
        self.write("docs/ok.md", DOC)
        self.write("docs/sub/x.md", DOC)
        sub = self.root / "docs" / "sub"
        sub.chmod(0)
        self.addCleanup(sub.chmod, 0o755)
        if os.access(sub, os.R_OK):
            self.skipTest("権限を制限できない環境（root など）")
        code, result = self.run_main("--key", "k", "--dirs", "docs")
        self.assertEqual(code, 0)
        self.assertEqual(
            result["problems"], [{"path": "docs/sub", "reason": "unreadable"}]
        )
        self.assertFalse(result["clean"])

    def test_the_users_own_exclusion_does_not_make_the_result_not_clean(self):
        self.write("docs/a.md", DOC)
        self.write("docs/b.md", "# B\n")
        code, result = self.run_main(
            "--key", "k", "--paths", "docs/a.md", "docs/b.md", "--exclude", "docs/b.md"
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            result["problems"], [{"path": "docs/b.md", "reason": "excluded"}]
        )
        self.assertTrue(result["clean"])

    def test_the_removed_all_is_rejected(self):
        self.write("docs/a.md", "# T\n")
        before = self.saved_files()
        code, result = self.run_main("--all")
        self.assertEqual(code, 1)
        self.assertIn("廃止した", "".join(result["errors"]))
        self.assertIn("--dirs .", "".join(result["errors"]))
        self.assertEqual(self.saved_files(), before)

    def test_directory_dot_checks_the_whole_project_explicitly(self):
        self.write("docs/a.md", "# T\n")
        code, result = self.run_main("--key", "k", "--dirs", ".")
        self.assertEqual(code, 0)
        self.assertEqual(
            [d["path"] for d in result["missing_document_id"]], ["docs/a.md"]
        )


class KeyOnlyTest(CheckTestBase):
    """`--key` だけを渡したとき、記録された[文書スコープ]を使い、使った対象指定を結果に示す（要件 AC-064）。"""

    KEY = "k"

    def setUp(self):
        super().setUp()
        self.write("a.md", DOC)
        self.write("other/b.md", "# no ids\n")
        scope_registry.record(
            self.root,
            "embed-dlid",
            target_spec.TargetSpec(key=self.KEY, paths=["a.md"]),
        )

    def test_the_recorded_target_is_used_and_shown(self):
        code, stdout = self.run_stdout("--key", self.KEY)
        self.assertEqual(code, 0)
        self.assertEqual(stdout["target_spec"]["key"], self.KEY)
        self.assertEqual(stdout["target_spec"]["paths"], ["a.md"])
        self.assertTrue(stdout["clean"])

    def test_the_record_decides_which_documents_are_checked(self):
        # other/b.md（ID なし）は記録の範囲外なので、検出されない。
        _, stdout = self.run_stdout("--key", self.KEY)
        self.assertEqual(stdout["counts"]["missing_document_id"], 0)

    def test_a_target_different_from_the_record_is_rejected(self):
        before = self.saved_files()
        code, stdout = self.run_stdout("--key", self.KEY, "--paths", "other/b.md")
        self.assertEqual(code, 1)
        self.assertIn("記録された文書スコープ", "".join(stdout["errors"]))
        self.assertNotIn("counts", stdout)
        self.assertEqual(self.saved_files(), before)
        self.assertEqual(self.work_files(), [])

    def test_the_same_target_as_the_record_is_accepted(self):
        code, stdout = self.run_stdout("--key", self.KEY, "--paths", "a.md")
        self.assertEqual(code, 0)
        self.assertEqual(stdout["target_spec"]["paths"], ["a.md"])

    def test_without_a_key_every_recorded_scope_is_checked(self):
        scope_registry.record(
            self.root,
            "embed-dlid",
            target_spec.TargetSpec(key="k2", paths=["other/b.md"]),
        )
        code, stdout = self.run_stdout()
        self.assertEqual(code, 0)
        self.assertEqual(stdout["counts"]["missing_document_id"], 1)
        self.assertIsNone(stdout["target_spec"]["key"])
        self.assertEqual(len(stdout["target_spec"]["scopes"]), 2)

    def test_without_a_key_and_without_a_record_fails_with_guidance(self):
        (self.root / ".doc-link" / "scopes" / f"{self.KEY}.json").unlink()
        before = self.saved_files()
        code, stdout = self.run_stdout()
        self.assertEqual(code, 1)
        self.assertIn("1 つも記録されていない", "".join(stdout["errors"]))
        self.assertEqual(self.saved_files(), before)
        self.assertEqual(self.work_files(), [])

    def test_a_key_without_a_record_fails_with_guidance(self):
        before = self.saved_files()
        code, stdout = self.run_stdout("--key", "no-such-key")
        self.assertEqual(code, 1)
        self.assertIn("記録されていない", "".join(stdout["errors"]))
        self.assertEqual(self.saved_files(), before)
        self.assertEqual(self.work_files(), [])


class ReadOnlyTest(CheckTestBase):
    def test_documents_and_state_are_unchanged(self):
        self.write("a.md", "# T\n")
        self.write("orig.md", DOC)
        self.write("copy.md", DOC)
        self.write(".doc-link/note.txt", "state")
        before = self.saved_files()
        code, result = self.run_main(
            "--key", "k", "--paths", "a.md", "orig.md", "copy.md"
        )
        self.assertEqual((code, result["clean"]), (0, False))
        self.assertEqual(self.saved_files(), before)

    def test_no_state_directory_is_created(self):
        self.write("a.md", "# T\n")
        code, result = self.run_main("--key", "k", "--paths", "a.md")
        self.assertEqual((code, result["clean"]), (0, False))
        self.assertFalse((self.root / ".doc-link").exists())


class ReadRangeTest(CheckTestBase):
    def test_a_missing_id_does_not_make_it_read_documents_outside_the_target(self):
        self.write("a.md", "# T\n")
        self.write("other/b.md", DOC)
        self.write("other/bad.md", b"\xff\xfe\x00")
        real = Path.read_bytes
        read = set()

        def spy(path):
            read.add(path.name)
            return real(path)

        with (
            mock.patch.object(Path, "read_bytes", spy),
            mock.patch.object(dlid.markdown_files, "list_markdown") as listed,
        ):
            code, stdout = self.run_stdout("--key", "k", "--paths", "a.md")
        self.assertEqual(code, 0)
        self.assertEqual(stdout["counts"]["missing_document_id"], 1)
        self.assertEqual(stdout["warnings"], [])
        listed.assert_not_called()
        self.assertEqual({name for name in read if name.endswith(".md")}, {"a.md"})


class FailureTest(CheckTestBase):
    def test_conflicting_target_arguments_exit_1(self):
        self.write("a.md", "# T\n")
        before = self.saved_files()
        for args, reason in (
            (("--paths", "a.md"), "--key が必要"),
            (("--key", "all", "--paths", "a.md"), "予約語"),
            (("--key", "k"), "記録されていない"),
            (("--key", "k", "--all", "--paths", "a.md"), "廃止した"),
        ):
            with self.subTest(args=args):
                code, result = self.run_main(*args)
                self.assertEqual(code, 1)
                self.assertIn(reason, "".join(result["errors"]))
                self.assertEqual(self.work_files(), [])
        self.assertEqual(self.saved_files(), before)

    def test_unreadable_document_exits_1(self):
        self.write("a.md", "# T\n")
        (self.root / "bad.md").write_bytes(b"\xff\xfe\x00bad\n")
        code, result = self.run_main("--key", "k", "--paths", "a.md", "bad.md")
        self.assertEqual(code, 1)
        self.assertIn("bad.md", result["errors"][0])

    def test_broken_management_state_exits_1(self):
        self.write("a.md", "# T\n")
        path = state_store.dlid_record_path(self.root, ID_A)
        self.write(path.relative_to(self.root), "{broken")
        before = self.saved_files()
        code, result = self.run_main("--key", "k", "--paths", "a.md")
        self.assertEqual(code, 1, result)
        (error,) = result["errors"]
        self.assertEqual(error.count(path.name), 1)  # パスは 1 回だけ示す
        self.assertIn("JSON として読めない", error)
        self.assertEqual(self.saved_files(), before)

    def test_unknown_argument_exits_2(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as caught:
                check_dlid.main(["--unknown"])
        self.assertEqual(caught.exception.code, 2)


@unittest.skipUnless(shutil.which("uv"), "uv が使えない環境では実行しない")
class EntryScriptWithUvTest(CheckTestBase):
    SCRIPT = SKILL_SCRIPTS_DIR / "check_dlid.py"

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

    def test_exits_0_with_json_when_findings_exist(self):
        self.write("a.md", "# T\n")
        completed = self.uv_run(
            "--project-root", str(self.root), "--key", "k", "--paths", "a.md"
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertFalse(json.loads(completed.stdout)["clean"])
        self.assertEqual(self.saved_files(), {"a.md": b"# T\n"})

    def test_rejected_target_exits_1(self):
        completed = self.uv_run("--project-root", str(self.root), "--paths", "a.md")
        self.assertEqual(completed.returncode, 1)
        self.assertIn("--key が必要", "".join(json.loads(completed.stdout)["errors"]))

    def test_invalid_argument_exits_2(self):
        self.assertEqual(self.uv_run("--unknown").returncode, 2)


class DetailFileTest(CheckTestBase):
    """D-061: 標準出力は件数までで、検出事項の全件は明細ファイルにある。"""

    def detail_file(self, key):
        return self.root / ".temp" / "doc-link" / "check-dlid" / f"detail-{key}.json"

    def test_stdout_holds_counts_and_the_detail_file_holds_every_item(self):
        self.write("a.md", "# T\n\n## U\n")
        code, stdout = self.run_stdout("--key", "k", "--paths", "a.md")
        self.assertEqual(code, 0)
        self.assertEqual(
            set(stdout),
            {
                "clean",
                "counts",
                "guidance",
                "problems",
                "warnings",
                "detail_path",
                "target_spec",
            },
        )
        self.assertEqual(
            stdout["counts"],
            {
                "missing_document_id": 1,
                "missing_section_id": 2,
                "duplicates": 0,
                "unclosed_frontmatter": 0,
            },
        )
        path = Path(stdout["detail_path"])
        self.assertTrue(path.is_absolute())
        self.assertEqual(path, self.detail_file("k"))
        detail = json.loads(path.read_bytes().decode("utf-8"))
        self.assertEqual(
            set(detail), {"missing_document_id", "missing_section_id", "duplicates"}
        )
        self.assertEqual([d["path"] for d in detail["missing_document_id"]], ["a.md"])
        self.assertEqual(
            [(s["line"], s["heading"]) for s in detail["missing_section_id"]],
            [(1, "T"), (3, "U")],
        )

    def test_stdout_size_does_not_grow_with_the_number_of_findings(self):
        self.write("few.md", "# T\n")
        self.write("many.md", "# T\n" + "".join(f"\n## H{i}\n" for i in range(200)))

        def stdout_size(key, missing_sections):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = check_dlid.main(
                    ["--project-root", str(self.root), "--key", key]
                    + ["--paths", f"{key}.md"]
                )
            self.assertEqual(code, 0)
            counts = json.loads(out.getvalue())["counts"]
            self.assertEqual(counts["missing_section_id"], missing_sections)
            return len(out.getvalue())

        self.assertLess(abs(stdout_size("many", 201) - stdout_size("few", 1)), 20)

    def test_detail_file_is_written_even_when_nothing_is_found(self):
        self.write("a.md", DOC)
        code, stdout = self.run_stdout("--key", "k", "--paths", "a.md")
        self.assertEqual(code, 0)
        self.assertTrue(stdout["clean"])
        detail = json.loads(Path(stdout["detail_path"]).read_bytes().decode("utf-8"))
        self.assertEqual(
            detail,
            {"missing_document_id": [], "missing_section_id": [], "duplicates": []},
        )

    def test_the_detail_file_is_named_after_the_key(self):
        self.write("a.md", "# T\n")
        for key in ("k", "k2"):
            code, stdout = self.run_stdout("--key", key, "--paths", "a.md")
            self.assertEqual(code, 0)
            self.assertEqual(Path(stdout["detail_path"]), self.detail_file(key))
        self.assertTrue(self.detail_file("k").is_file())  # 別のキーの明細を置き換えない

    def test_only_the_detail_file_is_written(self):
        self.write("a.md", "# T\n")
        before = self.saved_files()
        code, result = self.run_main("--key", "k", "--paths", "a.md")
        self.assertEqual((code, result["clean"]), (0, False))
        self.assertEqual(self.saved_files(), before)
        self.assertEqual(self.work_files(), [".temp/doc-link/check-dlid/detail-k.json"])

    def test_unwritable_detail_file_exits_1(self):
        self.write("a.md", "# T\n")
        self.write(".temp/doc-link/check-dlid", "not a directory")
        code, stdout = self.run_stdout("--key", "k", "--paths", "a.md")
        self.assertEqual(code, 1)
        self.assertTrue(any("明細ファイルを書けない" in e for e in stdout["errors"]))


if __name__ == "__main__":
    unittest.main()
