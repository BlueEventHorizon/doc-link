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
    PROJECT_ROOT / "plugins" / "doc-link" / "skills" / "resolve-dlid" / "scripts"
)
sys.path.insert(0, str(SKILL_SCRIPTS_DIR))

import resolve_dlid  # noqa: E402

sys.path.insert(0, str(PROJECT_ROOT / "plugins" / "doc-link" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_support import ProjectTestCase, run_json  # noqa: E402
import state_fixtures  # noqa: E402
import state_store  # noqa: E402

DOC_A = "DLID-0123456789ab"
DOC_B = "DLID-abcdefghjkmn"
SEC_1 = "DLID-cdefghjkmnpq"
SEC_2 = "DLID-qrstvwxyz012"
UNKNOWN = "DLID-345678901234"


def doc_text(doc_id, *sections):
    body = "".join(f"\n## {title} {sid}\n\ntext\n" for title, sid in sections)
    return f"---\ndoc_link_id: {doc_id}\n---\n# Top\n{body}"


class Base(ProjectTestCase):
    def save_info(self, doc_id, path, content_hash="doc-hash"):
        state_fixtures.save_document(
            self.root,
            "index-docs",
            {
                "doc_link_id": doc_id,
                "path": path,
                "title": "t",
                "purpose": "p",
                "summary": [],
                "tasks": [],
                "keywords": [],
                "content_hash": content_hash,
            },
        )

    def toc_of(self, key, sections, applied_hash):
        """sections は (所属する文書 ID, セクション ID, 見出し, ハッシュ) の並び。"""
        doc_ids = sorted({doc_id for doc_id, *_ in sections})
        return {
            "toc_key": key,
            "version": 1,
            "documents": [
                {"doc_link_id": d, "applied_hash": applied_hash} for d in doc_ids
            ],
            "sections": [
                {
                    "doc_link_id": doc_id,
                    "section_id": sid,
                    "heading": heading,
                    "position": index,
                    "content_hash": content_hash,
                }
                for index, (doc_id, sid, heading, content_hash) in enumerate(sections)
            ],
            "references": [],
            "reverse_references": [],
            "last_checks": [
                {"doc_link_id": d, "result": "unprocessed"} for d in doc_ids
            ],
        }

    def save_toc(self, key, sections, *, applied_hash="applied-hash-extra"):
        state_fixtures.save_confirmed_toc(
            self.root, "index-docs", self.toc_of(key, sections, applied_hash)
        )

    def run_main(self, *args):
        return run_json(resolve_dlid.main, ["--project-root", str(self.root), *args])

    def one(self, dlid):
        code, result = self.run_main(dlid)
        self.assertEqual(code, 0, result)
        self.assertEqual(len(result["results"]), 1)
        return result["results"][0], result

    def basic_state(self):
        self.write("docs/a.md", doc_text(DOC_A, ("Sec One", SEC_1)))
        self.save_info(DOC_A, "docs/a.md", "doc-hash-a")
        self.save_toc("k", [(DOC_A, SEC_1, "Sec One", "sec-hash-1")])


class ResolvedTest(Base):
    def test_document_is_resolved_with_path_and_content_hash(self):
        self.basic_state()
        item, _ = self.one(DOC_A)
        self.assertEqual(
            item,
            {
                "dlid": DOC_A,
                "kind": "document",
                "status": "resolved",
                "path": "docs/a.md",
                "content_hash": "applied-hash",
                "content_hash_state": "recorded",
            },
        )

    def test_section_is_resolved_with_heading_anchor_and_hash(self):
        self.basic_state()
        item, _ = self.one(SEC_1)
        self.assertEqual(
            item,
            {
                "dlid": SEC_1,
                "kind": "section",
                "status": "resolved",
                "path": "docs/a.md",
                "heading": f"Sec One {SEC_1}",
                "anchor": f"sec-one-{SEC_1.lower()}",
                "content_hash": "sec-hash-1",
                "content_hash_state": "recorded",
            },
        )

    def test_results_follow_the_input_order_and_dedupe(self):
        self.basic_state()
        code, result = self.run_main(SEC_1, DOC_A, SEC_1, UNKNOWN)
        self.assertEqual(code, 0)
        self.assertEqual(
            [(r["dlid"], r["status"]) for r in result["results"]],
            [(SEC_1, "resolved"), (DOC_A, "resolved"), (UNKNOWN, "no_record")],
        )


class MovedDocumentTest(Base):
    def test_moved_document_is_not_resolved_until_rebuilt(self):
        """AC-031: 移動後の再構築の前は記録されたパスに無い。再構築後は新しいパスで解決される。"""
        self.basic_state()
        (self.root / "docs" / "b").mkdir()
        shutil.move(self.root / "docs/a.md", self.root / "docs/b/a.md")
        for dlid, kind in ((DOC_A, "document"), (SEC_1, "section")):
            with self.subTest(dlid=dlid):
                item, _ = self.one(dlid)
                self.assertEqual(item["status"], "not_at_recorded_path")
                self.assertEqual(item["kind"], kind)
                self.assertEqual(item["recorded_paths"], ["docs/a.md"])
                self.assertNotIn("path", item)

        self.save_info(DOC_A, "docs/b/a.md", "doc-hash-a")
        for dlid in (DOC_A, SEC_1):
            with self.subTest(rebuilt=dlid):
                item, _ = self.one(dlid)
                self.assertEqual(item["status"], "resolved")
                self.assertEqual(item["path"], "docs/b/a.md")

    def test_dlid_mismatch_at_recorded_path(self):
        self.basic_state()
        self.write("docs/a.md", doc_text(DOC_B, ("Other", SEC_2)))
        for dlid in (DOC_A, SEC_1):
            with self.subTest(dlid=dlid):
                item, _ = self.one(dlid)
                self.assertEqual(item["status"], "not_at_recorded_path")

    def test_other_location_is_not_searched(self):
        self.basic_state()
        (self.root / "docs/a.md").unlink()
        self.write("elsewhere/copy.md", doc_text(DOC_A, ("Sec One", SEC_1)))
        for dlid in (DOC_A, SEC_1):
            with self.subTest(dlid=dlid):
                item, _ = self.one(dlid)
                self.assertEqual(item["status"], "not_at_recorded_path")
                self.assertEqual(item["recorded_paths"], ["docs/a.md"])

    def test_unreadable_file_is_not_at_recorded_path(self):
        self.basic_state()
        (self.root / "docs/a.md").write_bytes(b"\xff\xfe\x00bad\n")
        item, _ = self.one(DOC_A)
        self.assertEqual(item["status"], "not_at_recorded_path")
        (self.root / "docs/a.md").unlink()
        (self.root / "docs/a.md").mkdir()  # ディレクトリは読めない
        item, _ = self.one(SEC_1)
        self.assertEqual(item["status"], "not_at_recorded_path")

    def test_path_outside_the_project_root_is_not_read(self):
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "x.md").write_bytes(doc_text(DOC_A).encode("utf-8"))
        project = self.root / "project"
        project.mkdir()
        self.root, saved = project, self.root
        self.save_info(DOC_A, "../outside/x.md")
        item, _ = self.one(DOC_A)
        self.root = saved
        self.assertEqual(item["status"], "not_at_recorded_path")

    def test_symlink_to_a_file_outside_the_project_root_is_read(self):
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "x.md").write_bytes(doc_text(DOC_A).encode("utf-8"))
        project = self.root / "project"
        (project / "docs").mkdir(parents=True)
        (project / "docs" / "x.md").symlink_to(outside / "x.md")
        self.root, saved = project, self.root
        self.save_info(DOC_A, "docs/x.md")
        item, _ = self.one(DOC_A)
        self.root = saved
        self.assertEqual(item["status"], "resolved")
        self.assertEqual(item["path"], "docs/x.md")


class NoRecordTest(Base):
    def test_unrecorded_dlid(self):
        self.basic_state()
        item, _ = self.one(UNKNOWN)
        self.assertEqual(item, {"dlid": UNKNOWN, "kind": None, "status": "no_record"})

    def test_no_state_directory_means_no_record(self):
        item, _ = self.one(DOC_A)
        self.assertEqual(item["status"], "no_record")
        self.assertFalse((self.root / ".doc-link").exists())

    def test_section_of_a_document_without_confirmed_facts_is_no_record(self):
        # 文書情報はあるが、確定した事実（反映済みハッシュ・セクション）がまだ無い文書
        self.write("docs/a.md", doc_text(DOC_A, ("Sec One", SEC_1)))
        self.save_info(DOC_A, "docs/a.md")
        item, _ = self.one(SEC_1)
        self.assertEqual(item["status"], "no_record")
        item, _ = self.one(DOC_A)
        self.assertEqual(item["status"], "resolved")
        self.assertEqual(item["content_hash_state"], "unavailable")


class ContentHashTest(Base):
    def test_same_section_hash_in_several_records(self):
        self.basic_state()
        self.save_toc("k2", [(DOC_A, SEC_1, "Sec One", "sec-hash-1")])
        item, _ = self.one(SEC_1)
        self.assertEqual(item["content_hash"], "sec-hash-1")
        self.assertEqual(item["content_hash_state"], "recorded")

    def test_section_hash_saved_from_another_key_is_the_one_value(self):
        # 別の[ToC 識別キー]の構築が保存した値が、その文書のただ 1 つの値になる
        self.basic_state()
        self.save_toc("k2", [(DOC_A, SEC_1, "Sec One", "newer-hash")])
        item, _ = self.one(SEC_1)
        self.assertEqual(item["content_hash"], "newer-hash")
        self.assertEqual(item["content_hash_state"], "recorded")

    def test_unavailable_hash(self):
        self.basic_state()
        self.save_toc("k", [(DOC_A, SEC_1, "Sec One", "")], applied_hash="")
        for dlid in (DOC_A, SEC_1):
            with self.subTest(dlid=dlid):
                item, _ = self.one(dlid)
                self.assertEqual(item["status"], "resolved")
                self.assertIsNone(item["content_hash"])
                self.assertEqual(item["content_hash_state"], "unavailable")


class IndependentOfTocTest(Base):
    """解決は、記録された事実だけで決まり、[ToC]の有無・状態に依らない。"""

    def test_resolves_without_any_toc(self):
        self.basic_state()
        shutil.rmtree(self.root / ".doc-link" / "toc")
        for dlid in (DOC_A, SEC_1):
            with self.subTest(dlid=dlid):
                item, _ = self.one(dlid)
                self.assertEqual(item["status"], "resolved")
                self.assertEqual(item["path"], "docs/a.md")

    def test_broken_toc_file_does_not_affect_the_result(self):
        self.basic_state()
        self.write(".doc-link/toc/broken.json", "{broken")
        (self.root / ".doc-link" / "toc" / "dir.json").mkdir()
        for dlid in (DOC_A, SEC_1):
            with self.subTest(dlid=dlid):
                item, _ = self.one(dlid)
                self.assertEqual(item["status"], "resolved")

    def test_section_of_a_document_that_left_every_toc_is_resolved(self):
        # 文書が[確定 ToC]から外れても、記録された事実は残る。文書の DLID と節の DLID は同じに解決される
        self.basic_state()
        self.write("docs/b.md", doc_text(DOC_B, ("Sec Two", SEC_2)))
        self.save_info(DOC_B, "docs/b.md")
        self.save_toc("k", [(DOC_B, SEC_2, "Sec Two", "sec-hash-2")])
        for dlid, expected_path in ((DOC_A, "docs/a.md"), (SEC_1, "docs/a.md")):
            with self.subTest(dlid=dlid):
                item, _ = self.one(dlid)
                self.assertEqual(item["status"], "resolved")
                self.assertEqual(item["path"], expected_path)
        item, _ = self.one(SEC_1)
        self.assertEqual(item["content_hash"], "sec-hash-1")


class MovedSectionCandidatesTest(Base):
    """セクションを別の文書へ移したあと、一部のキーだけを再構築した状態。"""

    def setUp(self):
        super().setUp()
        self.save_info(DOC_A, "docs/a.md")
        self.save_info(DOC_B, "docs/b.md")
        self.save_toc("old", [(DOC_A, SEC_1, "Sec One", "old-hash")])
        self.save_toc("new", [(DOC_B, SEC_1, "Sec One", "new-hash")])

    def test_only_the_matching_candidate_is_resolved(self):
        self.write("docs/a.md", doc_text(DOC_A))
        self.write("docs/b.md", doc_text(DOC_B, ("Sec One", SEC_1)))
        item, _ = self.one(SEC_1)
        self.assertEqual(item["status"], "resolved")
        self.assertEqual(item["path"], "docs/b.md")
        self.assertEqual(item["content_hash"], "new-hash")
        self.assertEqual(item["content_hash_state"], "recorded")

    def test_no_match_lists_all_recorded_paths(self):
        self.write("docs/a.md", doc_text(DOC_A))
        self.write("docs/b.md", doc_text(DOC_B))
        item, _ = self.one(SEC_1)
        self.assertEqual(item["status"], "not_at_recorded_path")
        self.assertEqual(sorted(item["recorded_paths"]), ["docs/a.md", "docs/b.md"])


class FailureTest(Base):
    def test_broken_state_is_a_failure_not_no_record(self):
        self.basic_state()
        relative = ".doc-link/documents/" + state_store.encode_name(UNKNOWN) + ".json"
        self.write(relative, "{broken")
        before = self.snapshot()
        code, result = self.run_main(UNKNOWN)
        self.assertEqual(code, 1)
        self.assertIn("corrupt", result["errors"][0])
        self.assertIn(Path(relative).name, result["errors"][0])
        self.assertEqual(self.snapshot(), before)

    def test_unreadable_state_is_a_failure(self):
        self.basic_state()
        (self.root / ".doc-link" / "documents" / "dir.json").mkdir()
        code, result = self.run_main(DOC_A)
        self.assertEqual(code, 1)
        self.assertIn("unreadable", result["errors"][0])

    def test_unrecognized_dlid_is_rejected(self):
        self.basic_state()
        for args in (("DLID-short",), (DOC_A, "not-a-dlid"), ("DLID-0123456789AB",)):
            with self.subTest(args=args):
                code, result = self.run_main(*args)
                self.assertEqual(code, 1)
                self.assertIn("として認識できない値", "".join(result["errors"]))
                self.assertNotIn("results", result)

    def test_no_dlid_is_rejected(self):
        code, result = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("1 つも渡されていない", "".join(result["errors"]))

    def test_unknown_option_exits_2(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as caught:
                resolve_dlid.main(["--unknown", DOC_A])
        self.assertEqual(caught.exception.code, 2)


class ReadOnlyTest(Base):
    def test_documents_and_state_are_unchanged(self):
        self.basic_state()
        self.write(".doc-link/note.txt", "state")
        (self.root / "docs/gone.md").parent.mkdir(exist_ok=True)
        self.save_info(DOC_B, "docs/gone.md")
        before = self.saved_files()
        code, result = self.run_main(DOC_A, SEC_1, DOC_B, UNKNOWN)
        self.assertEqual(code, 0)
        self.assertEqual(
            [r["status"] for r in result["results"]],
            ["resolved", "resolved", "not_at_recorded_path", "no_record"],
        )
        self.assertEqual(self.saved_files(), before)
        self.assertEqual(len(self.work_files()), 1)  # 書くのは結果ファイルだけ


class ResultFileTest(Base):
    """AC-068: 結果の全件を、標準出力と同じ内容でファイルにも書く。"""

    def directory(self):
        return self.root / ".temp" / "doc-link" / "resolve-dlid"

    def test_the_file_has_the_same_content_as_the_output(self):
        self.basic_state()
        for args in ((DOC_A, SEC_1, UNKNOWN), (UNKNOWN,)):
            with self.subTest(args=args):
                code, result = self.run_main(*args)
                self.assertEqual(code, 0)
                self.assertEqual(len(result["results"]), len(args))
                self.assertEqual(result["warnings"], [])
                path = self.assert_result_file(result)
                self.assertEqual(path.parent, self.directory())

    def test_the_next_call_keeps_the_previous_file(self):
        self.basic_state()
        first = self.run_main(DOC_A)[1]
        second = self.run_main(SEC_1)[1]
        self.assertNotEqual(first["detail_path"], second["detail_path"])
        self.assert_result_file(first)
        self.assert_result_file(second)

    def test_an_unwritable_place_does_not_stop_the_resolution(self):
        self.basic_state()
        self.write(".temp/doc-link/resolve-dlid", "not a directory")
        code, result = self.run_main(DOC_A)
        self.assertEqual(code, 0)
        self.assertEqual(result["results"][0]["status"], "resolved")
        self.assertIsNone(result["detail_path"])
        self.assertEqual(len(result["warnings"]), 1)
        self.assertIn("結果ファイルを書けない", result["warnings"][0])

    def test_a_failure_writes_no_file(self):
        self.basic_state()
        self.assertEqual(self.run_main("not-a-dlid")[0], 1)
        (self.root / ".doc-link" / "documents" / "dir.json").mkdir()
        self.assertEqual(self.run_main(DOC_A)[0], 1)
        self.assertEqual(self.work_files(), [])


@unittest.skipUnless(shutil.which("uv"), "uv が使えない環境では実行しない")
class EntryScriptWithUvTest(Base):
    SCRIPT = SKILL_SCRIPTS_DIR / "resolve_dlid.py"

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

    def test_exits_0_with_json_and_writes_only_the_result_file(self):
        self.basic_state()
        before = self.saved_files()
        completed = self.uv_run("--project-root", str(self.root), DOC_A, SEC_1, UNKNOWN)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        output = json.loads(completed.stdout)
        self.assert_result_file(output)
        results = output["results"]
        self.assertEqual(
            [r["status"] for r in results], ["resolved", "resolved", "no_record"]
        )
        self.assertEqual(results[0]["content_hash"], "applied-hash")
        self.assertEqual(results[1]["content_hash"], "sec-hash-1")
        self.assertEqual(self.saved_files(), before)

    def test_invalid_dlid_exits_1(self):
        completed = self.uv_run("--project-root", str(self.root), "bad")
        self.assertEqual(completed.returncode, 1)
        self.assertIn(
            "として認識できない値", "".join(json.loads(completed.stdout)["errors"])
        )

    def test_invalid_argument_exits_2(self):
        self.assertEqual(self.uv_run("--unknown").returncode, 2)


if __name__ == "__main__":
    unittest.main()
