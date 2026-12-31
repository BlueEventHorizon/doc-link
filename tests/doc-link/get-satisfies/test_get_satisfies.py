"""`get_satisfies`（満たす先の照会の入口 script）のテスト。REQ-009「満たす先の照会」、DES-019 §10.1・§10.3。"""

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parents[3] / "plugins" / "doc-link"
sys.path.insert(0, str(PLUGIN / "skills" / "get-satisfies" / "scripts"))
sys.path.insert(0, str(PLUGIN / "scripts"))

import get_satisfies as entry  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_support import ProjectTestCase, read_detail, run_json  # noqa: E402

DOC = "dl-00000d"
TWO = "dl-000002"
NONE = "dl-000000"
CHILD = "dl-0000c0"
MULTIPLE = "dl-0000e1"
MISPLACED = "dl-0000e2"
INVALID = "dl-0000e3"
TWICE = "dl-0000dd"
GONE = "dl-zzzzzz"
REQ_1 = "dl-aaaaa1"
REQ_2 = "DLID-0123456789ab"

DESIGN = f"""---
doc_link_id: {DOC}
---

# 設計<!-- {NONE} -->

## 二つ<!-- {TWO} -->

<!-- satisfies: {REQ_2}(72167b) {REQ_1} -->

本文

### 子<!-- {CHILD} -->

<!-- satisfies: {TWO} -->

## 重ね<!-- {MULTIPLE} -->

<!-- satisfies: {REQ_1} -->

<!-- satisfies: {REQ_2} -->

## 離れ<!-- {MISPLACED} -->

本文

<!-- satisfies: {REQ_1} -->

## 書式<!-- {INVALID} -->

<!-- satisfies: 要件 -->

## 一<!-- {TWICE} -->
"""


class Base(ProjectTestCase):
    def setUp(self):
        super().setUp()
        self.root = self.root.resolve()
        self.write("docs/design.md", DESIGN)
        self.write("docs/other.md", f"# 二<!-- {TWICE} -->\n")

    def run_main(self, *args):
        """（終了コード、標準出力の JSON、結果ファイルの JSON または None）を返す。"""
        code, result = run_json(entry.main, ["--project-root", str(self.root), *args])
        return code, result, read_detail(result)

    def query(self, *sections):
        code, result, detail = self.run_main("--sections", *sections)
        self.assertEqual(code, 0)
        return result, detail


class ResultTest(Base):
    def test_every_section_has_its_result_in_the_given_order(self):
        given = [GONE, TWO, TWICE, NONE, DOC, MULTIPLE, CHILD, MISPLACED, INVALID]
        result, detail = self.query(*given)
        self.assertEqual(
            [(r["section_id"], r["satisfies"], r["reason"]) for r in result["results"]],
            [
                (GONE, None, "not_found"),
                (TWO, [REQ_2, REQ_1], None),  # 書かれた順。実在するかは確かめない
                (TWICE, None, "duplicated"),
                (NONE, [], None),  # 子の節の宣言は数えない
                (DOC, None, "not_section"),
                (MULTIPLE, None, "multiple"),
                (CHILD, [TWO], None),
                (MISPLACED, None, "misplaced"),
                (INVALID, None, "invalid_format"),
            ],
        )
        self.assertEqual(
            result["summary"],
            {
                "sections": 9,
                "without_satisfies": 1,
                "unresolved": 6,
                "unsearched_documents": 0,
            },
        )
        self.assertEqual(
            [
                {name: item[name] for name in ("section_id", "satisfies", "reason")}
                for item in detail["results"]
            ],
            result["results"],
        )

    def test_the_detail_has_the_path_the_line_and_the_records(self):
        _result, detail = self.query(TWO, NONE)
        self.assertEqual(
            detail["results"],
            [
                {
                    "section_id": TWO,
                    "satisfies": [REQ_2, REQ_1],
                    "reason": None,
                    "path": "docs/design.md",
                    "line": DESIGN.splitlines().index(
                        f"<!-- satisfies: {REQ_2}(72167b) {REQ_1} -->"
                    )
                    + 1,
                    "records": {REQ_2: "72167b", REQ_1: None},
                    "message": None,
                },
                {
                    "section_id": NONE,
                    "satisfies": [],
                    "reason": None,
                    "path": "docs/design.md",
                    "line": None,
                    "records": {},
                    "message": None,
                },
            ],
        )

    def test_the_detail_explains_why_a_section_has_no_result(self):
        _result, detail = self.query(GONE, TWICE, DOC, MULTIPLE, MISPLACED, INVALID)
        lines = DESIGN.splitlines()
        design = "docs/design.md"
        for item, path, needles in zip(
            detail["results"],
            [None, None, design, design, design, design],
            [
                [GONE],
                [f"{design}:{len(lines)}", "docs/other.md:1"],  # すべての箇所
                ["文書 ID"],
                [f"{lines.index(f'<!-- satisfies: {REQ_2} -->') + 1} 行目", REQ_2],
                ["行目", f"<!-- satisfies: {REQ_1} -->"],
                [
                    f"{lines.index('<!-- satisfies: 要件 -->') + 1} 行目",
                    "<!-- satisfies: 要件 -->",
                ],
            ],
            strict=True,
        ):
            with self.subTest(section_id=item["section_id"]):
                self.assertEqual(item["path"], path)
                self.assertIsNone(item["line"])
                self.assertIsNone(item["records"])
                for needle in needles:
                    self.assertIn(needle, item["message"])

    def test_stdout_does_not_have_the_items_of_the_detail(self):
        result, _detail = self.query(TWO)
        self.assertEqual(
            set(result),
            {"results", "summary", "warnings", "checked_at", "detail_path"},
        )
        self.assertEqual(set(result["results"][0]), set(entry.SUMMARY_FIELDS))
        self.assertEqual(result["warnings"], [])

    def test_a_value_that_is_not_a_dlid_is_not_found(self):
        result, _detail = self.query("docs/design.md", "")
        self.assertEqual([r["reason"] for r in result["results"]], ["not_found"] * 2)


class RequestTest(Base):
    def test_a_file_gives_the_same_result_as_the_arguments(self):
        sections = [TWO, GONE, NONE]
        self.write("s.json", json.dumps(sections))
        by_argument, detail = self.query(*sections)
        code, by_file, file_detail = self.run_main(
            "--sections-file", str(self.root / "s.json")
        )
        self.assertEqual(code, 0)
        self.assertEqual(by_file["results"], by_argument["results"])
        self.assertEqual(file_detail, detail)

    def test_a_repeated_value_is_used_once(self):
        self.write("s.json", json.dumps([NONE, TWO]))
        _code, result, _detail = self.run_main(
            "--sections", TWO, CHILD, TWO, "--sections-file", str(self.root / "s.json")
        )
        self.assertEqual(
            [r["section_id"] for r in result["results"]], [TWO, CHILD, NONE]
        )

    def assertRejected(self, needle, *args):
        with mock.patch.object(entry, "SectionLookup") as lookup:
            code, result, _detail = self.run_main(*args)
        self.assertEqual(code, 1)
        self.assertEqual(set(result), {"errors"})
        self.assertIn(needle, "\n".join(result["errors"]))
        lookup.assert_not_called()  # 文書を読まない
        self.assertFalse((self.root / ".temp").exists())

    def test_no_section_is_rejected(self):
        self.write("empty.json", "[]")
        self.assertRejected("1 つも指定されていない")
        self.assertRejected(
            "1 つも指定されていない", "--sections-file", str(self.root / "empty.json")
        )

    def test_a_file_that_is_not_an_array_is_rejected(self):
        self.write("object.json", "{}")
        for name in ("object.json", "none.json"):
            with self.subTest(name=name):
                self.assertRejected(
                    "--sections-file", "--sections-file", str(self.root / name)
                )

    def test_a_joined_option_is_explained(self):
        self.assertRejected("別々の引数", "--sections", TWO, "--key specs")

    def test_an_unusable_symlinks_setting(self):
        self.write(".doc-link/config.json", '{"symlinks": "maybe"}')
        self.assertRejected("symlinks", "--sections", TWO)


class UnreadableTest(Base):
    def test_a_document_that_cannot_be_read_is_warned(self):
        self.write("docs/bad.md", b"\xff\xfe")
        result, detail = self.query(GONE, TWO)
        self.assertEqual(result["summary"]["unsearched_documents"], 1)
        self.assertEqual(
            [entry["path"] for entry in detail["unsearched_documents"]],
            ["docs/bad.md"],
        )
        (warning,) = result["warnings"]
        self.assertIn("見つからない", warning)
        self.assertEqual(result["results"][1]["satisfies"], [REQ_2, REQ_1])


class FileTest(Base):
    def test_each_call_keeps_the_previous_result_file(self):
        first, _detail = self.query(TWO)
        before = Path(first["detail_path"]).read_bytes()
        second, _detail = self.query(TWO)
        self.assertNotEqual(first["detail_path"], second["detail_path"])
        self.assertEqual(Path(first["detail_path"]).read_bytes(), before)
        self.assertTrue(Path(first["detail_path"]).is_absolute())

    def test_a_result_file_that_cannot_be_written_is_a_failure(self):
        self.write(".temp/doc-link/get-satisfies", "not a directory")
        code, result, _detail = self.run_main("--sections", TWO)
        self.assertEqual((code, set(result)), (1, {"errors"}))

    def test_a_project_without_an_index_is_not_changed(self):
        before = self.saved_files()
        result, _detail = self.query(TWO, GONE)
        self.assertEqual(result["results"][0]["satisfies"], [REQ_2, REQ_1])
        self.assertEqual(self.saved_files(), before)
        self.assertFalse((self.root / ".doc-link").exists())
        (written,) = self.work_files()
        self.assertTrue(written.startswith(".temp/doc-link/get-satisfies/detail-"))

    def test_broken_records_are_neither_used_nor_changed(self):
        expected, _detail = self.query(TWO, GONE)
        for path in ("documents/x.json", "scopes/k.json", "toc/k.json"):
            self.write(f".doc-link/{path}", "{")
        before = self.saved_files()
        result, _detail = self.query(TWO, GONE)
        self.assertEqual(result["results"], expected["results"])
        self.assertEqual(self.saved_files(), before)


if __name__ == "__main__":
    unittest.main()
