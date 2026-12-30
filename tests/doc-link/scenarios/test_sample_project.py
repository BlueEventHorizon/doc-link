"""実体のテスト用プロジェクト（`fixtures/sample-project`）に、全スキルの入口 script を通す統合テスト。

テスト用のプロジェクトは、見出しの形（setext・閉じた ATX・引用や箇条書きの中・コードの中・HTML）、識別子の状態
（無い・不正・重複・旧形式・frontmatter の変種）、参照の種類（壊れた参照・インライン・同じ文書の中）、除外と未作成の
置き場を持つ。`.doc_structure.yaml` は置かない。呼び出し元（Forge）が渡す形の引数（`--key`・`--dirs-json`・
`--exclude-json`）だけで動かす。改行コードと BOM は、リポジトリの改行の正規化に影響されないよう、テストの中で作る。
AI を介する生成は、`ScenarioBase.build_ok` が固定値で差し込む。
"""

import json
import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from scenario_support import ScenarioBase  # noqa: E402  sys.path の設定を兼ねる

import check_dlid  # noqa: E402
import check_dlid_index  # noqa: E402
import find_referrers  # noqa: E402
import index_dlid  # noqa: E402
import issue_dlid  # noqa: E402
import embed_dlid  # noqa: E402
import check_impact  # noqa: E402
import check_links  # noqa: E402
import check_toc  # noqa: E402
import resolve_dlid  # noqa: E402

import markdown_reader  # noqa: E402

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "sample-project"

# Forge が `.doc_structure.yaml` から解決して渡す形の指定（`plan` は宣言するが除外し、`adr` は未作成）
SPECS_ARGS = (
    "--key",
    "specs",
    "--dirs-json",
    json.dumps(
        [
            "docs/specs/**/adr",
            "docs/specs/**/design",
            "docs/specs/**/plan",
            "docs/specs/**/requirement",
        ]
    ),
    "--exclude-json",
    json.dumps(["plan"]),
)
RULES_ARGS = ("--key", "rules", "--dirs", "docs/rules")
EDGE_ARGS = ("--key", "edge", "--dirs", "docs/edge")

# 重複する識別子の原本として選ぶ文書（`plan` が返す箇所から、このパスの箇所を選ぶ。複数あるときは先頭の行）
ORIGIN_PATHS = {
    "dl-d00014": "docs/edge/e07-dup-a.md",
    "dl-s00040": "docs/edge/e07-dup-a.md",
    "dl-s00041": "docs/edge/e07-dup-a.md",
    "dl-d00015": "docs/edge/e09-same-doc-dup.md",
    "dl-s00051": "docs/edge/e09-same-doc-dup.md",
}


def names(items):
    return sorted(Path(item["path"]).name for item in items)


class SampleProjectBase(ScenarioBase):
    def setUp(self):
        super().setUp()
        shutil.copytree(FIXTURE, self.root, dirs_exist_ok=True)
        # 固定除外の名前のディレクトリ。`node_modules` の名前のディレクトリをリポジトリに置かない（Node.js を使わない規約の
        # 検査に掛かる）ので、ここで作る
        for name in ("node_modules", "build"):
            directory = self.root / "docs" / "edge" / name
            directory.mkdir()
            (directory / "x.md").write_text(f"# {name}\n", encoding="utf-8")

    def record_scopes(self, *argument_sets):
        """`index-dlid` で[文書スコープ]を記録し、DLID 索引を作る（既定は、3 つのキーすべて）。"""
        for args in argument_sets or (RULES_ARGS, SPECS_ARGS, EDGE_ARGS):
            code, result = self.run_script(index_dlid, *args)
            self.assertEqual(code, 0, result)
            self.assertTrue(result["published"], result)

    def problems(self, result):
        return sorted((p["path"], p["reason"]) for p in result["problems"])


class CleanScopeTest(SampleProjectBase):
    """問題の無い文書だけの範囲は、`clean`。宣言した未作成・除外の置き場は、失敗にしない。"""

    def test_rules_is_clean(self):
        code, result = self.run_script(check_dlid, *RULES_ARGS)
        self.assertEqual(code, 0, result)
        self.assertTrue(result["clean"])
        self.assertEqual(result["problems"], [])

    def test_specs_is_clean_with_a_declared_but_missing_and_an_excluded_place(self):
        code, result = self.run_script(check_dlid, *SPECS_ARGS)
        self.assertEqual(code, 0, result)
        self.assertTrue(result["clean"])
        self.assertEqual(
            self.problems(result),
            [("docs/specs/**/adr", "no_match"), ("docs/specs/**/plan", "excluded")],
        )

    def test_the_excluded_plan_is_not_read_even_though_it_has_no_ids(self):
        code, result = self.run_script(check_dlid, *SPECS_ARGS)
        self.assertEqual(result["counts"]["missing_document_id"], 0)


class EdgeDetectionTest(SampleProjectBase):
    """見出しの形・識別子の状態ごとの検出。コード・コメントの中の見出しは数えない。"""

    def setUp(self):
        super().setUp()
        code, self.result = self.run_script(check_dlid, *EDGE_ARGS)
        self.assertEqual(code, 0, self.result)

    def test_counts(self):
        self.assertFalse(self.result["clean"])
        self.assertEqual(
            self.result["counts"],
            {
                "duplicates": 5,
                "missing_document_id": 4,
                "missing_section_id": 14,
                "unclosed_frontmatter": 1,
            },
        )

    def test_documents_without_a_document_id(self):
        self.assertEqual(
            names(self.result["missing_document_id"]),
            [
                "e01-no-ids.md",
                "e05-empty.md",
                "e06-unclosed-frontmatter.md",
                "e10-invalid-id.md",
            ],
        )
        unclosed = [
            Path(d["path"]).name
            for d in self.result["missing_document_id"]
            if d["unclosed_frontmatter"]
        ]
        self.assertEqual(unclosed, ["e06-unclosed-frontmatter.md"])

    def test_headings_inside_code_and_comments_are_not_headings(self):
        headings = {
            (Path(s["path"]).name, s["heading"])
            for s in self.result["missing_section_id"]
        }
        fenced = {
            "フェンスの中の見出し",
            "これも見出しではない",
            "チルダのフェンスの中",
            "インデントのコード",
            "コメントの中の見出し",
        }
        self.assertFalse({h for _, h in headings} & fenced)

    def test_headings_inside_a_quote_and_a_list_are_headings(self):
        headings = {
            s["heading"]
            for s in self.result["missing_section_id"]
            if s["path"].endswith("e03-code-fence.md")
        }
        self.assertEqual(headings, {"引用の中の見出し", "リストの中の見出し"})

    def test_setext_headings_and_html_blocks(self):
        by_doc = {}
        for s in self.result["missing_section_id"]:
            by_doc.setdefault(Path(s["path"]).name, []).append(s["heading"])
        self.assertEqual(
            by_doc["e02-heading-forms.md"],
            [
                "Setext の見出し（識別子なし）",
                "Setext の第 2 レベル（識別子なし）",
                "識別子が無い見出し",
            ],
        )
        # `<h2>` は見出しとして数えない。数えるのは `##` の見出し 1 件だけ
        self.assertEqual(by_doc["e12-frontmatter-variants.md"], ["HTML の見出し"])

    def test_invalid_ids_are_treated_as_absent(self):
        # 大文字・短すぎる・文字集合の外・語の途中は、識別子として認識しない（見出しは、識別子の無い見出し）
        self.assertEqual(
            sum(
                1
                for s in self.result["missing_section_id"]
                if s["path"].endswith("e10-invalid-id.md")
            ),
            4,
        )

    def test_a_quoted_document_id_and_a_lookalike_in_a_multiline_value(self):
        # `e12` は、引用符で囲んだ文書 ID を持つ。複数行の値の中の `doc_link_id: …` は、文書 ID ではない
        self.assertNotIn(
            "e12-frontmatter-variants.md", names(self.result["missing_document_id"])
        )
        ids = {d["dlid"] for d in self.result["duplicates"]}
        self.assertNotIn("dl-d99998", ids)

    def test_duplicates_across_documents_and_within_a_document(self):
        found = {
            d["dlid"]: sorted((Path(l["path"]).name, l["kind"]) for l in d["locations"])
            for d in self.result["duplicates"]
        }
        self.assertEqual(
            found["dl-d00014"],
            [("e07-dup-a.md", "document"), ("e08-dup-b.md", "document")],
        )
        self.assertEqual(
            found["dl-s00051"],
            [("e09-same-doc-dup.md", "section"), ("e09-same-doc-dup.md", "section")],
        )
        # 文書の ID と見出しの ID が同じ値でも、重複
        self.assertEqual(
            found["dl-d00015"],
            [("e09-same-doc-dup.md", "document"), ("e09-same-doc-dup.md", "section")],
        )
        self.assertEqual(
            set(found),
            {"dl-d00014", "dl-d00015", "dl-s00040", "dl-s00041", "dl-s00051"},
        )

    def test_fixed_excluded_directories_non_markdown_and_deep_paths(self):
        scanned = names(self.result["missing_document_id"]) + [
            Path(s["path"]).name for s in self.result["missing_section_id"]
        ]
        self.assertNotIn("x.md", scanned)  # node_modules・build の中の文書
        self.assertNotIn("notes.txt", scanned)
        code, links = self.run_script(check_links, *EDGE_ARGS)
        self.assertEqual(code, 0, links)
        self.assertEqual(
            links["summary"]["checked_documents"], 13
        )  # 深い階層の文書を含む


class EmbedTest(SampleProjectBase):
    """`embed-dlid` の書き込み。見出しの形ごとに、行末へ識別子だけを足し、書けない文書は書かない。"""

    def origins(self):
        """`plan` が返した重複の箇所から、`ORIGIN_PATHS` のパスの箇所（文書の ID があればそれ）を原本に選ぶ。"""
        code, plan = self.run_script(embed_dlid, *EDGE_ARGS, command="plan")
        self.assertEqual(code, 0, plan)
        args = []
        for duplicate in plan["duplicates"]:
            chosen = [
                loc
                for loc in duplicate["locations"]
                if loc["path"] == ORIGIN_PATHS[duplicate["dlid"]]
            ]
            chosen.sort(key=lambda loc: (loc["kind"] != "document", loc["line"] or 0))
            args += ["--origin", *chosen[0]["origin_args"]]
        return args

    def apply(self, *extra):
        return self.run_script(
            embed_dlid, *EDGE_ARGS, *self.origins(), *extra, command="apply"
        )

    def test_duplicates_need_an_origin_before_anything_is_written(self):
        before = self.snapshot("docs")
        code, result = self.run_script(embed_dlid, *EDGE_ARGS, command="apply")
        self.assertEqual(code, 3, result)
        self.assertEqual(self.snapshot("docs"), before)

    def test_every_writable_document_gets_ids_and_the_unclosed_one_is_reported(self):
        unclosed = self.read("docs/edge/e06-unclosed-frontmatter.md")
        code, result = self.apply()
        self.assertEqual(code, 4, result)
        self.assertEqual(
            [Path(f["path"]).name for f in result["failed"]],
            ["e06-unclosed-frontmatter.md"],
        )
        self.assertEqual(self.read("docs/edge/e06-unclosed-frontmatter.md"), unclosed)
        code, after = self.run_script(check_dlid, *EDGE_ARGS)
        self.assertEqual(
            after["counts"],
            {
                "duplicates": 0,
                "missing_document_id": 1,
                "missing_section_id": 0,
                "unclosed_frontmatter": 1,
            },
        )

    def test_the_form_of_each_heading_is_kept_and_only_the_id_is_added(self):
        self.apply()
        e02 = self.read("docs/edge/e02-heading-forms.md").splitlines()
        # setext の見出しは、本文の行の末尾に付き、下線の行は変わらない
        setext = next(l for l in e02 if l.startswith("Setext の見出し"))
        self.assertRegex(
            setext, r"^Setext の見出し（識別子なし）<!-- dl-[0-9a-z]{6} -->$"
        )
        self.assertIn("===========================", e02)
        e03 = self.read("docs/edge/e03-code-fence.md").splitlines()
        self.assertTrue(
            any(l.startswith("> # 引用の中の見出し<!-- dl-") for l in e03), e03
        )
        self.assertTrue(
            any(l.startswith("- # リストの中の見出し<!-- dl-") for l in e03), e03
        )
        # コードの中の見出しは、そのまま
        self.assertIn("# フェンスの中の見出し", e03)
        self.assertIn("    # インデントのコード", e03)

    def test_documents_without_a_frontmatter_get_one(self):
        self.apply()
        e01 = self.read("docs/edge/e01-no-ids.md")
        self.assertRegex(
            e01,
            r"\A---\ndoc_link_id: dl-[0-9a-z]{6}\n---\n\n# 識別子の無い文書<!-- dl-",
        )
        e05 = self.read("docs/edge/e05-empty.md")
        self.assertRegex(e05, r"\A---\ndoc_link_id: dl-[0-9a-z]{6}\n---\n\Z")

    def test_the_origin_keeps_its_ids_and_the_copy_gets_new_ones(self):
        self.apply()
        a = self.read("docs/edge/e07-dup-a.md")
        b = self.read("docs/edge/e08-dup-b.md")
        self.assertIn("doc_link_id: dl-d00014", a)
        self.assertNotIn("dl-d00014", b)
        self.assertNotIn("dl-s00040", b)
        self.assertIn("<!-- dl-s00040 -->", a)

    def test_a_second_apply_changes_nothing(self):
        self.apply()
        before = self.snapshot("docs")
        code, result = self.run_script(embed_dlid, *EDGE_ARGS, command="apply")
        self.assertEqual(code, 4, result)  # e06 は、何度目でも書けない
        self.assertEqual(self.snapshot("docs"), before)

    def test_an_origin_for_an_id_that_is_no_longer_duplicated_is_rejected(self):
        origins = self.origins()
        self.run_script(embed_dlid, *EDGE_ARGS, *origins, command="apply")
        before = self.snapshot("docs")
        code, result = self.run_script(
            embed_dlid, *EDGE_ARGS, *origins, command="apply"
        )
        self.assertEqual(code, 1, result)
        self.assertIn("原本の指定", "".join(result["errors"]))
        self.assertEqual(self.snapshot("docs"), before)


class FormatVariantTest(SampleProjectBase):
    """改行コード・BOM・末尾の空白などのファイルの書式。リポジトリの改行の正規化に影響されないよう、ここで作る。"""

    def setUp(self):
        super().setUp()
        fmt = self.root / "docs" / "fmt"
        fmt.mkdir()
        files = {
            "crlf.md": "---\r\ndoc_link_id: dl-d00101\r\n---\r\n# CRLF<!-- dl-s00101 -->\r\n\r\n## 識別子なし\r\n\r\n本文。\r\n",
            "cr-only.md": "# CR のみ\r\r本文\r",
            "no-eol.md": "---\ndoc_link_id: dl-d00104\n---\n# 末尾に改行なし",
            "trailing.md": "---\ndoc_link_id: dl-d00103\n---\n# 末尾に空白   \n\n## タブ\t\n\n## 閉じの #  ##\n",
            "bom.md": "\ufeff---\ndoc_link_id: dl-d00102\n---\n# BOM<!-- dl-s00102 -->\n",
            "bom-no-id.md": "\ufeff# BOM で識別子が無い\n\n本文。\n",
        }
        for name, text in files.items():
            (fmt / name).write_bytes(text.encode("utf-8"))
        self.args = ("--key", "fmt", "--dirs", "docs/fmt")

    def test_line_endings_and_trailing_text_are_kept(self):
        code, result = self.run_script(embed_dlid, *self.args, command="apply")
        self.assertEqual(code, 4, result)  # BOM の文書だけ、書けない
        crlf = self.read("docs/fmt/crlf.md")
        self.assertIn("## 識別子なし<!-- dl-", crlf)
        self.assertNotIn("\n\n", crlf.replace("\r\n", ""))  # LF だけの行が混ざらない
        self.assertTrue(
            self.read("docs/fmt/cr-only.md").startswith("---\rdoc_link_id: dl-")
        )
        self.assertFalse(self.read("docs/fmt/no-eol.md").endswith("\n"))
        trailing = self.read("docs/fmt/trailing.md")
        self.assertRegex(trailing, r"# 末尾に空白<!-- dl-[0-9a-z]{6} -->   \n")
        self.assertRegex(trailing, r"## タブ<!-- dl-[0-9a-z]{6} -->\t\n")
        self.assertRegex(trailing, r"## 閉じの #<!-- dl-[0-9a-z]{6} -->  ##\n")

    def test_a_document_starting_with_a_bom_is_reported_and_not_written(self):
        before = {n: self.read(f"docs/fmt/{n}") for n in ("bom.md", "bom-no-id.md")}
        code, result = self.run_script(embed_dlid, *self.args, command="apply")
        self.assertEqual(code, 4, result)
        self.assertEqual(
            sorted(Path(f["path"]).name for f in result["failed"]),
            ["bom-no-id.md", "bom.md"],
        )
        self.assertEqual({n: self.read(f"docs/fmt/{n}") for n in before}, before)


class ReferencesTest(SampleProjectBase):
    def test_reference_findings_by_category(self):
        self.record_scopes(RULES_ARGS, SPECS_ARGS)
        code, result = self.run_script(check_links, *EDGE_ARGS)
        self.assertEqual(code, 0, result)
        self.assertEqual(
            result["summary"]["findings_by_category"],
            {
                "absent": 1,
                "inline_link_with_dlid": 1,
                "link_without_dlid": 3,
                "missing_section": 1,
                "path_mismatch": 1,
            },
        )

    def test_the_self_fragment_resolves_to_a_heading_with_the_standard_id_form(self):
        self.record_scopes(RULES_ARGS, SPECS_ARGS)
        code, result = self.run_script(check_links, *EDGE_ARGS)
        found = {
            f["target"]: f
            for f in result["findings"]
            if f["category"] == "link_without_dlid"
        }
        self.assertIn("dl-s00070", found["#参照の種類"]["suggested_title"])
        self.assertEqual(
            found["#存在しない"]["suggested_title_unavailable_reason"],
            "fragment_unresolved",
        )

    def test_references_inside_code_are_not_references(self):
        self.record_scopes(RULES_ARGS, SPECS_ARGS)
        code, result = self.run_script(check_links, *EDGE_ARGS)
        self.assertEqual(result["summary"]["matched_references"], 1)


class KeylessChecksTest(SampleProjectBase):
    """`--key` を省略した検査が、記録されたすべての文書スコープを使う。移動と本文の変更を挟む。"""

    def test_index_and_freshness(self):
        self.record_scopes()
        code, result = self.run_script(check_dlid_index)
        self.assertEqual(code, 0, result)
        self.assertEqual(result["status"], "up_to_date")
        self.assertEqual(result["key"], "all")
        # ID の無い文書・重複する文書は、索引に入れず、件数で示す
        self.assertEqual(result["counts"]["missing_id"], 4)
        self.assertEqual(result["counts"]["duplicate_id"], 2)

    def test_a_change_and_a_move_make_the_index_stale_and_impact_waits(self):
        self.record_scopes()
        req = self.root / "docs/specs/requirement/req-core.md"
        req.write_bytes(req.read_bytes() + "\n追記した本文。\n".encode())
        design = self.root / "docs/specs/design"
        (design / "sub").mkdir()
        (design / "des-core.md").rename(design / "sub" / "des-core.md")
        code, result = self.run_script(check_dlid_index)
        self.assertEqual(result["status"], "update_needed")
        self.assertEqual(result["counts"]["content_changed"], 1)
        self.assertEqual(result["counts"]["path_changed"], 1)
        code, impact = self.run_script(check_impact)
        self.assertEqual(impact["status"], "update_needed")
        self.assertNotIn("changed_documents", impact)
        # 索引を更新すると、変更された文書を参照する箇所を、変更影響候補として返す
        self.record_scopes(SPECS_ARGS)
        code, impact = self.run_script(check_impact)
        self.assertEqual(impact["status"], "up_to_date")
        changed = impact["changed_documents"]
        self.assertEqual(
            [c["path"] for c in changed], ["docs/specs/requirement/req-core.md"]
        )
        self.assertEqual(
            {r["source_path"] for r in changed[0]["referrers"]},
            {"docs/edge/e11-references.md"},
        )

    def test_a_moved_document_is_found_by_the_reference_check(self):
        self.record_scopes()
        requirement = self.root / "docs/specs/requirement"
        (requirement / "sub").mkdir()
        (requirement / "req-core.md").rename(requirement / "sub" / "req-core.md")
        code, result = self.run_script(check_links)
        self.assertEqual(code, 0, result)
        self.assertEqual(result["summary"]["checked_documents"], 17)
        moved = [f for f in result["findings"] if f["category"] == "path_mismatch"]
        self.assertIn("docs/edge/e11-references.md", {f["source_path"] for f in moved})
        self.assertEqual(
            {f["current_path"] for f in moved},
            {"docs/specs/requirement/sub/req-core.md"},
        )

    def test_find_referrers_over_all_scopes(self):
        self.record_scopes()
        code, result = self.run_script(
            find_referrers,
            "--dlids",
            "dl-d00003",
            "dl-s00006",
            "dl-d00004",
            "dl-d99999",
        )
        self.assertEqual(code, 0, result)
        summary = result["summary"]
        self.assertEqual(summary["scanned_documents"], 17)
        self.assertEqual(summary["referenced_dlids"], 2)
        self.assertEqual(summary["unreferenced_dlids"], 2)

    def test_no_record_at_all_fails_without_reading(self):
        for command in (check_dlid, check_links, check_dlid_index, check_impact):
            with self.subTest(command=command.__name__):
                code, result = self.run_script(command)
                self.assertEqual(code, 1, result)
                self.assertIn("1 つも記録されていない", "".join(result["errors"]))


class ResolveAndIssueTest(SampleProjectBase):
    def test_resolve_documents_sections_old_form_and_unknown(self):
        self.record_scopes()
        code, result = self.run_script(
            resolve_dlid,
            "dl-d00003",
            "dl-s00006",
            "dl-d00001",
            "DLID-s00000000002",
            "dl-zzzzzz",
        )
        self.assertEqual(code, 0, result)
        by_id = {r["dlid"]: r for r in result["results"]}
        self.assertEqual(
            by_id["dl-d00003"]["path"], "docs/specs/requirement/req-core.md"
        )
        self.assertEqual(by_id["dl-s00006"]["kind"], "section")
        self.assertEqual(by_id["DLID-s00000000002"]["path"], "docs/rules/glossary.md")
        self.assertEqual(by_id["dl-zzzzzz"]["status"], "no_record")

    def test_a_value_that_is_not_a_dlid_rejects_the_whole_request(self):
        self.record_scopes()
        code, result = self.run_script(resolve_dlid, "dl-d00003", "not-a-dlid")
        self.assertEqual(code, 1, result)

    def test_issued_ids_are_distinct_valid_and_unused(self):
        self.record_scopes()
        before = self.snapshot("docs")
        code, result = self.run_script(issue_dlid, "--count", "20")
        self.assertEqual(code, 0, result)
        issued = result["dlids"]
        self.assertEqual(len(set(issued)), 20)
        self.assertTrue(all(markdown_reader.is_dlid(d) for d in issued))
        used = b"".join(before.values()).decode("utf-8")
        self.assertEqual([d for d in issued if d in used], [])
        self.assertEqual(self.snapshot("docs"), before)  # 書き込まない


class TocTest(SampleProjectBase):
    """ToC の構築（AI の生成は固定値）と、`--key` を省略した `check-toc`。"""

    RULES = ["docs/rules/style.md", "docs/rules/glossary.md"]
    SPECS = ["docs/specs/requirement/req-core.md", "docs/specs/design/des-core.md"]

    def test_every_toc_is_checked_per_key_and_a_key_without_a_toc_is_named(self):
        self.build_ok("rules", self.RULES)
        self.build_ok("specs", self.SPECS)
        self.record_scopes(EDGE_ARGS)  # ToC を持たない文書スコープ
        code, result = self.run_script(check_toc)
        self.assertEqual(code, 0, result)
        self.assertEqual(result["status"], "up_to_date")
        self.assertEqual(result["toc_keys"], ["rules", "specs"])
        self.assertEqual(result["keys_without_toc"], ["edge"])

    def test_one_stale_toc_makes_the_whole_status_rebuild_needed(self):
        self.build_ok("rules", self.RULES)
        self.build_ok("specs", self.SPECS)
        style = self.root / "docs/rules/style.md"
        style.write_bytes(style.read_bytes() + "\n追記。\n".encode())
        code, result = self.run_script(check_toc)
        self.assertEqual(code, 0, result)
        self.assertEqual(result["status"], "rebuild_needed")
        self.assertEqual(
            {r["toc_key"]: r["status"] for r in result["results"]},
            {"rules": "rebuild_needed", "specs": "up_to_date"},
        )


if __name__ == "__main__":
    unittest.main()
