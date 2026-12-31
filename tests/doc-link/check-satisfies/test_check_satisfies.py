"""`check_satisfies`（対応の照会の入口 script）のテスト。REQ-009「対応の照会」、DES-019 §10.1・§10.5。"""

import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parents[3] / "plugins" / "doc-link"
sys.path.insert(0, str(PLUGIN / "skills" / "check-satisfies" / "scripts"))
sys.path.insert(0, str(PLUGIN / "scripts"))

import check_satisfies as entry  # noqa: E402
from named_documents import MAX_DOCUMENTS  # noqa: E402
from satisfies_trace import ERROR_KINDS  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_support import ProjectTestCase, read_detail, run_json  # noqa: E402

REQ, DESIGN = "dl-00000a", "dl-00000d"
R0, R1, R2 = "dl-aaaaa0", "dl-aaaaa1", "dl-aaaaa2"
D0, D1, D2 = "dl-ddddd0", "dl-ddddd1", "dl-ddddd2"
GONE = "dl-zzzzzz"

REQUIREMENT_TEXT = f"""---
doc_link_id: {REQ}
---

# 要件<!-- {R0} -->

## 一<!-- {R1} -->

本文

## 二<!-- {R2} -->
"""
DESIGN_TEXT = f"""---
doc_link_id: {DESIGN}
---

# 設計<!-- {D0} -->

## 甲<!-- {D1} -->

<!-- satisfies: {R1}(000000) {R0} {GONE} -->

## 乙<!-- {D2} -->

<!-- satisfies: 要件 -->
"""


class Base(ProjectTestCase):
    def setUp(self):
        super().setUp()
        self.root = self.root.resolve()
        self.write("docs/req.md", REQUIREMENT_TEXT)
        self.write("docs/design.md", DESIGN_TEXT)

    def run_main(self, *args):
        """（終了コード、標準出力の JSON、結果ファイルの JSON または None）を返す。"""
        code, result = run_json(entry.main, ["--project-root", str(self.root), *args])
        return code, result, read_detail(result)

    def query(self, *documents):
        code, result, detail = self.run_main("--documents", *documents)
        self.assertEqual(code, 0)
        return result, detail


class ResultTest(Base):
    def test_the_counts_and_the_arrays(self):
        result, detail = self.query("docs/req.md", "docs/design.md", "docs/none.md")
        self.assertEqual(
            result["summary"],
            {
                "documents": 2,
                "sections": 6,
                "changed": 1,
                "unconfirmed": 1,
                "errors": 2,
                "errors_by_kind": dict.fromkeys(ERROR_KINDS, 0)
                | {"not_found": 1, "invalid_format": 1},
                "without_satisfies": 5,
                "unsatisfied": 4,
                "unexamined_documents": 1,
                "unexamined_by_reason": {
                    "not_found": 1,
                    "unresolved_id": 0,
                    "not_project_markdown": 0,
                    "unreadable": 0,
                },
                "unsearched_documents": 0,
            },
        )
        self.assertEqual(
            set(detail),
            {
                "documents",
                "changed",
                "unconfirmed",
                "errors",
                "unexamined_documents",
                "unsearched_documents",
            },
        )
        for name in ("documents", "changed", "unconfirmed", "errors"):
            with self.subTest(name=name):
                self.assertEqual(len(detail[name]), result["summary"][name])
        self.assertEqual(
            [document["path"] for document in detail["documents"]],
            ["docs/req.md", "docs/design.md"],
        )

    def test_stdout_has_only_counts(self):
        result, _detail = self.query("docs/req.md", "docs/design.md")
        self.assertEqual(
            set(result), {"summary", "warnings", "checked_at", "detail_path"}
        )
        self.assertEqual(result["warnings"], [])
        for dlid in (R1, D1, GONE):
            self.assertNotIn(dlid, json.dumps(result))

    def test_an_id_and_a_path_give_the_same_result(self):
        by_path, path_detail = self.query("docs/req.md", "docs/design.md")
        by_id, id_detail = self.query(REQ, DESIGN)
        self.assertEqual(by_id["summary"], by_path["summary"])
        for detail in (path_detail, id_detail):
            for document in detail["documents"]:
                document.pop("requested")
        self.assertEqual(id_detail, path_detail)

    def test_the_same_document_is_returned_once(self):
        os.symlink(self.root / "docs/req.md", self.root / "docs/link.md")
        values = ["docs/link.md", REQ, "docs/req.md"]
        result, detail = self.query(*values)
        self.assertEqual(result["summary"]["documents"], 1)
        (document,) = detail["documents"]
        self.assertEqual(
            (document["path"], document["requested"]), ("docs/link.md", values)
        )


class UnexaminedTest(Base):
    def test_the_reasons_are_returned_with_the_rest(self):
        self.write("docs/bad.md", b"\xff\xfe")
        self.write("docs/plain.txt", "x")
        self.write("vendor/v.md", "# v\n")
        result, detail = self.query(
            "docs/none.md",
            GONE,
            R1,
            "vendor/v.md",
            "docs/plain.txt",
            "docs/bad.md",
            REQ,
        )
        self.assertEqual(
            {i["requested"]: i["reason"] for i in detail["unexamined_documents"]},
            {
                "docs/none.md": "not_found",
                GONE: "unresolved_id",
                R1: "unresolved_id",
                "vendor/v.md": "not_project_markdown",
                "docs/plain.txt": "not_project_markdown",
                "docs/bad.md": "unreadable",
            },
        )
        self.assertTrue(all(i["message"] for i in detail["unexamined_documents"]))
        self.assertEqual([d["path"] for d in detail["documents"]], ["docs/req.md"])
        # 節を探すときに読めなかった文書としても、警告する
        self.assertEqual(result["summary"]["unsearched_documents"], 1)
        self.assertEqual(detail["unsearched_documents"][0]["path"], "docs/bad.md")
        self.assertEqual(len(result["warnings"]), 1)


class RequestTest(Base):
    def assertRejected(self, needle, *args):
        with mock.patch.object(entry, "SectionLookup") as lookup:
            code, result, _detail = self.run_main(*args)
        self.assertEqual((code, set(result)), (1, {"errors"}))
        self.assertIn(needle, "\n".join(result["errors"]))
        lookup.assert_not_called()  # 文書を読まない
        self.assertFalse((self.root / ".temp").exists())

    def test_a_file_adds_to_the_arguments(self):
        self.write("d.json", json.dumps([DESIGN, "docs/req.md"]))
        _code, _result, detail = self.run_main(
            "--documents", "docs/req.md", "--documents-file", str(self.root / "d.json")
        )
        self.assertEqual(
            [d["path"] for d in detail["documents"]], ["docs/req.md", "docs/design.md"]
        )

    def test_over_the_limit_reads_nothing(self):
        values = [f"docs/{number}.md" for number in range(MAX_DOCUMENTS + 1)]
        self.assertRejected(f"{MAX_DOCUMENTS} 件まで", "--documents", *values)
        result, _detail = self.query(*values[:-1], values[0])
        self.assertEqual(result["summary"]["unexamined_documents"], MAX_DOCUMENTS)

    def test_what_cannot_be_accepted(self):
        self.write("empty.json", "[]")
        self.write("object.json", "{}")
        file = "--documents-file"
        self.assertRejected("1 つも指定されていない")
        self.assertRejected(
            "1 つも指定されていない", file, str(self.root / "empty.json")
        )
        self.assertRejected(file, file, str(self.root / "object.json"))
        self.assertRejected("別々の引数", "--documents", REQ, "--key specs")
        self.write(".doc-link/config.json", '{"symlinks": "maybe"}')
        self.assertRejected("symlinks", "--documents", REQ)


class FileTest(Base):
    def test_each_call_keeps_the_previous_result_file(self):
        first, _detail = self.query(REQ)
        before = Path(first["detail_path"]).read_bytes()
        second, _detail = self.query(DESIGN)
        self.assertNotEqual(first["detail_path"], second["detail_path"])
        self.assertEqual(Path(first["detail_path"]).read_bytes(), before)

    def test_a_result_file_that_cannot_be_written_is_a_failure(self):
        self.write(".temp/doc-link/check-satisfies", "not a directory")
        code, result, _detail = self.run_main("--documents", REQ)
        self.assertEqual((code, set(result)), (1, {"errors"}))

    def test_a_project_without_an_index_is_not_changed(self):
        before = self.saved_files()
        result, _detail = self.query(REQ, "docs/design.md")
        self.assertEqual(result["summary"]["documents"], 2)
        self.assertEqual(self.saved_files(), before)
        self.assertFalse((self.root / ".doc-link").exists())
        (written,) = self.work_files()
        self.assertTrue(written.startswith(".temp/doc-link/check-satisfies/detail-"))

    def test_broken_records_are_neither_used_nor_changed(self):
        _result, expected = self.query(REQ, DESIGN)
        for path in ("documents/x.json", "scopes/k.json", "toc/k.json"):
            self.write(f".doc-link/{path}", "{")
        before = self.saved_files()
        _result, detail = self.query(REQ, DESIGN)
        self.assertEqual(detail, expected)
        self.assertEqual(self.saved_files(), before)


if __name__ == "__main__":
    unittest.main()
