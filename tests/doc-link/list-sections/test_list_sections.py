"""`list_sections`（節と[直書き]の照会の入口 script）のテスト。FR-034・AC-067。"""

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
PLUGIN = PROJECT_ROOT / "plugins" / "doc-link"
sys.path.insert(0, str(PLUGIN / "skills" / "list-sections" / "scripts"))
sys.path.insert(0, str(PLUGIN / "scripts"))

import dlid_index  # noqa: E402
import list_sections as entry  # noqa: E402
import state_store  # noqa: E402

DOC_A = "dl-aaaaaa"
DOC_B = "dl-bbbbbb"
SEC_1 = "dl-cccccc"
SEC_11 = "DLID-dddddddddddd"
MENTIONED = "dl-7q2gkh"
OTHER = "dl-8r3hmj"

TEXT_A = f"""---
doc_link_id: {DOC_A}
---

前文 {MENTIONED}

# 文書

## 節1<!-- {SEC_1} -->

1 行目
2 行目 {MENTIONED}、{OTHER}

### 節1-1 {SEC_11}

- 項目 {MENTIONED}

節2
---

末尾 {OTHER}
"""


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()
        self.write("docs/a.md", TEXT_A)
        self.write("docs/b.md", f"---\ndoc_link_id: {DOC_B}\n---\n\n# B\n")

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))

    def record_scope(self, exclude=()):
        state_store.save_document_scope(
            self.root,
            "index-dlid",
            {"key": "k", "paths": [], "dirs": ["docs"], "exclude": list(exclude)},
        )

    def record_path(self, dlid, path):
        dlid_index.record_path(self.root, "index-dlid", dlid, path)

    def run_main(self, *args):
        """（終了コード、標準出力の JSON、明細の JSON または None）を返す。"""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = entry.main(["--project-root", str(self.root), *args])
        result = json.loads(out.getvalue())
        detail = None
        if "detail_path" in result:
            detail = json.loads(Path(result["detail_path"]).read_text("utf-8"))
        return code, result, detail

    def reasons(self, detail):
        return {
            item["requested"]: item["reason"] for item in detail["unexamined_documents"]
        }

    def snapshot(self):
        return {
            str(p.relative_to(self.root)): p.read_bytes()
            for p in sorted(self.root.rglob("*"))
            if p.is_file() and ".temp" not in p.relative_to(self.root).parts
        }


class ContentTest(Base):
    def setUp(self):
        super().setUp()
        self.record_scope()

    def test_every_heading_is_returned_with_its_range(self):
        code, result, detail = self.run_main("--documents", "docs/a.md")
        self.assertEqual(code, 0)
        (document,) = detail["documents"]
        self.assertEqual(document["path"], "docs/a.md")
        self.assertEqual(document["doc_link_id"], DOC_A)
        last = len(TEXT_A.splitlines())
        self.assertEqual(
            [
                (
                    s["section_id"],
                    s["heading"],
                    s["level"],
                    s["start_line"],
                    s["end_line"],
                    s["is_leaf"],
                )
                for s in document["sections"]
            ],
            [
                (None, "文書", 1, 7, last, False),
                (SEC_1, "節1", 2, 9, 17, False),
                (SEC_11, "節1-1", 3, 14, 17, True),
                (None, "節2", 2, 18, last, True),
            ],
        )
        self.assertEqual(result["summary"]["sections"], 4)

    def test_mentions_have_the_line_and_the_innermost_section(self):
        _code, result, detail = self.run_main("--documents", "docs/a.md")
        self.assertEqual(
            [
                (m["dlid"], m["line"], m["section_id"])
                for m in detail["documents"][0]["direct_mentions"]
            ],
            [
                (MENTIONED, 5, DOC_A),  # 最初の見出しより前は文書 ID
                (MENTIONED, 12, SEC_1),
                (OTHER, 12, SEC_1),
                (MENTIONED, 16, SEC_11),
                (OTHER, 21, None),  # 見出しにセクション ID が無い
            ],
        )
        self.assertEqual(result["summary"]["direct_mentions"], 5)

    def test_a_document_without_id_has_null(self):
        self.write("docs/c.md", f"{MENTIONED}\n")
        _code, _result, detail = self.run_main("--documents", "docs/c.md")
        (document,) = detail["documents"]
        self.assertIsNone(document["doc_link_id"])
        self.assertEqual(document["sections"], [])
        self.assertIsNone(document["direct_mentions"][0]["section_id"])


class BoundaryTest(Base):
    def setUp(self):
        super().setUp()
        self.record_scope()

    def examine(self, text):
        """（節の[見出し、開始行、終了行、子が無いか]、直書きの[行、節]）を返す。"""
        self.write("docs/x.md", text)
        code, _result, detail = self.run_main("--documents", "docs/x.md")
        self.assertEqual(code, 0)
        (document,) = detail["documents"]
        return (
            [
                (s["heading"], s["start_line"], s["end_line"], s["is_leaf"])
                for s in document["sections"]
            ],
            [(m["line"], m["section_id"]) for m in document["direct_mentions"]],
        )

    def test_a_document_without_content(self):
        for text in ("", "\n", f"---\ndoc_link_id: {DOC_A}\n---\n"):
            with self.subTest(text=text):
                self.assertEqual(self.examine(text), ([], []))

    def test_section_ends_at_the_edges(self):
        for text, sections in (
            ("# a\n# b\n", [("a", 1, 1, True), ("b", 2, 2, True)]),
            ("# a\n\n## b", [("a", 1, 3, False), ("b", 3, 3, True)]),
            (
                "# a\n### b\n## c\n#### d\n",  # 階層を飛ばした見出し
                [
                    ("a", 1, 4, False),
                    ("b", 2, 2, True),
                    ("c", 3, 4, False),
                    ("d", 4, 4, True),
                ],
            ),
        ):
            with self.subTest(text=text):
                self.assertEqual(self.examine(text)[0], sections)

    def test_newline_kinds_and_a_missing_last_newline(self):
        lines = ["---", f"doc_link_id: {DOC_A}", "---", "", "# h", "", "a", MENTIONED]
        for newline in ("\n", "\r\n", "\r"):
            for end in ("", newline):
                with self.subTest(newline=newline, end=end):
                    self.assertEqual(
                        self.examine(newline.join(lines) + end),
                        ([("h", 5, 8, True)], [(8, None)]),
                    )

    def test_other_separators_do_not_split_lines(self):
        for char in ("\x0b", "\x0c", "\x85", "\u2028"):
            with self.subTest(char=char):
                self.assertEqual(
                    self.examine(f"a{char}b\n\n# h\n\nx{char}y {MENTIONED}\n"),
                    ([("h", 3, 5, True)], [(5, None)]),
                )

    def test_the_first_and_the_last_line_belong_to_the_section(self):
        text = f"# a {MENTIONED} b<!-- {SEC_1} -->\n{MENTIONED}\n# c\n{MENTIONED}\n"
        self.assertEqual(self.examine(text)[1], [(1, SEC_1), (2, SEC_1), (4, None)])

    def test_a_heading_in_a_quote_or_a_list(self):
        for mark, rest in (("> ", "> "), ("- ", "  ")):
            with self.subTest(mark=mark):
                text = f"# a\n\n{mark}## q<!-- {SEC_1} -->\n{rest}{MENTIONED}\n"
                self.assertEqual(
                    self.examine(text),
                    ([("a", 1, 4, False), ("q", 3, 4, True)], [(4, SEC_1)]),
                )

    def test_nested_link_and_escaped_code(self):
        for text, mentions in (
            (f"[![{OTHER}](x.png) `{OTHER}`](y.md)\n{MENTIONED}\n", [(2, None)]),
            (f"\\`{MENTIONED}\\`\n", [(1, None)]),
        ):
            with self.subTest(text=text):
                self.assertEqual(self.examine(text)[1], mentions)

    def test_paths_that_are_not_documents(self):
        (self.root / "docs" / "dir.md").mkdir()
        os.symlink(self.root / "none", self.root / "docs" / "broken.md")
        code, _result, detail = self.run_main(
            "--documents", "", "docs", "docs/dir.md", "docs/broken.md", "a\0b"
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            self.reasons(detail),
            {
                "": "not_found",
                "docs": "outside_read_range",
                "docs/dir.md": "outside_read_range",
                "docs/broken.md": "not_found",
                "a\0b": "not_found",
            },
        )

    def test_a_link_to_a_document_is_the_same_document(self):
        os.symlink(self.root / "docs" / "a.md", self.root / "docs" / "link.md")
        _code, _result, detail = self.run_main(
            "--documents", "docs/link.md", "docs/a.md"
        )
        self.assertEqual(
            [(d["path"], d["requested"]) for d in detail["documents"]],
            [("docs/a.md", ["docs/link.md", "docs/a.md"])],
        )

    def test_a_file_that_cannot_be_opened(self):
        with mock.patch.object(Path, "read_bytes", side_effect=PermissionError("x")):
            documents, unexamined = entry.examine(
                self.root, ["docs/a.md", "./docs/a.md"], ["docs/a.md"]
            )
        self.assertEqual(documents, [])
        self.assertEqual([u["reason"] for u in unexamined], ["unreadable"] * 2)

    def test_warnings_of_the_read_range_are_returned(self):
        resolve = entry.scope_registry.resolve
        with mock.patch.object(entry.scope_registry, "resolve") as patched:
            patched.side_effect = lambda *a, **k: mock.Mock(
                files=resolve(*a, **k).files, warnings=["読めない: docs/x"]
            )
            code, result, _detail = self.run_main("--documents", "docs/a.md")
        self.assertEqual(code, 0)
        self.assertEqual(result["warnings"], ["読めない: docs/x"])


class RequestTest(Base):
    def setUp(self):
        super().setUp()
        self.record_scope()
        self.record_path(DOC_A, "docs/a.md")

    def test_an_id_and_a_path_give_the_same_result(self):
        results = []
        for value in (DOC_A, "docs/a.md", str(self.root / "docs" / "a.md")):
            _code, _result, detail = self.run_main("--documents", value)
            (document,) = detail["documents"]
            self.assertEqual(document.pop("requested"), [value])
            results.append(document)
        self.assertEqual(results[0], results[1])
        self.assertEqual(results[0], results[2])

    def test_documents_are_returned_once_in_the_given_order(self):
        _code, result, detail = self.run_main(
            "--documents", "docs/b.md", DOC_A, "docs/a.md", "./docs/a.md", DOC_A
        )
        self.assertEqual(
            [(d["path"], d["requested"]) for d in detail["documents"]],
            [
                ("docs/b.md", ["docs/b.md"]),
                ("docs/a.md", [DOC_A, "docs/a.md", "./docs/a.md"]),
            ],
        )
        self.assertEqual(result["summary"]["documents"], 2)

    def test_a_file_adds_to_the_arguments(self):
        self.write("request.json", json.dumps(["docs/b.md", "docs/a.md"]))
        _code, _result, detail = self.run_main(
            "--documents",
            "docs/a.md",
            "--documents-file",
            str(self.root / "request.json"),
        )
        self.assertEqual(
            [d["path"] for d in detail["documents"]], ["docs/a.md", "docs/b.md"]
        )

    def test_reasons_are_distinguished_and_the_rest_is_returned(self):
        self.write("outside.md", "# x\n")
        self.write("docs/bad.md", b"\xff\xfe")
        self.write("docs/plain.txt", "x")
        self.record_path("dl-dddddd", "docs/gone.md")
        self.record_path("dl-eeeeee", "docs/b.md")
        code, result, detail = self.run_main(
            "--documents",
            "docs/none.md",
            "dl-ffffff",
            "dl-dddddd",
            "dl-eeeeee",
            "outside.md",
            "../elsewhere.md",
            "docs/plain.txt",
            "docs/bad.md",
            "docs/a.md",
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            self.reasons(detail),
            {
                "docs/none.md": "not_found",
                "dl-ffffff": "unresolved_id",  # 記録が無い
                "dl-dddddd": "unresolved_id",  # 記録されたパスに無い
                "dl-eeeeee": "unresolved_id",  # 現物の文書 ID が違う
                "outside.md": "outside_read_range",
                "../elsewhere.md": "outside_read_range",
                "docs/plain.txt": "outside_read_range",
                "docs/bad.md": "unreadable",
            },
        )
        self.assertEqual([d["path"] for d in detail["documents"]], ["docs/a.md"])
        self.assertEqual(
            result["summary"]["unexamined_by_reason"],
            {
                "not_found": 1,
                "unresolved_id": 3,
                "outside_read_range": 3,
                "unreadable": 1,
            },
        )

    def test_documents_outside_the_read_range_are_not_read(self):
        self.write("outside.md", "# x\n")
        self.write("docs/skip/x.md", "# x\n")
        self.record_scope(exclude=["docs/skip"])
        self.record_path("dl-dddddd", "docs/skip/x.md")
        with mock.patch.object(entry, "read_document") as read:
            _code, _result, detail = self.run_main(
                "--documents", "outside.md", "docs/skip/x.md", "dl-dddddd"
            )
        read.assert_not_called()
        self.assertEqual(set(self.reasons(detail).values()), {"outside_read_range"})


class RejectTest(Base):
    def assertRejected(self, needle, *args):
        with mock.patch.object(entry, "read_document") as read:
            code, result, _detail = self.run_main(*args)
        self.assertEqual(code, 1)
        self.assertEqual(set(result), {"errors"})
        self.assertIn(needle, "\n".join(result["errors"]))
        read.assert_not_called()
        self.assertFalse((self.root / ".temp/doc-link/list-sections").exists())

    def test_no_documents(self):
        self.record_scope()
        self.write("empty.json", "[]")
        self.assertRejected("1 つも指定されていない")
        self.assertRejected(
            "1 つも指定されていない",
            "--documents-file",
            str(self.root / "empty.json"),
        )

    def test_over_the_limit_examines_nothing(self):
        self.record_scope()
        values = [f"docs/{i}.md" for i in range(entry.MAX_DOCUMENTS)]
        code, _result, _detail = self.run_main("--documents", *values, values[0])
        self.assertEqual(code, 0)  # 重複は数えない。上限ちょうどは通る
        for path in (self.root / ".temp").rglob("*.json"):
            path.unlink()
        with mock.patch.object(entry, "read_document") as read:
            code, result, _detail = self.run_main("--documents", *values, "docs/a.md")
        read.assert_not_called()
        self.assertEqual(code, 1)
        self.assertIn(f"{entry.MAX_DOCUMENTS} 件まで", result["errors"][0])
        self.assertIn("分けて呼ぶ", result["errors"][0])

    def test_no_recorded_scope(self):
        self.assertRejected(
            "文書スコープが 1 つも記録されていない", "--documents", "docs/a.md"
        )

    def test_a_broken_scope_record(self):
        self.record_scope()
        for path in (self.root / ".doc-link" / "scopes").rglob("*.json"):
            path.write_text("{", encoding="utf-8")
        self.assertRejected("scopes", "--documents", "docs/a.md")

    def test_a_broken_dlid_record(self):
        self.record_scope()
        self.record_path(DOC_A, "docs/a.md")
        for path in (self.root / ".doc-link" / "documents").rglob("*.json"):
            path.write_text("{", encoding="utf-8")
        self.assertRejected("DLID 索引の記録を読めない", "--documents", DOC_A)

    def test_an_unusable_documents_file(self):
        self.record_scope()
        self.write("object.json", "{}")
        self.assertRejected(
            "--documents-file", "--documents-file", str(self.root / "object.json")
        )
        self.assertRejected(
            "--documents-file", "--documents-file", str(self.root / "none.json")
        )

    def test_a_joined_option_is_explained(self):
        self.record_scope()
        self.assertRejected("別々の引数", "--documents", "docs/a.md", "--key specs")

    def test_the_detail_file_that_cannot_be_written_is_a_failure(self):
        self.record_scope()
        self.write(".temp/doc-link/list-sections", "not a directory")
        code, result, _detail = self.run_main("--documents", "docs/a.md")
        self.assertEqual(code, 1)
        self.assertIn("明細ファイルを書けない", result["errors"][0])


class OutputTest(Base):
    def setUp(self):
        super().setUp()
        self.record_scope()
        self.record_path(DOC_A, "docs/a.md")

    def test_each_call_keeps_the_previous_detail_file(self):
        _code, first, _detail = self.run_main("--documents", "docs/a.md")
        before = Path(first["detail_path"]).read_bytes()
        _code, second, _detail = self.run_main("--documents", "docs/b.md")
        self.assertNotEqual(first["detail_path"], second["detail_path"])
        self.assertEqual(Path(first["detail_path"]).read_bytes(), before)

    def test_stdout_has_only_counts(self):
        _code, result, _detail = self.run_main("--documents", "docs/a.md")
        self.assertEqual(
            set(result), {"summary", "checked_at", "warnings", "detail_path"}
        )
        self.assertNotIn(MENTIONED, json.dumps(result))

    def test_documents_and_state_are_unchanged(self):
        before = self.snapshot()
        temp = self.root / ".temp" / "doc-link"
        places = set(os.listdir(temp))
        self.run_main("--documents", DOC_A, "docs/b.md", "docs/none.md")
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(set(os.listdir(temp)) - places, {"list-sections"})


if __name__ == "__main__":
    unittest.main()
