"""`find_referrers`（参照している箇所の照会の入口 script）のテスト。FR-031・AC-058。"""

import os
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SKILL_SCRIPTS_DIR = (
    PROJECT_ROOT / "plugins" / "doc-link" / "skills" / "find-referrers" / "scripts"
)
sys.path.insert(0, str(SKILL_SCRIPTS_DIR))
sys.path.insert(0, str(PROJECT_ROOT / "plugins" / "doc-link" / "scripts"))

import find_referrers as entry  # noqa: E402
import scope_registry  # noqa: E402
import target_spec  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_support import ProjectTestCase, read_detail, run_json  # noqa: E402

TARGET = "dl-7q2gkh"
OTHER = "dl-8r3hmj"
DOC_A = "dl-aaaaaa"
SEC_1 = "dl-cccccc"
SEC_11 = "dl-dddddd"

# 数えるもの（行は 1 始まり）と、数えないものを並べた文書
REFERRING = f"""---
doc_link_id: {DOC_A}
---

前文で参照 [REQ-029 §2.2][{TARGET}]。

# 文書 dl-bbbbbb

## 節1 {SEC_1}

完全形 [REQ-029 §2.2][{TARGET}]、省略形 [{TARGET}][]、短縮形 [{TARGET}]。
任意ラベル [要件][req-x]。
複数行の段落の
2 行目で [参照][{TARGET}]。

### 節1-1 {SEC_11}

| 表 | [セル][{TARGET}] |
|---|---|

- リスト [項目][{TARGET}]

> 引用 [引用][{TARGET}]

## 節2

見出しに ID が無い節 [ここ][{TARGET}]

数えない: インライン [x](b.md "abcdef012345 {TARGET}")、文字だけ {TARGET}、`[コード][{TARGET}]`

```
[コードブロック][{TARGET}]
```

画像 ![画像][{TARGET}]

[{TARGET}]: b.md#sec "abcdef012345 {TARGET}"
[req-x]: b.md "{TARGET}"
"""


class FindTestBase(ProjectTestCase):
    def run_main(self, *args):
        """（終了コード、標準出力の JSON、明細の JSON または None）を返す。"""
        if "--key" not in args:
            # `--key` を省くと、記録された[文書スコープ]を使う。既定では、記録に頼らずプロジェクト全体を明示する
            args = (*args, "--key", "k", "--dirs", ".")
        code, result = run_json(entry.main, ["--project-root", str(self.root), *args])
        return code, result, read_detail(result)

    def sites(self, detail, dlid):
        (entry_,) = [item for item in detail["referrers"] if item["dlid"] == dlid]
        return entry_["sites"]


class SitesTest(FindTestBase):
    def setUp(self):
        super().setUp()
        self.write("docs/a.md", REFERRING)

    def test_every_form_is_found_with_line_and_innermost_section(self):
        code, result, detail = self.run_main("--dlids", TARGET)
        self.assertEqual(code, 0)
        got = [
            (site["line"], site["section_id"], site["heading_line"])
            for site in self.sites(detail, TARGET)
        ]
        self.assertEqual(
            got,
            [
                (5, DOC_A, None),  # 最初の見出しより前は文書 ID
                (11, SEC_1, 9),  # 同じ行の 3 つは 1 件にまとめる
                (12, SEC_1, 9),  # 任意のラベル
                (14, SEC_1, 9),  # 複数行の段落の 2 行目
                (18, SEC_11, 16),  # 表
                (21, SEC_11, 16),  # リスト
                (23, SEC_11, 16),  # 引用
                (27, None, 25),  # 見出しに ID が無い節
            ],
        )
        for site in self.sites(detail, TARGET):
            self.assertEqual(site["path"], "docs/a.md")
            self.assertEqual(site["doc_link_id"], DOC_A)
        self.assertEqual(result["summary"]["sites"], 8)
        self.assertEqual(result["summary"]["sites_without_section_id"], 1)
        self.assertTrue(any("節の DLID が無い" in w for w in result["warnings"]))

    def test_the_use_of_a_label_defined_twice_is_found(self):
        definition = f'[r]: b.md "{TARGET}"\n'
        self.write("docs/a.md", f"# A\n\n[x][r]\n\n{definition}{definition}")
        code, _result, detail = self.run_main("--dlids", TARGET)
        self.assertEqual(code, 0)
        self.assertEqual([site["line"] for site in self.sites(detail, TARGET)], [3])

    def test_dlids_in_a_satisfies_declaration_are_not_sites(self):
        self.write("docs/a.md", f"# A\n\n<!-- satisfies: {TARGET}(72167b) -->\n")
        code, result, detail = self.run_main("--dlids", TARGET)
        self.assertEqual(code, 0)
        self.assertEqual(self.sites(detail, TARGET), [])
        self.assertEqual(result["summary"]["sites"], 0)

    def test_exact_match_only_and_unreferenced_dlids_are_empty(self):
        code, result, detail = self.run_main(
            "--dlids", OTHER, SEC_1, DOC_A, "--key", "k", "--dirs", "."
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            [item["dlid"] for item in detail["referrers"]], [OTHER, SEC_1, DOC_A]
        )
        for item in detail["referrers"]:
            self.assertEqual(item["sites"], [])
        self.assertEqual(result["summary"]["referenced_dlids"], 0)
        self.assertEqual(result["summary"]["unreferenced_dlids"], 3)
        self.assertEqual(result["warnings"], [])

    def test_duplicated_dlids_are_returned_once_in_the_given_order(self):
        code, result, detail = self.run_main(
            "--dlids", OTHER, TARGET, OTHER, "--key", "k", "--dirs", "."
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            [item["dlid"] for item in detail["referrers"]], [OTHER, TARGET]
        )
        self.assertEqual(result["summary"]["dlids"], 2)
        self.assertEqual(result["summary"]["referenced_dlids"], 1)


class ScopeTest(FindTestBase):
    def test_only_the_target_documents_are_scanned(self):
        body = f'[x][r]\n\n[r]: b.md "{TARGET}"\n'
        self.write("docs/specs/in.md", body)
        self.write("docs/other/out.md", body)
        code, result, detail = self.run_main(
            "--dlids", TARGET, "--key", "specs", "--dirs", "docs/specs"
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            [site["path"] for site in self.sites(detail, TARGET)],
            ["docs/specs/in.md"],
        )
        self.assertEqual(detail["scanned_documents"], ["docs/specs/in.md"])
        self.assertEqual(result["scope"]["target"]["key"], "specs")
        self.assertTrue(
            result["detail_path"].endswith(
                os.path.join(".temp", "doc-link", "find-referrers", "detail-specs.json")
            )
        )

    def test_sites_are_ordered_by_path_and_line(self):
        self.write("b.md", f'[x][r]\n\n[y][r]\n\n[r]: c.md "{TARGET}"\n')
        self.write("a.md", f'[x][r]\n\n[r]: c.md "{TARGET}"\n')
        _code, _result, detail = self.run_main("--dlids", TARGET)
        self.assertEqual(
            [(site["path"], site["line"]) for site in self.sites(detail, TARGET)],
            [("a.md", 1), ("b.md", 1), ("b.md", 3)],
        )

    def test_a_document_without_id_has_null_before_the_first_heading(self):
        self.write("a.md", f'[x][r]\n\n# 題\n\n[r]: c.md "{TARGET}"\n')
        _code, result, detail = self.run_main("--dlids", TARGET)
        (site,) = self.sites(detail, TARGET)
        self.assertIsNone(site["doc_link_id"])
        self.assertIsNone(site["section_id"])
        self.assertIsNone(site["heading_line"])
        self.assertEqual(result["summary"]["sites_without_section_id"], 1)

    def test_an_unreadable_document_is_reported_without_stopping(self):
        self.write("good.md", f'[x][r]\n\n[r]: c.md "{TARGET}"\n')
        (self.root / "bad.md").write_bytes(b"\xff\xfe\x00")
        code, result, detail = self.run_main("--dlids", TARGET)
        self.assertEqual(code, 0)
        self.assertEqual(result["summary"]["unreadable_documents"], 1)
        self.assertEqual(
            [item["path"] for item in detail["unreadable_documents"]], ["bad.md"]
        )
        self.assertEqual(len(self.sites(detail, TARGET)), 1)

    def test_no_documents_is_still_complete(self):
        code, result, detail = self.run_main("--dlids", TARGET)
        self.assertEqual(code, 0)
        self.assertEqual(result["summary"]["scanned_documents"], 0)
        self.assertEqual(self.sites(detail, TARGET), [])


class KeyOnlyTest(FindTestBase):
    """`--key` だけを渡したとき、そのキーの記録された[文書スコープ]を対象指定として使う（要件 AC-064）。"""

    BODY = f'[x][r]\n\n[r]: b.md "{TARGET}"\n'

    def setUp(self):
        super().setUp()
        self.write("docs/specs/in.md", self.BODY)
        self.write("docs/other/out.md", self.BODY)
        scope_registry.record(
            self.root,
            "test",
            target_spec.TargetSpec(key="specs", dirs=("docs/specs",)),
        )

    def test_key_only_scans_the_recorded_scope(self):
        before = self.saved_files()
        code, result, detail = self.run_main("--dlids", TARGET, "--key", "specs")
        self.assertEqual(code, 0)
        self.assertEqual(
            [site["path"] for site in self.sites(detail, TARGET)], ["docs/specs/in.md"]
        )
        self.assertEqual(detail["scanned_documents"], ["docs/specs/in.md"])
        self.assertEqual(result["scope"]["target"]["dirs"], ["docs/specs"])
        self.assertEqual(self.saved_files(), before)

    def test_without_a_key_scans_every_recorded_scope(self):
        scope_registry.record(
            self.root,
            "test",
            target_spec.TargetSpec(key="other", dirs=("docs/other",)),
        )
        # 補助関数 run_main は、`--key` が無いと既定の指定を足すので、入口を直接呼ぶ
        code, result = run_json(
            entry.main, ["--project-root", str(self.root), "--dlids", TARGET]
        )
        detail = read_detail(result)
        self.assertEqual(code, 0)
        self.assertEqual(
            sorted(site["path"] for site in self.sites(detail, TARGET)),
            ["docs/other/out.md", "docs/specs/in.md"],
        )
        self.assertIsNone(result["scope"]["target"]["key"])

    def test_a_target_different_from_the_record_is_rejected(self):
        before = self.saved_files()
        code, result, _detail = self.run_main(
            "--dlids", TARGET, "--key", "specs", "--dirs", "docs/other"
        )
        self.assertEqual(code, 1)
        self.assertIn("記録された文書スコープ", "".join(result["errors"]))
        self.assertNotIn("detail_path", result)
        self.assertEqual(self.saved_files(), before)

    def test_a_key_without_a_record_fails_with_the_guidance(self):
        before = self.saved_files()
        code, result, _detail = self.run_main("--dlids", TARGET, "--key", "no-such-key")
        self.assertEqual(code, 1)
        self.assertIn("index-dlid", "".join(result["errors"]))
        self.assertNotIn("detail_path", result)
        self.assertEqual(self.saved_files(), before)


class RejectTest(FindTestBase):
    def test_no_dlids_is_rejected(self):
        before = self.saved_files()
        code, result, _detail = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("DLID", "".join(result["errors"]))
        self.assertNotIn("detail_path", result)
        self.assertEqual(self.saved_files(), before)

    def test_values_that_are_not_dlids_are_rejected(self):
        before = self.saved_files()
        for value in ("dl-ABCDEF", "DLID-short", "req-005"):
            with self.subTest(value=value):
                code, result, _detail = self.run_main("--dlids", TARGET, value)
                self.assertEqual(code, 1)
                self.assertIn(repr(value), result["errors"][0])
                self.assertNotIn("detail_path", result)
        self.assertEqual(self.saved_files(), before)

    def test_an_unacceptable_target_is_rejected(self):
        before = self.saved_files()
        for args, reason in (
            (("--key", "all", "--dirs", "."), "予約語"),
            (("--key", "specs", "--exclude", "a.md"), "--exclude 系だけ"),
            (("--key", "specs", "--all"), "廃止した"),
        ):
            with self.subTest(args=args):
                code, result, _detail = self.run_main("--dlids", TARGET, *args)
                self.assertEqual(code, 1)
                self.assertIn(reason, "".join(result["errors"]))
                self.assertNotIn("detail_path", result)
        self.assertEqual(self.saved_files(), before)

    def test_the_detail_file_that_cannot_be_written_is_a_failure(self):
        self.write("a.md", "本文\n")
        (self.root / ".temp").write_text("ディレクトリでない", encoding="utf-8")
        code, result, _detail = self.run_main("--dlids", TARGET)
        self.assertEqual(code, 1)
        self.assertTrue(any("明細ファイルを書けない" in e for e in result["errors"]))


class WritesNothingTest(FindTestBase):
    def test_documents_and_state_are_unchanged(self):
        self.write("docs/a.md", REFERRING)
        self.write(".doc-link/toc/specs.json", "{}\n")
        before = self.saved_files()
        code, _result, _detail = self.run_main("--dlids", TARGET)
        self.assertEqual(code, 0)
        self.assertEqual(self.saved_files(), before)
        written = [
            str(p.relative_to(self.root))
            for p in self.root.rglob("*")
            if p.is_file() and ".temp" in p.relative_to(self.root).parts
        ]
        self.assertEqual(
            written,
            [os.path.join(".temp", "doc-link", "find-referrers", "detail-k.json")],
        )


if __name__ == "__main__":
    unittest.main()
