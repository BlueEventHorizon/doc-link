import contextlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SKILL_SCRIPTS_DIR = (
    PROJECT_ROOT / "plugins" / "doc-link" / "skills" / "check-toc" / "scripts"
)
sys.path.insert(0, str(SKILL_SCRIPTS_DIR))

import check_toc  # noqa: E402

sys.path.insert(0, str(PROJECT_ROOT / "plugins" / "doc-link" / "scripts"))
import change_set  # noqa: E402
import scope_registry  # noqa: E402
import toc_change  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import state_fixtures  # noqa: E402
import state_store  # noqa: E402
import toc_candidate  # noqa: E402
from content_hash import document_content_hash  # noqa: E402
from reference_check import DirectoryScanner, check_document  # noqa: E402
from target_spec import TargetSpec  # noqa: E402

KEY = "k"
ID_A = "DLID-0123456789ab"
ID_B = "DLID-abcdefghjkmn"
WHEN = "2026-11-13T00:00:00+00:00"
A_TEXT = f"---\ndoc_link_id: {ID_A}\n---\n# A DLID-00000000s001\n\nbody\n"
B_TEXT = f"---\ndoc_link_id: {ID_B}\n---\n# B DLID-00000000s002\n"


def with_detail(stdout: dict) -> dict:
    """標準出力の JSON に、明細ファイル（`detail_path`）の全件を重ねて返す。同じ名前の項目は標準出力を優先する。

    標準出力は件数までで、明細は作業ファイルにある（要件 D-061）。内容の検査は、両方を合わせた形で行う。
    標準出力に明細が載っていないことは、標準出力だけを読むテストで確かめる。
    """
    path = stdout.get("detail_path")
    if path is None:
        return stdout
    detail = json.loads(Path(path).read_bytes().decode("utf-8"))
    return {**detail, **stdout}


class CheckTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))

    def build(self, key=KEY, paths=("a.md", "b.md")):
        """[文書情報]と[確定 ToC]を、index-docs が確定した状態として保存する。"""
        self.write("a.md", A_TEXT)
        self.write("b.md", B_TEXT)
        for path, doc_id in (("a.md", ID_A), ("b.md", ID_B)):
            state_fixtures.save_document(
                self.root,
                "test",
                {
                    "doc_link_id": doc_id,
                    "path": path,
                    "title": "t",
                    "purpose": "p",
                    "summary": [],
                    "tasks": [],
                    "keywords": [],
                    "content_hash": document_content_hash(
                        (self.root / path).read_text(encoding="utf-8")
                    ),
                },
            )
        spec = TargetSpec(key=key, paths=tuple(paths))
        cs = toc_change.build_change_set(self.root, key, list(paths))
        results = {
            item.doc_link_id: check_document(
                self.root,
                item.path,
                checked_at=WHEN,
                scanner=DirectoryScanner(
                    self.root, [doc.path for doc in cs.confirmed_documents]
                ),
            )
            for item in cs.confirmed_documents
        }
        toc_candidate.build_and_publish(self.root, "test", key, cs, results)
        scope_registry.record(self.root, "test", spec)

    def snapshot(self):
        """対象文書と管理状態（`.temp/` の作業ファイルを除く、すべてのファイル）の内容。"""
        return {
            str(p.relative_to(self.root)): p.read_bytes()
            for p in sorted(self.root.rglob("*"))
            if p.is_file() and ".temp" not in p.relative_to(self.root).parts
        }

    def work_files(self):
        """`.temp/` の下に書かれた作業ファイルの、ルートからの相対パス。"""
        return sorted(
            str(p.relative_to(self.root))
            for p in self.root.rglob("*")
            if p.is_file() and ".temp" in p.relative_to(self.root).parts
        )

    def run_stdout(self, *args):
        """（終了コード、標準出力の JSON）を返す。"""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = check_toc.main(["--project-root", str(self.root), *args])
        return code, json.loads(out.getvalue())

    def run_main(self, *args):
        """（終了コード、標準出力の JSON に明細ファイルの全件を重ねたもの）を返す。"""
        code, stdout = self.run_stdout(*args)
        return code, with_detail(stdout)


class StatusTest(CheckTestBase):
    ARGS = ("--key", KEY, "--paths", "a.md", "b.md")

    def test_not_built_exits_0(self):
        self.write("a.md", A_TEXT)
        code, result = self.run_main(*self.ARGS)
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "not_built")

    def test_up_to_date_exits_0(self):
        self.build()
        code, result = self.run_main(*self.ARGS)
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "up_to_date")
        self.assertEqual(result["documents"], [])

    def test_rebuild_needed_exits_0_with_list_and_scale(self):
        self.build()
        self.write("a.md", A_TEXT + "more\n")
        code, result = self.run_main(*self.ARGS)
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "rebuild_needed")
        self.assertEqual(
            [(d["doc_link_id"], d["kinds"]) for d in result["documents"]],
            [(ID_A, ["content_changed"])],
        )
        self.assertEqual(result["scale"]["content_changed"], 1)
        self.assertEqual(result["scale"]["ai_generation"], 1)

    def test_stdout_holds_counts_and_the_detail_file_holds_every_item(self):
        """D-061: 標準出力は件数までで、変更のある文書・セクションの全件は明細ファイルにある。"""
        self.build()
        self.write("a.md", A_TEXT + "more\n")
        code, stdout = self.run_stdout(*self.ARGS)
        self.assertEqual(code, 0)
        for name in ("documents", "sections", "excluded", "excluded_in_toc"):
            self.assertNotIn(name, stdout)
        self.assertEqual(stdout["counts"]["content_changed"], 1)
        self.assertEqual(stdout["counts"]["excluded_in_toc"], 0)
        path = Path(stdout["detail_path"])
        self.assertTrue(path.is_absolute())
        self.assertEqual(
            path, self.root / ".temp" / "doc-link" / "check-toc" / f"detail-{KEY}.json"
        )
        detail = json.loads(path.read_bytes().decode("utf-8"))
        self.assertEqual(
            set(detail),
            {
                "status",
                "toc_key",
                "version",
                "documents",
                "sections",
                "excluded",
                "excluded_in_toc",
            },
        )
        self.assertEqual([d["doc_link_id"] for d in detail["documents"]], [ID_A])

    def test_detail_file_is_written_even_when_nothing_is_found(self):
        self.build()
        code, stdout = self.run_stdout(*self.ARGS)
        self.assertEqual(code, 0)
        detail = json.loads(Path(stdout["detail_path"]).read_bytes().decode("utf-8"))
        self.assertEqual((detail["documents"], detail["sections"]), ([], []))

    def test_rerun_replaces_the_detail_file(self):
        self.build()
        self.write("a.md", A_TEXT + "more\n")
        _, first = self.run_stdout(*self.ARGS)
        self.write("a.md", A_TEXT)
        _, second = self.run_stdout(*self.ARGS)
        self.assertEqual(first["detail_path"], second["detail_path"])
        detail = json.loads(Path(second["detail_path"]).read_bytes().decode("utf-8"))
        self.assertEqual(detail["documents"], [])

    def test_a_spec_different_from_the_recorded_scope_is_rejected(self):
        # [文書スコープ]が対象範囲の唯一の定義である。検査が別の範囲を使うことはできない
        self.build()
        self.write("c.md", f"---\ndoc_link_id: DLID-pqrstvwxyz01\n---\n# C\n")
        code, result = self.run_main("--key", KEY, "--paths", "a.md", "b.md", "c.md")
        self.assertEqual(code, 1)
        self.assertIn("記録された文書スコープ", "".join(result["errors"]))
        self.assertNotIn("status", result)

    def test_a_widened_scope_shows_the_new_document(self):
        # 範囲を変えるのは、書き込む操作が記録する指定である。変えたあとの検査が、新しい範囲を使う
        self.build()
        self.write("c.md", f"---\ndoc_link_id: DLID-pqrstvwxyz01\n---\n# C\n")
        scope_registry.record(
            self.root,
            "index-docs",
            TargetSpec(key=KEY, paths=("a.md", "b.md", "c.md")),
        )
        code, result = self.run_main("--key", KEY)
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "rebuild_needed")
        self.assertEqual(result["target_spec_source"], "recorded")
        self.assertEqual(result["scale"]["new"], 1)

    def test_no_target_is_rejected(self):
        code, result = self.run_main("--all")
        self.assertEqual(code, 1)
        self.assertIn("--dirs .", "".join(result["errors"]))

    def test_the_reserved_key_all_is_rejected(self):
        code, result = self.run_main("--key", "all")
        self.assertEqual(code, 1)
        self.assertIn("予約語", "".join(result["errors"]))

    def test_without_a_key_every_toc_is_checked_per_key(self):
        self.build("k", paths=("a.md", "b.md"))
        self.build("k2", paths=("a.md",))
        code, result = self.run_stdout()
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "up_to_date")
        self.assertEqual(result["toc_keys"], ["k", "k2"])
        self.assertEqual([item["toc_key"] for item in result["results"]], ["k", "k2"])
        for item in result["results"]:
            self.assertEqual(item["target_spec_source"], "recorded")
            self.assertTrue(Path(item["detail_path"]).is_file())
        self.assertEqual(len({item["detail_path"] for item in result["results"]}), 2)

    def test_without_a_key_one_stale_toc_makes_the_whole_status_rebuild_needed(self):
        self.build("k", paths=("a.md", "b.md"))
        self.build("k2", paths=("a.md",))
        self.write("b.md", B_TEXT + "\nchanged\n")
        code, result = self.run_stdout()
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "rebuild_needed")
        by_key = {item["toc_key"]: item["status"] for item in result["results"]}
        self.assertEqual(by_key, {"k": "rebuild_needed", "k2": "up_to_date"})

    def test_without_a_key_a_key_without_a_toc_is_named_and_not_checked(self):
        self.build("k")
        scope_registry.record(
            self.root, "embed-dlid", TargetSpec(key="scope-only", paths=("a.md",))
        )
        code, result = self.run_stdout()
        self.assertEqual(code, 0)
        self.assertEqual(result["toc_keys"], ["k"])
        self.assertEqual(result["keys_without_toc"], ["scope-only"])
        self.assertEqual([item["toc_key"] for item in result["results"]], ["k"])

    def test_without_a_key_and_without_any_toc_is_not_built(self):
        scope_registry.record(
            self.root, "embed-dlid", TargetSpec(key="scope-only", paths=("a.md",))
        )
        code, result = self.run_stdout()
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "not_built")
        self.assertEqual(result["results"], [])
        self.assertEqual(result["keys_without_toc"], ["scope-only"])

    def test_without_a_key_an_undeterminable_key_fails_and_names_the_key(self):
        self.build("k")
        self.build("k2", paths=("a.md",))
        (self.root / ".doc-link" / "scopes" / "k2.json").unlink()
        code, result = self.run_stdout()
        self.assertEqual(code, 1)
        self.assertNotIn("results", result)
        self.assertIn("k2:", "".join(result["errors"]))

    def test_without_a_key_nothing_but_work_files_is_written(self):
        self.build("k")
        before = self.snapshot()
        self.run_stdout()
        self.assertEqual(self.snapshot(), before)

    def test_a_different_scope_with_the_same_members_needs_no_rebuild(self):
        # [ToC]は対象指定を持たない。所属する文書が変わらなければ、記録された範囲が違っても再構築は要らない
        self.build()
        self.write("c.md", "# No id\n")
        scope_registry.record(
            self.root,
            "index-docs",
            TargetSpec(key=KEY, paths=("a.md", "b.md", "c.md")),
        )
        code, result = self.run_main("--key", KEY)
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "up_to_date")
        self.assertEqual(result["counts"]["missing_id"], 1)
        self.assertNotIn("target_spec_changed", result)
        self.assertNotIn("saved_target_spec", result)

    def test_key_only_uses_the_recorded_scope(self):
        self.build()
        code, result = self.run_main("--key", KEY)
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "up_to_date")
        self.assertEqual(result["target_spec"]["paths"], ["a.md", "b.md"])
        # 渡された指定ではなく、記録を使ったことが、結果に現れる
        self.assertEqual(result["target_spec_source"], "recorded")

    def test_a_given_target_is_reported_as_given_even_with_the_same_content(self):
        self.build()
        _, result = self.run_main("--key", KEY, "--paths", "a.md", "b.md")
        self.assertEqual(result["target_spec_source"], "given")

    def test_a_scope_rewritten_by_another_writer_does_not_make_the_toc_stale(self):
        # DLID 付与操作・DLID 索引の構築が、同じキーの文書スコープを別の指定で書き換えても、
        # 所属する文書が同じなら、再構築の判定は起きない（唯一の定義を、どの書き手も同じに使う）
        self.build()
        self.write("empty/.keep", "")
        scope_registry.record(
            self.root,
            "index-dlid",
            TargetSpec(key=KEY, paths=("a.md", "b.md"), dirs=("empty",)),
        )
        code, result = self.run_main("--key", KEY)
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "up_to_date")
        self.assertEqual(result["target_spec"]["dirs"], ["empty"])

    def test_a_scope_narrowed_by_another_writer_shows_the_departed_documents(self):
        self.build()
        scope_registry.record(
            self.root, "embed-dlid", TargetSpec(key=KEY, paths=("a.md",))
        )
        code, result = self.run_main("--key", KEY)
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "rebuild_needed")
        self.assertEqual(result["scale"]["departed"], 1)

    def test_key_only_without_a_recorded_scope_fails_with_the_guidance(self):
        self.build()
        (self.root / ".doc-link" / "scopes" / f"{KEY}.json").unlink()
        code, result = self.run_main("--key", KEY)
        self.assertEqual(code, 1)
        self.assertIn("index-dlid", "".join(result["errors"]))


class ReadOnlyTest(CheckTestBase):
    def test_documents_and_state_are_unchanged(self):
        self.build()
        self.write("a.md", A_TEXT + "more\n")
        self.write(".doc-link/note.txt", "state")
        before = self.snapshot()
        self.run_main("--key", KEY, "--paths", "a.md", "b.md")
        self.run_main("--key", "unbuilt", "--paths", "a.md")
        self.assertEqual(self.snapshot(), before)
        # 書くのは、明細の作業ファイルだけである（[ToC 識別キー]ごとに 1 つ）
        self.assertEqual(
            [name for name in self.work_files() if "check-toc" in name],
            [
                f".temp/doc-link/check-toc/detail-{KEY}.json",
                ".temp/doc-link/check-toc/detail-unbuilt.json",
            ],
        )


class FailureTest(CheckTestBase):
    def test_conflicting_target_arguments_exit_1(self):
        self.write("a.md", A_TEXT)
        before = self.snapshot()
        for args in (
            ("--paths", "a.md"),
            ("--key", "all", "--paths", "a.md"),
            ("--key", KEY),
            ("--key", KEY, "--all", "--paths", "a.md"),
        ):
            with self.subTest(args=args):
                code, result = self.run_main(*args)
                self.assertEqual(code, 1)
                self.assertTrue(result["errors"])
        self.assertEqual(self.snapshot(), before)

    def test_undeterminable_is_an_error_not_a_result(self):
        self.build()
        (self.root / "b.md").write_bytes(b"\xff\xfe\x00bad\n")
        before = self.snapshot()
        code, result = self.run_main("--key", KEY, "--paths", "a.md", "b.md")
        self.assertEqual(code, 1)
        self.assertNotIn("status", result)
        self.assertTrue(any("b.md" in line for line in result["errors"]), result)
        self.assertEqual(self.snapshot(), before)

    def test_broken_confirmed_toc_is_an_error(self):
        self.build()
        state_store.confirmed_toc_path(self.root, KEY).write_bytes(b"{broken")
        code, result = self.run_main("--key", KEY, "--paths", "a.md", "b.md")
        self.assertEqual(code, 1)
        self.assertTrue(result["errors"])

    def test_unknown_argument_exits_2(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as caught:
                check_toc.main(["--unknown"])
        self.assertEqual(caught.exception.code, 2)


@unittest.skipUnless(shutil.which("uv"), "uv が使えない環境では実行しない")
class EntryScriptWithUvTest(CheckTestBase):
    SCRIPT = SKILL_SCRIPTS_DIR / "check_toc.py"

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

    def test_exits_0_with_json_when_rebuild_is_needed(self):
        self.build()
        self.write("a.md", A_TEXT + "more\n")
        before = self.snapshot()
        completed = self.uv_run(
            "--project-root",
            str(self.root),
            "--key",
            KEY,
            "--paths",
            "a.md",
            "b.md",
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = json.loads(completed.stdout)
        self.assertEqual(result["status"], "rebuild_needed")
        self.assertNotIn("documents", result)
        self.assertTrue(Path(result["detail_path"]).is_file())
        self.assertEqual(self.snapshot(), before)

    def test_rejected_target_exits_1(self):
        completed = self.uv_run("--project-root", str(self.root), "--paths", "a.md")
        self.assertEqual(completed.returncode, 1)
        self.assertTrue(json.loads(completed.stdout)["errors"])

    def test_invalid_argument_exits_2(self):
        self.assertEqual(self.uv_run("--unknown").returncode, 2)


if __name__ == "__main__":
    unittest.main()
