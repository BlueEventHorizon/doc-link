import contextlib
import io
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SKILL_SCRIPTS_DIR = (
    PROJECT_ROOT / "plugins" / "doc-link" / "skills" / "check-impact" / "scripts"
)
sys.path.insert(0, str(SKILL_SCRIPTS_DIR))

import check_impact  # noqa: E402

sys.path.insert(0, str(PROJECT_ROOT / "plugins" / "doc-link" / "scripts"))
import dlid_index  # noqa: E402
import dlid_index_check  # noqa: E402
import state_store  # noqa: E402
from content_hash import title_value  # noqa: E402
from target_spec import TargetSpec  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_support import ProjectTestCase, run_json, with_detail  # noqa: E402

KEY = "k"
ID_A = "DLID-0123456789ab"
ID_B = "DLID-abcdefghjkmn"
ID_C = "DLID-pqrstvwxyz01"
S_A = "DLID-00000000s001"
S_B1 = "DLID-00000000s002"
S_B2 = "DLID-00000000s003"
ARGS = ("--key", KEY, "--paths", "a.md", "b.md")


def title(target, record=None):
    return f"{record} {target}" if record else target


def a_text(doc=None, sec=None):
    return (
        f"---\ndoc_link_id: {ID_A}\n---\n# A {S_A}\n\nbody\n\n"
        f'[b]: b.md "{title(ID_B, doc)}"\n'
        f'[b2]: b.md "{title(S_B2, sec)}"\n'
    )


def b_text(intro="intro", part="part"):
    return f"---\ndoc_link_id: {ID_B}\n---\n# B1 {S_B1}\n\n{intro}\n\n# B2 {S_B2}\n\n{part}\n"


class CheckImpactTestBase(ProjectTestCase):
    def build(self, a=None, b=None, extra_paths=()):
        """[DLID 索引]を、index-dlid が確定した状態にする（[ToC]は作らない）。"""
        files = {
            "a.md": a if a is not None else a_text(),
            "b.md": b if b is not None else b_text(),
        }
        for path, text in files.items():
            self.write(path, text)
        paths = [*files, *extra_paths]
        spec = TargetSpec(key=KEY, paths=tuple(paths))
        dlid_index.build(self.root, "test", spec, paths)
        self.spec = spec

    def hashes(self):
        """title に書く値（記録した完全なハッシュの先頭 12 桁）。"""
        records = [
            state_store.load_dlid_record(self.root, doc_id) for doc_id in (ID_A, ID_B)
        ]
        return (
            {r["doc_link_id"]: title_value(r["indexed_hash"]) for r in records},
            {
                e["section_id"]: title_value(e["content_hash"])
                for r in records
                for e in r["sections"]
            },
        )

    def run_stdout(self, *args):
        """（終了コード、標準出力の JSON）を返す。"""
        return run_json(check_impact.main, ["--project-root", str(self.root), *args])

    def run_main(self, *args):
        """（終了コード、標準出力の JSON に明細ファイルの全件を重ねたもの）を返す。"""
        code, stdout = self.run_stdout(*args)
        return code, with_detail(stdout)

    @staticmethod
    def pairs(result):
        return [
            (d["doc_link_id"], r["source_doc_id"], r["target_dlid"], r["recorded_hash"])
            for d in result["changed_documents"]
            for r in d["referrers"]
        ]


class ImpactResultTest(CheckImpactTestBase):
    def test_returns_changed_documents_with_referrers_and_scope(self):
        self.build()
        docs, secs = self.hashes()
        code, result = self.run_main(*ARGS)
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "up_to_date")
        (changed,) = result["changed_documents"]
        self.assertEqual((changed["doc_link_id"], changed["path"]), (ID_B, "b.md"))
        first, second = changed["referrers"]
        self.assertEqual(first["source_path"], "a.md")
        self.assertEqual(first["line"], 8)
        self.assertEqual(first["definition"], f'[b]: b.md "{ID_B}"')
        self.assertIsNone(first["recorded_hash"])
        self.assertEqual(first["current_hash"], docs[ID_B])
        self.assertEqual(second["target_kind"], "section")
        self.assertEqual(second["current_hash"], secs[S_B2])
        self.assertEqual(result["scope"]["toc_key"], KEY)
        self.assertEqual(result["scope"]["scanned_document_count"], 1)
        self.assertEqual(result["scanned_documents"], ["a.md"])
        self.assertEqual(
            result["counts"], {"changed_documents": 1, "referrers": 2, "excluded": 0}
        )
        self.assertEqual(result["scope"]["target"]["key"], KEY)
        self.assertTrue(result["scope"]["checked_at"])

    def test_a_document_outside_the_target_is_not_read(self):
        self.build()
        _, expected = self.run_main(*ARGS)
        # 対象の外の文書は、同じ参照を持っていても数えず、読めなくても失敗しない
        self.write("outside.md", a_text().replace(ID_A, "DLID-pqrstvwxyz01"))
        self.root.joinpath("broken.md").write_bytes(b"\xff\xfe")
        code, result = self.run_main(*ARGS)
        self.assertEqual(code, 0, result)
        self.assertEqual(result["scanned_documents"], ["a.md"])
        self.assertEqual(result["changed_documents"], expected["changed_documents"])

    def test_empty_result_after_the_records_are_rewritten(self):
        self.build()
        docs, secs = self.hashes()
        self.write("a.md", a_text(doc=docs[ID_B], sec=secs[S_B2]))
        check = dlid_index_check.check_dlid_index(self.root, self.spec)
        self.assertEqual(check.status, dlid_index_check.STATUS_UP_TO_DATE)
        code, result = self.run_main(*ARGS)
        self.assertEqual(code, 0)
        self.assertEqual(result["changed_documents"], [])
        self.assertEqual(
            result["counts"], {"changed_documents": 0, "referrers": 0, "excluded": 0}
        )
        self.assertEqual(result["scanned_documents"], ["a.md"])
        self.assertEqual(result["guidance"], [])

    def test_stdout_holds_counts_and_the_detail_file_holds_every_item(self):
        """D-061: 標準出力は件数までで、変更影響候補の全件は明細ファイルにある。"""
        self.build()
        code, stdout = self.run_stdout(*ARGS)
        self.assertEqual(code, 0)
        self.assertEqual(
            set(stdout),
            {
                "status",
                "counts",
                "scope",
                "problems",
                "warnings",
                "guidance",
                "detail_path",
            },
        )
        self.assertNotIn("scanned_documents", stdout["scope"])
        path = Path(stdout["detail_path"])
        self.assertTrue(path.is_absolute())
        self.assertEqual(
            path,
            self.root / ".temp" / "doc-link" / "check-impact" / f"detail-{KEY}.json",
        )
        detail = json.loads(path.read_bytes().decode("utf-8"))
        self.assertEqual(
            set(detail),
            {
                "status",
                "toc_key",
                "changed_documents",
                "scanned_documents",
                "excluded",
            },
        )
        self.assertEqual(len(detail["changed_documents"]), 1)
        self.assertEqual(len(detail["changed_documents"][0]["referrers"]), 2)

    def test_stdout_size_does_not_grow_with_the_number_of_references(self):
        sizes = []
        for count in (1, 200):
            references = "".join(f'[r{i}]: b.md "{ID_B}"\n' for i in range(count))
            self.build(a=f"---\ndoc_link_id: {ID_A}\n---\n# A {S_A}\n\n{references}")
            code, stdout = self.run_stdout(*ARGS)
            self.assertEqual(code, 0)
            self.assertEqual(stdout["counts"]["referrers"], count)
            sizes.append(len(json.dumps(stdout, ensure_ascii=False)))
        self.assertLess(abs(sizes[1] - sizes[0]), 20)

    def test_detail_file_is_written_even_when_nothing_is_found(self):
        self.build()
        docs, secs = self.hashes()
        self.write("a.md", a_text(doc=docs[ID_B], sec=secs[S_B2]))
        code, stdout = self.run_stdout(*ARGS)
        self.assertEqual(code, 0)
        detail = json.loads(Path(stdout["detail_path"]).read_bytes().decode("utf-8"))
        self.assertEqual(detail["changed_documents"], [])

    def test_mutual_references_settle_after_one_rewrite(self):
        b = b_text() + f'\n[a]: a.md "{ID_A}"\n'
        self.build(b=b)
        code, result = self.run_main(*ARGS)
        self.assertEqual(code, 0)
        found = {(src, target) for _, src, target, _ in self.pairs(result)}
        self.assertEqual(found, {(ID_A, ID_B), (ID_A, S_B2), (ID_B, ID_A)})
        by_target = {
            r["target_dlid"]: r["current_hash"]
            for d in result["changed_documents"]
            for r in d["referrers"]
        }
        self.write("a.md", a_text(doc=by_target[ID_B], sec=by_target[S_B2]))
        self.write(
            "b.md",
            b_text() + f'\n[a]: a.md "{by_target[ID_A]} {ID_A}"\n',
        )
        code, again = self.run_main(*ARGS)
        self.assertEqual(code, 0)
        self.assertEqual(again["status"], "up_to_date")
        self.assertEqual(again["changed_documents"], [])

    def test_same_references_are_returned_every_time(self):
        self.build()
        _, first = self.run_main(*ARGS)
        _, second = self.run_main(*ARGS)
        self.assertEqual(first["changed_documents"], second["changed_documents"])

    def test_document_without_id_is_reported_as_excluded(self):
        self.write("c.md", "# C\n\nno document id\n")
        self.build(extra_paths=("c.md",))
        code, result = self.run_main("--key", KEY, "--paths", "a.md", "b.md", "c.md")
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "up_to_date")
        (excluded,) = result["excluded"]
        self.assertIn("c.md", json.dumps(excluded))
        self.assertTrue(result["changed_documents"])


class StaleIndexTest(CheckImpactTestBase):
    def test_stale_result_keeps_the_excluded_documents(self):
        self.write("c.md", "# C\n\nno document id\n")
        self.build(extra_paths=("c.md",))
        self.write("b.md", b_text(intro="changed"))
        code, result = self.run_main("--key", KEY, "--paths", "a.md", "b.md", "c.md")
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "update_needed")
        self.assertNotIn("changed_documents", result)
        self.assertEqual(len(result["excluded"]), 1)

    def test_changed_document_returns_the_check_dlid_index_result_without_candidates(
        self,
    ):
        self.build()
        self.write("b.md", b_text(intro="changed"))
        code, result = self.run_main(*ARGS)
        check = dlid_index_check.check_dlid_index(self.root, self.spec)
        self.assertEqual(code, 0)
        self.assertNotIn("changed_documents", result)
        self.assertEqual(result["status"], "update_needed")
        # 標準出力は check-dlid-index の要約、明細ファイルは check-dlid-index の明細と同じ項目である
        path = result.pop("detail_path")
        self.assertEqual(result, {**check.to_detail(), **check.to_summary()})
        self.assertEqual(
            Path(path),
            self.root / ".temp" / "doc-link" / "check-impact" / f"detail-{KEY}.json",
        )
        _, stdout = self.run_stdout(*ARGS)
        self.assertNotIn("documents", stdout)
        self.assertNotIn("sections", stdout)

    def test_not_built_returns_the_check_dlid_index_result(self):
        self.write("a.md", a_text())
        code, result = self.run_main(*ARGS)
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "not_built")
        self.assertNotIn("changed_documents", result)

    def test_record_only_rewrite_is_not_stale(self):
        self.build()
        docs, secs = self.hashes()
        self.write("a.md", a_text(doc=docs[ID_B], sec=secs[S_B2]))
        _, result = self.run_main(*ARGS)
        self.assertEqual(result["status"], "up_to_date")


class NoTocTest(CheckImpactTestBase):
    """check-impact は[ToC]を読まない。[ToC]が無くても、壊れていても、結果は変わらない。"""

    def test_works_without_any_toc(self):
        self.build()
        self.assertEqual(state_store.list_toc_keys(self.root), [])
        code, result = self.run_main(*ARGS)
        self.assertEqual((code, result["status"]), (0, "up_to_date"))
        self.assertEqual(result["counts"]["changed_documents"], 1)

    def test_a_broken_toc_does_not_matter(self):
        self.build()
        _, before = self.run_main(*ARGS)
        toc = self.root / ".doc-link" / "toc" / f"{KEY}.json"
        toc.parent.mkdir(parents=True)
        toc.write_bytes(b"{broken")
        _, after = self.run_main(*ARGS)
        self.assertEqual(after["changed_documents"], before["changed_documents"])
        self.assertEqual(toc.read_bytes(), b"{broken")


class ReadOnlyTest(CheckImpactTestBase):
    def test_documents_and_state_are_unchanged(self):
        self.build()
        self.write(".doc-link/note.txt", "state")
        before = self.saved_files()
        code, result = self.run_main(*ARGS)
        self.assertEqual((code, result["status"]), (0, "up_to_date"))
        self.assertEqual(self.saved_files(), before)
        self.write("b.md", b_text(intro="changed"))
        stale = self.saved_files()
        code, result = self.run_main(*ARGS)
        self.assertEqual((code, result["status"]), (0, "update_needed"))
        # [DLID 索引]は文書ごとの記録なので、別のキーで検査しても a.md は最新である
        code, result = self.run_main("--key", "unbuilt", "--paths", "a.md")
        self.assertEqual((code, result["status"]), (0, "up_to_date"))
        self.assertEqual(self.saved_files(), stale)
        self.assertNotEqual(before, stale)
        # 書くのは、明細の作業ファイルだけである（[ToC 識別キー]ごとに 1 つ）
        self.assertEqual(
            self.work_files(),
            [
                f".temp/doc-link/check-impact/detail-{KEY}.json",
                ".temp/doc-link/check-impact/detail-unbuilt.json",
            ],
        )


class KeyOnlyTest(CheckImpactTestBase):
    """`--key` だけを渡したとき、そのキーの記録された[文書スコープ]を対象指定として使う（要件 AC-064）。"""

    def changed(self):
        """a.md が記録なしで b.md を参照している状態（変更影響候補が返る）。"""
        self.build()

    def test_key_only_runs_on_the_recorded_scope_like_the_explicit_target(self):
        self.changed()
        _, explicit = self.run_main(*ARGS)
        code, result = self.run_main("--key", KEY)
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "up_to_date")
        self.assertEqual(result["counts"], explicit["counts"])
        self.assertEqual(self.pairs(result), self.pairs(explicit))
        self.assertGreater(result["counts"]["changed_documents"], 0)

    def test_without_a_key_runs_on_every_recorded_scope(self):
        self.changed()
        _, only = self.run_main("--key", KEY)
        # 2 つ目のキーの文書も、a.md を記録なしで参照している
        self.write(
            "c.md", f'---\ndoc_link_id: {ID_C}\n---\n# C\n\n[a]: a.md "{ID_A}"\n'
        )
        dlid_index.build(
            self.root, "test", TargetSpec(key="k2", paths=("c.md",)), ["c.md"]
        )
        before = self.saved_files()
        code, result = self.run_main()
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "up_to_date")
        self.assertCountEqual(
            self.pairs(result), [*self.pairs(only), (ID_A, ID_C, ID_A, None)]
        )
        self.assertEqual(self.saved_files(), before)

    def test_the_used_target_is_shown_in_the_result(self):
        self.changed()
        _, result = self.run_main("--key", KEY)
        target = result["scope"]["target"]
        self.assertEqual(target["key"], KEY)
        self.assertEqual(target["paths"], ["a.md", "b.md"])

    def test_a_target_different_from_the_record_is_rejected(self):
        self.changed()
        before = self.saved_files()
        code, result = self.run_stdout("--key", KEY, "--paths", "a.md")
        self.assertEqual(code, 1)
        self.assertIn("記録された文書スコープ", "".join(result["errors"]))
        self.assertNotIn("changed_documents", result)
        self.assertEqual(self.saved_files(), before)

    def test_a_key_without_a_record_fails_with_guidance_and_writes_nothing(self):
        self.changed()
        before = self.saved_files()
        code, result = self.run_stdout("--key", "no-such-key")
        self.assertEqual(code, 1)
        self.assertIn("記録されていない", "".join(result["errors"]))
        self.assertIn("index-dlid", "".join(result["errors"]))
        self.assertNotIn("changed_documents", result)
        self.assertEqual(self.saved_files(), before)

    def test_a_corrupt_record_fails_instead_of_being_ignored(self):
        self.changed()
        record = next((self.root / ".doc-link" / "scopes").glob("*.json"))
        record.write_bytes(b"{broken")
        code, result = self.run_stdout("--key", KEY)
        self.assertEqual(code, 1)
        self.assertIn("scopes/k.json", "".join(result["errors"]))
        self.assertIn("index-dlid", "".join(result["errors"]))  # 記録の方法を案内する

    def test_nothing_is_written_but_the_detail_file(self):
        self.changed()
        before = self.saved_files()
        code, result = self.run_main("--key", KEY)
        self.assertEqual((code, result["status"]), (0, "up_to_date"))
        self.assertEqual(self.saved_files(), before)
        self.assertEqual(
            self.work_files(), [f".temp/doc-link/check-impact/detail-{KEY}.json"]
        )


class FailureTest(CheckImpactTestBase):
    def test_conflicting_target_arguments_exit_1(self):
        self.build()
        before = self.saved_files()
        for args, reason in (
            (("--paths", "a.md"), "--key が必要"),
            (("--key", "all", "--paths", "a.md"), "予約語"),
            (("--key", "all"), "予約語"),
            (("--key", KEY, "--all", "--paths", "a.md", "b.md"), "廃止した"),
        ):
            with self.subTest(args=args):
                code, result = self.run_main(*args)
                self.assertEqual(code, 1)
                self.assertIn(reason, "".join(result["errors"]))
                self.assertNotIn("changed_documents", result)
                self.assertEqual(self.work_files(), [])
        self.assertEqual(self.saved_files(), before)

    def test_undeterminable_is_an_error_without_candidates(self):
        self.build()
        (self.root / "b.md").write_bytes(b"\xff\xfe\x00bad\n")
        before = self.saved_files()
        code, result = self.run_main(*ARGS)
        self.assertEqual(code, 1)
        self.assertNotIn("changed_documents", result)
        self.assertNotIn("status", result)
        self.assertTrue(any("b.md" in line for line in result["errors"]), result)
        self.assertEqual(self.saved_files(), before)

    def test_broken_record_is_an_error(self):
        self.build()
        state_store.dlid_record_path(self.root, ID_A).write_bytes(b"{broken")
        code, result = self.run_main(*ARGS)
        self.assertEqual(code, 1)
        self.assertNotIn("changed_documents", result)
        self.assertIn("鮮度を判定できない", "".join(result["errors"]))

    def test_missing_record_is_stale_and_returns_no_candidates(self):
        self.build()
        state_store.dlid_record_path(self.root, ID_A).unlink()
        before = self.saved_files()
        code, result = self.run_main(*ARGS)
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "update_needed")
        self.assertNotIn("changed_documents", result)
        self.assertEqual(self.saved_files(), before)

    def test_an_unwritable_detail_file_exits_1(self):
        self.build()
        self.write(".temp/doc-link/check-impact", "not a directory")
        code, result = self.run_stdout(*ARGS)
        self.assertEqual(code, 1)
        self.assertIn("明細ファイルを書けない", "".join(result["errors"]))
        self.assertNotIn("status", result)

    def test_unknown_argument_exits_2(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as caught:
                check_impact.main(["--unknown"])
        self.assertEqual(caught.exception.code, 2)


@unittest.skipUnless(shutil.which("uv"), "uv が使えない環境では実行しない")
class EntryScriptWithUvTest(CheckImpactTestBase):
    SCRIPT = SKILL_SCRIPTS_DIR / "check_impact.py"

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

    def test_exits_0_with_json_when_candidates_exist(self):
        self.build()
        before = self.saved_files()
        completed = self.uv_run("--project-root", str(self.root), *ARGS)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = json.loads(completed.stdout)
        self.assertEqual(result["status"], "up_to_date")
        self.assertEqual(result["counts"]["changed_documents"], 1)
        self.assertNotIn("changed_documents", result)
        self.assertTrue(Path(result["detail_path"]).is_file())
        self.assertEqual(self.saved_files(), before)

    def test_rejected_target_exits_1(self):
        completed = self.uv_run("--project-root", str(self.root), "--paths", "a.md")
        self.assertEqual(completed.returncode, 1)
        self.assertIn("--key が必要", "".join(json.loads(completed.stdout)["errors"]))

    def test_invalid_argument_exits_2(self):
        self.assertEqual(self.uv_run("--unknown").returncode, 2)


if __name__ == "__main__":
    unittest.main()
