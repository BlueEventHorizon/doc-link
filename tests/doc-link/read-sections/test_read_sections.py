"""`read_sections`（節の内容の取り出しの入口 script）のテスト。REQ-009「節の内容の取り出し」、DES-019 §10.1・§10.4。"""

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parents[3] / "plugins" / "doc-link"
sys.path.insert(0, str(PLUGIN / "skills" / "read-sections" / "scripts"))
sys.path.insert(0, str(PLUGIN / "scripts"))

import read_sections as entry  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_support import ProjectTestCase, read_detail, run_json  # noqa: E402

REQ_DOC = "dl-00000a"
REQ_1 = "dl-aaaaa1"
REQ_11 = "dl-aaaa11"
REQ_2 = "dl-aaaaa2"
DES_1 = "dl-ddddd1"
DES_2 = "dl-ddddd2"
DES_3 = "dl-ddddd3"
TWICE = "dl-0000dd"
GONE = "dl-zzzzzz"

HEAD = f"---\ndoc_link_id: {REQ_DOC}\n---\n\n"
PART_11 = f"### 子<!-- {REQ_11} -->\n\n  子の本文  \n\n"
PART_1 = f"## 要件1<!-- {REQ_1} -->\n\n<!-- memo -->\n本文\n\n" + PART_11
PART_2 = f"## 要件2<!-- {REQ_2} -->\n\n本文\n"
REQUIREMENT = HEAD + PART_1 + PART_2

DESIGN = f"""## 設計1<!-- {DES_1} -->

<!-- satisfies: {REQ_2}(72167b) {REQ_1} -->

## 設計2<!-- {DES_2} -->

<!-- satisfies: {REQ_1} {DES_1} -->

## 設計3<!-- {DES_3} -->
"""


class Base(ProjectTestCase):
    def setUp(self):
        super().setUp()
        self.root = self.root.resolve()
        self.write("docs/req.md", REQUIREMENT)
        self.write("docs/des.md", DESIGN)

    def run_main(self, *args):
        """（終了コード、標準出力の JSON、結果ファイルの JSON または None）を返す。"""
        code, result = run_json(entry.main, ["--project-root", str(self.root), *args])
        return code, result, read_detail(result)

    def read(self, *args):
        code, result, detail = self.run_main("--dlids", *args)
        self.assertEqual(code, 0)
        return result, detail


class NamedTest(Base):
    """渡した[DLID]が指す節と文書の取り出し。"""

    def test_a_section_has_its_place_and_its_text(self):
        result, detail = self.read(REQ_1)
        self.assertEqual(result["paths"], ["docs/req.md"])
        self.assertEqual(
            detail["items"],
            [
                {
                    "dlid": REQ_1,
                    "kind": "section",
                    "path": "docs/req.md",
                    "heading": "要件1",
                    "start_line": 5,
                    "end_line": 13,
                    "content": PART_1,  # 子の節とコメントを含む。空白も整えない
                }
            ],
        )

    def test_a_document_id_gives_the_whole_document(self):
        _result, detail = self.read(REQ_DOC)
        (item,) = detail["items"]
        self.assertEqual((item["kind"], item["heading"]), ("document", None))
        self.assertEqual(
            (item["start_line"], item["end_line"]), (1, REQUIREMENT.count("\n"))
        )
        self.assertEqual(item["content"], REQUIREMENT)

    def test_the_text_is_the_same_as_the_lines_of_the_file(self):
        for line_end in ("\n", "\r\n"):
            data = REQUIREMENT.replace("\n", line_end).removesuffix(line_end)
            self.write("docs/req.md", data)
            _result, detail = self.read(REQ_1, REQ_11, REQ_2, REQ_DOC)
            lines = data.encode("utf-8").splitlines(keepends=True)
            self.assertEqual(len(detail["items"]), 4)
            for item in detail["items"]:
                with self.subTest(line_end=line_end, dlid=item["dlid"]):
                    self.assertEqual(
                        item["content"].encode("utf-8"),
                        b"".join(lines[item["start_line"] - 1 : item["end_line"]]),
                    )

    def test_paths_have_no_duplicates_and_follow_the_items(self):
        result, detail = self.read(DES_1, REQ_2, DES_2, REQ_1)
        self.assertEqual(result["paths"], ["docs/des.md", "docs/req.md"])
        self.assertEqual(
            [item["dlid"] for item in detail["items"]], [DES_1, REQ_2, DES_2, REQ_1]
        )
        self.assertNotIn("satisfied_by", detail["items"][0])

    def test_what_cannot_be_read_does_not_drop_the_rest(self):
        self.write("docs/x.md", f"# 一<!-- {TWICE} -->\n\n# 二<!-- {TWICE} -->\n")
        result, detail = self.read(GONE, REQ_2, TWICE, "docs/req.md")
        self.assertEqual(
            result["unresolved"],
            [
                {"dlid": GONE, "reason": "not_found"},
                {"dlid": TWICE, "reason": "duplicated"},
                {"dlid": "docs/req.md", "reason": "not_found"},
            ],
        )
        self.assertEqual(
            result["summary"], {"items": 1, "unresolved": 3, "unsearched_documents": 0}
        )
        self.assertEqual([item["dlid"] for item in detail["items"]], [REQ_2])
        self.assertIn(GONE, detail["unresolved"][0]["message"])
        for place in ("docs/x.md:1", "docs/x.md:3"):
            self.assertIn(place, detail["unresolved"][1]["message"])

    def test_paths_only_leaves_out_the_text(self):
        full, full_detail = self.read(REQ_1, DES_1)
        result, detail = self.read(REQ_1, DES_1, "--paths-only")
        self.assertEqual(result["paths"], full["paths"])
        for item in full_detail["items"]:
            del item["content"]
        self.assertEqual(detail, full_detail)

    def test_stdout_does_not_have_the_text(self):
        result, _detail = self.read(REQ_1)
        self.assertEqual(
            set(result),
            {
                "paths",
                "unresolved",
                "summary",
                "warnings",
                "checked_at",
                "detail_path",
            },
        )
        self.assertNotIn("本文", json.dumps(result, ensure_ascii=False))
        self.assertEqual(result["warnings"], [])


class SatisfiedTest(Base):
    """渡した節の、[満たす先]の取り出し。"""

    def satisfied(self, *dlids):
        return self.read(*dlids, "--satisfied")

    def test_the_same_target_is_one_item_with_every_given_section(self):
        result, detail = self.satisfied(DES_2, DES_3, DES_1)
        self.assertEqual(
            [(item["dlid"], item["satisfied_by"]) for item in detail["items"]],
            [(REQ_1, [DES_2, DES_1]), (DES_1, [DES_2]), (REQ_2, [DES_1])],
        )
        self.assertEqual(detail["items"][0]["content"], PART_1)
        # 同じ文書の別の節（DES_1）も、満たす先になる
        self.assertEqual(result["paths"], ["docs/req.md", "docs/des.md"])
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(
            result["summary"],
            {
                "items": 3,
                "unresolved": 0,
                "without_satisfies": 1,
                "unsearched_documents": 0,
            },
        )
        self.assertEqual(set(detail), {"items", "unresolved", "unsearched_documents"})

    def test_paths_only_with_the_targets(self):
        _result, detail = self.read(DES_1, "--satisfied", "--paths-only")
        for item in detail["items"]:
            self.assertNotIn("content", item)
            self.assertEqual(item["satisfied_by"], [DES_1])

    def test_a_target_that_cannot_be_read_names_the_sections(self):
        self.write("docs/x.md", f"# 一<!-- {TWICE} -->\n\n# 二<!-- {TWICE} -->\n")
        self.write(
            "docs/des.md",
            f"# A<!-- {DES_1} -->\n\n<!-- satisfies: {GONE} {REQ_DOC} {REQ_2} -->\n\n"
            f"# B<!-- {DES_2} -->\n\n<!-- satisfies: {TWICE} {GONE} -->\n",
        )
        result, detail = self.satisfied(DES_1, DES_2)
        self.assertEqual(
            [
                (entry["dlid"], entry["reason"], entry["satisfied_by"])
                for entry in detail["unresolved"]
            ],
            [
                (GONE, "not_found", [DES_1, DES_2]),
                (REQ_DOC, "document_id", [DES_1]),
                (TWICE, "duplicated", [DES_2]),
            ],
        )
        self.assertEqual(
            result["unresolved"],
            [
                {"dlid": entry["dlid"], "reason": entry["reason"]}
                for entry in detail["unresolved"]
            ],
        )
        self.assertIn("docs/req.md", detail["unresolved"][1]["message"])
        self.assertEqual([item["dlid"] for item in detail["items"]], [REQ_2])

    def test_a_given_section_whose_targets_cannot_be_decided(self):
        ok = f"<!-- satisfies: {REQ_1} -->"
        for body, reason, needles in (
            (f"{ok}\n\n{ok}\n", "multiple", ["5 行目", ok]),
            (f"本文\n\n{ok}\n", "misplaced", ["5 行目", ok]),
            (
                "<!-- satisfies: 要件 -->\n",
                "invalid_format",
                ["3 行目", "<!-- satisfies: 要件 -->"],
            ),
        ):
            self.write("docs/des.md", f"# A<!-- {DES_1} -->\n\n{body}")
            with self.subTest(reason=reason):
                result, detail = self.satisfied(DES_1, REQ_2)
                self.assertEqual(
                    result["unresolved"], [{"dlid": DES_1, "reason": reason}]
                )
                self.assertEqual(result["paths"], [])
                self.assertEqual(result["summary"]["without_satisfies"], 1)
                (entry_,) = detail["unresolved"]
                self.assertEqual(entry_["satisfied_by"], [])
                for needle in needles:
                    self.assertIn(needle, entry_["message"])

    def test_a_given_document_id_or_an_unknown_dlid(self):
        result, _detail = self.satisfied(REQ_DOC, GONE, DES_1)
        self.assertEqual(
            result["unresolved"],
            [
                {"dlid": REQ_DOC, "reason": "not_section"},
                {"dlid": GONE, "reason": "not_found"},
            ],
        )
        self.assertEqual(result["summary"]["items"], 2)


class RequestTest(Base):
    def test_a_file_gives_the_same_result_as_the_arguments(self):
        dlids = [REQ_1, GONE, DES_1]
        self.write("d.json", json.dumps(dlids))
        for options in ([], ["--satisfied"]):
            with self.subTest(options=options):
                by_argument, detail = self.read(*dlids, *options)
                code, by_file, file_detail = self.run_main(
                    "--dlids-file", str(self.root / "d.json"), *options
                )
                self.assertEqual(code, 0)
                self.assertEqual(by_file["paths"], by_argument["paths"])
                self.assertEqual(file_detail, detail)

    def test_a_repeated_value_is_used_once(self):
        self.write("d.json", json.dumps([REQ_2, REQ_1]))
        _result, detail = self.read(
            REQ_1, GONE, REQ_1, GONE, "--dlids-file", str(self.root / "d.json")
        )
        self.assertEqual([item["dlid"] for item in detail["items"]], [REQ_1, REQ_2])
        self.assertEqual(len(detail["unresolved"]), 1)

    def assertRejected(self, needle, *args):
        with mock.patch.object(entry, "SectionLookup") as lookup:
            code, result, _detail = self.run_main(*args)
        self.assertEqual(code, 1)
        self.assertEqual(set(result), {"errors"})
        self.assertIn(needle, "\n".join(result["errors"]))
        lookup.assert_not_called()  # 文書を読まない
        self.assertFalse((self.root / ".temp").exists())

    def test_no_dlid_is_rejected(self):
        self.write("empty.json", "[]")
        self.assertRejected("1 つも指定されていない", "--satisfied")
        self.assertRejected(
            "1 つも指定されていない", "--dlids-file", str(self.root / "empty.json")
        )

    def test_a_file_that_is_not_an_array_is_rejected(self):
        self.write("object.json", "{}")
        for name in ("object.json", "none.json"):
            with self.subTest(name=name):
                self.assertRejected(
                    "--dlids-file", "--dlids-file", str(self.root / name)
                )

    def test_a_joined_option_is_explained(self):
        self.assertRejected("別々の引数", "--dlids", REQ_1, "--key specs")

    def test_an_unusable_symlinks_setting(self):
        self.write(".doc-link/config.json", '{"symlinks": "maybe"}')
        self.assertRejected("symlinks", "--dlids", REQ_1)


class UnreadableTest(Base):
    def test_a_document_that_cannot_be_read_is_warned(self):
        self.write("docs/bad.md", b"\xff\xfe")
        result, detail = self.read(GONE, REQ_1)
        self.assertEqual(result["summary"]["unsearched_documents"], 1)
        self.assertEqual(
            [item["path"] for item in detail["unsearched_documents"]], ["docs/bad.md"]
        )
        (warning,) = result["warnings"]
        self.assertIn("見つからない", warning)
        self.assertEqual(result["paths"], ["docs/req.md"])


class FileTest(Base):
    def test_each_call_keeps_the_previous_result_file(self):
        first, _detail = self.read(REQ_1)
        before = Path(first["detail_path"]).read_bytes()
        second, _detail = self.read(REQ_1)
        self.assertNotEqual(first["detail_path"], second["detail_path"])
        self.assertEqual(Path(first["detail_path"]).read_bytes(), before)
        self.assertTrue(Path(first["detail_path"]).is_absolute())

    def test_a_result_file_that_cannot_be_written_is_a_failure(self):
        self.write(".temp/doc-link/read-sections", "not a directory")
        code, result, _detail = self.run_main("--dlids", REQ_1)
        self.assertEqual((code, set(result)), (1, {"errors"}))

    def test_a_project_without_an_index_is_not_changed(self):
        before = self.saved_files()
        self.read(REQ_1, GONE)
        result, _detail = self.read(DES_1, "--satisfied")
        self.assertEqual(result["paths"], ["docs/req.md"])
        self.assertEqual(self.saved_files(), before)
        self.assertFalse((self.root / ".doc-link").exists())
        written = self.work_files()
        self.assertEqual(len(written), 2)
        for path in written:
            self.assertTrue(path.startswith(".temp/doc-link/read-sections/detail-"))

    def test_broken_records_are_neither_used_nor_changed(self):
        _result, expected = self.read(DES_1, GONE, "--satisfied")
        for path in ("documents/x.json", "scopes/k.json", "toc/k.json"):
            self.write(f".doc-link/{path}", "{")
        before = self.saved_files()
        _result, detail = self.read(DES_1, GONE, "--satisfied")
        self.assertEqual(detail, expected)
        self.assertEqual(self.saved_files(), before)


if __name__ == "__main__":
    unittest.main()
