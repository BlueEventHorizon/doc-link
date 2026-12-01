"""`body_terms`（検索のタスクの語を、文書の本文と照合する）のテスト。DES-006 §2、REQ-004 FR-006。"""

import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJECT_ROOT / "plugins" / "doc-link" / "scripts"))

import body_terms  # noqa: E402

DOC_ID = "DLID-0123456789ab"
SEC_TOP = "DLID-00000000s001"
SEC_ONE = "DLID-00000000s011"
SEC_TWO = "DLID-00000000s012"

TEXT = (
    f"---\ndoc_link_id: {DOC_ID}\ntitle: docdb_failed\n---\n"
    f"# 文書 {SEC_TOP}\n\n"
    "前置きに FR-021 がある。\n\n"
    f"## 失敗の報告 {SEC_ONE}\n\n"
    "結果の `action` は `docdb_failed` である。docdb_failed は 2 回出る。\n\n"
    "```text\ndocdb_failed\n```\n\n"
    f"## 設定 {SEC_TWO}\n\n"
    "設定ファイルは `.doc-link/config.json` である。Ｆｒ-021 も、全角で出る。\n"
)


class ExtractTermsTest(unittest.TestCase):
    def test_ascii_runs_joined_by_hyphen_underscore_and_dot_are_one_term(self):
        self.assertEqual(
            body_terms.extract_terms(
                "FR-021 と docdb_failed と .doc-link/config.json と text-embedding-3-large"
            ),
            [
                "FR-021",
                "docdb_failed",
                "doc-link",
                "config.json",
                "text-embedding-3-large",
            ],
        )

    def test_japanese_words_are_not_terms(self):
        self.assertEqual(
            body_terms.extract_terms("検索基盤が失敗したときに利用者へどう報告するか"),
            [],
        )

    def test_terms_without_a_letter_and_single_characters_are_dropped(self):
        self.assertEqual(
            body_terms.extract_terms("第 3 章の 0.5 と a と 2026-12-01"), []
        )

    def test_the_same_term_is_taken_once_and_keeps_its_first_spelling(self):
        self.assertEqual(
            body_terms.extract_terms("ScopeReady と scopeready と SCOPEREADY"),
            ["ScopeReady"],
        )

    def test_full_width_characters_are_normalized(self):
        self.assertEqual(body_terms.extract_terms("ＦＲ－０２１ の内容"), ["FR-021"])


class JapaneseTermsTest(unittest.TestCase):
    def test_katakana_runs_are_terms(self):
        self.assertEqual(
            body_terms.extract_terms("サンドボックスの扱いと、ワイルドカードの一致"),
            ["サンドボックス", "ワイルドカード"],
        )

    def test_short_katakana_runs_and_lone_long_vowel_marks_are_not_terms(self):
        self.assertEqual(body_terms.extract_terms("キーとーーーの話"), [])

    def test_half_width_katakana_is_normalized(self):
        self.assertEqual(body_terms.extract_terms("ｻﾝﾄﾞﾎﾞｯｸｽの扱い"), ["サンドボックス"])

    def test_quoted_phrases_are_terms_as_written(self):
        self.assertEqual(
            body_terms.extract_terms(
                '「強制スイッチ」と『原本』と `docdb_failed` と "検索 基盤"'
            ),
            ["強制スイッチ", "スイッチ", "原本", "docdb_failed", "検索 基盤"],
        )

    def test_a_quoted_phrase_spanning_lines_or_too_short_is_not_a_term(self):
        self.assertEqual(body_terms.extract_terms("「あ」と「一行目\n二行目」"), [])

    def test_a_katakana_term_inside_a_longer_katakana_run_does_not_match(self):
        self.assertEqual(
            body_terms.match_document("サンドボックスを使う\n", ["ボックス"]), {}
        )
        found = body_terms.match_document(
            "ｻﾝﾄﾞﾎﾞｯｸｽとサンドボックスの中\n", ["サンドボックス"]
        )
        self.assertEqual(found["サンドボックス"]["count"], 2)

    def test_a_quoted_phrase_matches_as_a_substring_with_collapsed_spaces(self):
        found = body_terms.match_document(
            "この検索   基盤の原本を確定する\n", ["検索 基盤", "原本"]
        )
        self.assertEqual(found["検索 基盤"]["count"], 1)
        self.assertEqual(found["原本"]["count"], 1)


class MatchDocumentTest(unittest.TestCase):
    def test_no_terms_means_nothing_is_matched(self):
        self.assertEqual(body_terms.match_document(TEXT, []), {})

    def test_a_term_absent_from_the_body_is_not_in_the_result(self):
        self.assertEqual(body_terms.match_document(TEXT, ["heading_path"]), {})

    def test_counts_every_occurrence_and_ignores_case_and_width(self):
        found = body_terms.match_document(TEXT, ["fr-021"])
        self.assertEqual(found["fr-021"]["count"], 2)

    def test_the_frontmatter_is_not_matched(self):
        found = body_terms.match_document(TEXT, ["docdb_failed"])
        # 本文の 3 回だけ（frontmatter の title は数えない）
        self.assertEqual(found["docdb_failed"]["count"], 3)

    def test_a_term_inside_a_longer_alphanumeric_run_does_not_match(self):
        self.assertEqual(
            body_terms.match_document("docdb_failed と docdb\n", ["db"]), {}
        )
        self.assertEqual(
            body_terms.match_document("xconfig.json\n", ["config.json"]), {}
        )

    def test_a_term_matches_next_to_joining_symbols(self):
        found = body_terms.match_document(
            "index_docs.py を呼ぶ\n", ["index_docs", "docs"]
        )
        self.assertEqual(found["index_docs"]["count"], 1)
        self.assertEqual(found["docs"]["count"], 1)

    def test_lines_belong_to_the_innermost_section(self):
        found = body_terms.match_document(
            TEXT, ["docdb_failed", "FR-021", "config.json"]
        )
        self.assertEqual(found["docdb_failed"]["section_ids"], [SEC_ONE])
        self.assertEqual(found["FR-021"]["section_ids"], [SEC_TOP, SEC_TWO])
        self.assertEqual(found["config.json"]["section_ids"], [SEC_TWO])

    def test_lines_before_the_first_heading_have_no_section(self):
        found = body_terms.match_document("foo_bar がある\n\n# 見出し\n", ["foo_bar"])
        self.assertEqual(
            found["foo_bar"],
            {"count": 1, "section_ids": [], "lines": ["foo_bar がある"]},
        )

    def test_a_heading_without_a_section_id_gives_no_section(self):
        found = body_terms.match_document("# 見出し\n\nfoo_bar\n", ["foo_bar"])
        self.assertEqual(found["foo_bar"]["section_ids"], [])

    def test_shown_lines_are_limited_but_the_count_is_not(self):
        text = "".join(f"{index} 行目の foo_bar\n" for index in range(10))
        found = body_terms.match_document(text, ["foo_bar"])
        self.assertEqual(found["foo_bar"]["count"], 10)
        self.assertEqual(len(found["foo_bar"]["lines"]), body_terms.MAX_LINES_PER_TERM)
        self.assertEqual(found["foo_bar"]["lines"][0], "0 行目の foo_bar")

    def test_shown_lines_have_no_dlid_and_are_shortened(self):
        long_line = f"## foo_bar の節 {SEC_ONE} " + "あ" * 400 + "\n"
        found = body_terms.match_document(long_line, ["foo_bar"])
        line = found["foo_bar"]["lines"][0]
        self.assertNotIn("DLID-", line)
        self.assertLessEqual(len(line), body_terms.MAX_LINE_CHARS + 1)
        self.assertTrue(line.endswith("…"))


if __name__ == "__main__":
    unittest.main()
