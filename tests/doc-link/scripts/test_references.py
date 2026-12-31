import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJECT_ROOT / "plugins" / "doc-link" / "scripts"))

from content_hash import RECORD_LENGTH  # noqa: E402
from markdown_reader import read_document  # noqa: E402
from references import (  # noqa: E402
    extract_references,
    extract_uncounted_mentions,
    extract_uses,
)

ID_A = "DLID-0123456789ab"
ID_B = "DLID-abcdefghjkmn"
H1 = "a" * RECORD_LENGTH


class ExtractTest(unittest.TestCase):
    def test_extracts_fields(self):
        text = f'# 題\n\n[x][r]\n\n[r]: sub/b%20c.md#sec%201 "{H1} {ID_B}"\n'
        (ref,) = extract_references(text)
        self.assertEqual(ref.dlid, ID_B)
        self.assertEqual(ref.recorded_hash, H1)
        self.assertEqual(ref.label, "R")  # 大文字小文字を畳んだ値
        self.assertEqual(ref.path, "sub/b c.md")
        self.assertEqual(ref.fragment, "sec 1")
        self.assertEqual(ref.line, 4)

    def test_record_word_variants(self):
        cases = {
            "none": (f'[r]: b.md "{ID_B}"\n', None),
            "valid": (f'[r]: b.md "{H1} {ID_B}"\n', H1),
            "upper": (f'[r]: b.md "{"A" * RECORD_LENGTH} {ID_B}"\n', None),
            "short": (f'[r]: b.md "{"a" * 63} {ID_B}"\n', None),
            "other": (f'[r]: b.md "メモ {ID_B}"\n', None),
        }
        for name, (text, expected) in cases.items():
            with self.subTest(name=name):
                (ref,) = extract_references(text)
                self.assertEqual(ref.recorded_hash, expected)
                self.assertEqual(ref.dlid, ID_B)

    def test_no_fragment_and_self_reference(self):
        (ref,) = extract_references(f'[r]: #top "{ID_B}"\n')
        self.assertEqual(ref.path, "")
        self.assertEqual(ref.fragment, "top")
        (ref,) = extract_references(f'[r]: b.md "{ID_B}"\n')
        self.assertIsNone(ref.fragment)

    def test_not_formal_references(self):
        cases = {
            "title without dlid": '[r]: b.md "説明"\n',
            "no title": "[r]: b.md\n",
            "inline link": f'[x](b.md "{ID_B}")\n',
            "image": f'![x](b.md "{ID_B}")\n',
            "autolink": "<https://example.com/>\n",
            "html anchor": f'<a href="b.md" title="{ID_B}">x</a>\n',
            "scheme": f'[r]: https://example.com/a.md "{ID_B}"\n',
            "mailto": f'[r]: mailto:a@example.com "{ID_B}"\n',
            "code block": f'```\n[r]: b.md "{ID_B}"\n```\n',
            "indented code": f'    [r]: b.md "{ID_B}"\n',
            "html block": f'<div>\n[r]: b.md "{ID_B}"\n</div>\n',
            "space in destination": f'[r]: b c.md "{ID_B}"\n',
            "uppercase dlid": '[r]: b.md "DLID-0123456789AB"\n',
        }
        for name, text in cases.items():
            with self.subTest(name=name):
                self.assertEqual(extract_references(text), ())

    def test_label_without_definition_is_not_a_reference(self):
        self.assertEqual(extract_references("[x][nothing]\n"), ())

    def test_first_definition_wins(self):
        text = f'[r]: a.md "{ID_A}"\n[r]: b.md "{ID_B}"\n'
        (ref,) = extract_references(text)
        self.assertEqual(ref.dlid, ID_A)

    def test_order_follows_lines(self):
        text = f'[z]: z.md "{ID_A}"\n\n[a]: a.md "{ID_B}"\n'
        refs = extract_references(text)
        self.assertEqual([ref.path for ref in refs], ["z.md", "a.md"])

    def test_frontmatter_offsets_lines(self):
        text = f'---\ntitle: t\n---\n\n[r]: b.md "{ID_B}"\n'
        (ref,) = extract_references(text)
        self.assertEqual(ref.line, 4)


def uses(text):
    return [(use.dlid, use.line) for use in extract_uses(read_document(text))]


class ExtractUsesTest(unittest.TestCase):
    """[正式な参照]の定義を使う本文のリンク（DES-007 §5）。"""

    def test_full_collapsed_and_shortcut_forms(self):
        text = f'[表示][{ID_B}] [{ID_B}][] [{ID_B}]\n\n[{ID_B}]: b.md "{H1} {ID_B}"\n'
        self.assertEqual(uses(text), [(ID_B, 0)] * 3)

    def test_any_label_and_case_insensitive_label(self):
        text = f'[要件][req-x] [表示][REQ-X]\n\n[req-x]: b.md "{ID_B}"\n'
        self.assertEqual(uses(text), [(ID_B, 0), (ID_B, 0)])

    def test_lines_in_multiline_paragraph_list_quote_and_table(self):
        text = (
            "前の行\n"
            "次の行 [a][r]\n"
            "\n"
            "- 項目 [b][r]\n"
            "\n"
            "> 引用 [c][r]\n"
            "\n"
            "| 表 | [d][r] |\n"
            "|---|---|\n"
            "\n"
            f'[r]: b.md "{ID_B}"\n'
        )
        self.assertEqual(uses(text), [(ID_B, 1), (ID_B, 3), (ID_B, 5), (ID_B, 7)])

    def test_a_link_in_a_heading_is_a_use(self):
        text = f'# 題 [a][r] {ID_A}\n\n[r]: b.md "{ID_B}"\n'
        self.assertEqual(uses(text), [(ID_B, 0)])

    def test_not_uses(self):
        cases = {
            "definition only": f'[r]: b.md "{ID_B}"\n',
            "inline link": f'[x](b.md "{ID_B}")\n\n[r]: b.md "{ID_A}"\n',
            "inline link same as definition": (
                f'[x](b.md "{ID_B}")\n\n[r]: b.md "{ID_B}"\n'
            ),
            "label without definition": f"[x][{ID_B}]\n",
            "plain text": f'本文の {ID_B}\n\n[r]: b.md "{ID_A}"\n',
            "code span": f'`[x][r]`\n\n[r]: b.md "{ID_B}"\n',
            "code block": f'```\n[x][r]\n```\n\n[r]: b.md "{ID_B}"\n',
            "image": f'![x][r]\n\n[r]: b.md "{ID_B}"\n',
            "heading id": f"# 題 {ID_B}\n",
            "frontmatter": f"---\ndoc_link_id: {ID_B}\n---\n\n本文\n",
            "title without dlid": '[x][r]\n\n[r]: b.md "説明"\n',
            "scheme": f'[x][r]\n\n[r]: https://example.com/ "{ID_B}"\n',
        }
        for name, text in cases.items():
            with self.subTest(name=name):
                self.assertEqual(uses(text), [])

    def test_a_reference_use_next_to_an_inline_link_with_the_same_title(self):
        text = f'[x](b.md "{ID_B}") [y][r]\n\n[r]: b.md "{ID_B}"\n'
        self.assertEqual(uses(text), [(ID_B, 0)])

    def test_the_use_of_a_label_defined_twice_is_returned(self):
        text = f'[x][r]\n\n[r]: b.md "{ID_B}"\n[r]: b.md "{ID_B}"\n'
        self.assertEqual(uses(text), [(ID_B, 0)])

    def test_frontmatter_offsets_lines(self):
        text = f'---\ntitle: t\n---\n\n[x][r]\n\n[r]: b.md "{ID_B}"\n'
        self.assertEqual(uses(text), [(ID_B, 4)])

    def test_order_follows_the_text(self):
        text = f'[a][q] [b][r]\n\n[c][q]\n\n[q]: a.md "{ID_A}"\n[r]: b.md "{ID_B}"\n'
        self.assertEqual(uses(text), [(ID_A, 0), (ID_B, 0), (ID_A, 2)])


def uncounted(text):
    return [
        (found.dlid, found.line, found.reason)
        for found in extract_uncounted_mentions(read_document(text))
    ]


class ExtractUncountedMentionsTest(unittest.TestCase):
    """[直書き]に数えなかった[DLID]（DES-007 §6）。"""

    def test_the_reasons_are_distinguished(self):
        for text, expected in (
            (f"a\n`{ID_A}`\n", [(ID_A, 1, "inline_code")]),
            (f"``a\n{ID_A}``\n", [(ID_A, 1, "inline_code")]),
            (f"```\nx\n{ID_A}\n```\n", [(ID_A, 2, "code_block")]),
            (
                f"~~~ {ID_A}\n{ID_B}\n",
                [(ID_A, 0, "code_block"), (ID_B, 1, "code_block")],
            ),
            (f"a\n\n    x\n\n    {ID_A}\n", [(ID_A, 4, "code_block")]),
            (f"- a\n\n  ```\n  {ID_A}\n  ```\n", [(ID_A, 3, "code_block")]),
            (f"> ```\n> {ID_A}\n", [(ID_A, 1, "code_block")]),
            (f"[{ID_A}](b.md)\n", [(ID_A, 0, "link")]),
            (f"[x\n](b.md\n'{ID_A}')\n", [(ID_A, 2, "link")]),
            (f"![{ID_A}](x.png)\n", [(ID_A, 0, "link")]),
            (f"<https://example.com/{ID_A}>\n", [(ID_A, 0, "link")]),
        ):
            with self.subTest(text=text):
                self.assertEqual(uncounted(text), expected)

    def test_a_code_in_a_link_is_in_the_link(self):
        self.assertEqual(uncounted(f"[`{ID_A}`](b.md)\n"), [(ID_A, 0, "link")])
        self.assertEqual(
            uncounted(f"[![{ID_A}](x.png) `{ID_B}`](b.md) `{ID_A}`\n"),
            [(ID_A, 0, "link"), (ID_B, 0, "link"), (ID_A, 0, "inline_code")],
        )

    def test_the_target_of_a_formal_reference_is_not_returned(self):
        definition = f'\n[{ID_B}]: b.md "{H1} {ID_B}"\n'
        for link in (f"[x][{ID_B}]", f"[{ID_B}][]", f"[{ID_B}]", f"[`{ID_B}`][{ID_B}]"):
            with self.subTest(link=link):
                self.assertEqual(uncounted(f"{link}\n{definition}"), [])

    def test_another_dlid_in_a_formal_reference_is_returned(self):
        definition = f'\n[r]: b.md "{ID_B}"\n\n[{ID_A}]: b.md "{ID_B}"\n'
        for link in (f"[{ID_A} の節][r]", f"[`{ID_A}`][r]", f"[{ID_B}][{ID_A}]"):
            with self.subTest(link=link):
                self.assertEqual(
                    uncounted(f"{link}\n{definition}"), [(ID_A, 0, "link")]
                )

    def test_the_target_is_returned_when_the_link_is_not_a_formal_reference(self):
        for text in (
            f'[x](b.md "{ID_B}")\n',
            f'![{ID_B}][r]\n\n[r]: x.png "{ID_B}"\n',
            f'[{ID_B}][r]\n\n[r]: https://example.com/ "{ID_B}"\n',
            f"[{ID_B}][r]\n\n[r]: b.md\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(uncounted(text), [(ID_B, 0, "link")])

    def test_normal_places_and_direct_mentions_are_not_returned(self):
        for text in (
            f"---\ndoc_link_id: {ID_A}\n---\n",
            f"# h<!-- {ID_A} -->\n",
            f"# h {ID_A}\n",
            f'[r]: b.md "{ID_A}"\n[{ID_B}]: b.md\n[R]: c.md "{ID_B}"\n',
            f"{ID_A} <!-- {ID_B} -->\n",
            f"[x][{ID_A}]\n",
            f"`x{ID_A}`\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(uncounted(text), [])

    def test_the_place_is_counted_from_the_start_of_the_document(self):
        text = f"---\ntitle: t\n---\n\n# `{ID_A}` h<!-- {ID_B} -->\n"
        self.assertEqual(uncounted(text), [(ID_A, 4, "inline_code")])

    def test_the_same_dlid_and_reason_on_a_line_is_returned_once(self):
        text = f"`{ID_A}` `{ID_A}` [{ID_A}](b.md)\n`{ID_A}`\n"
        self.assertEqual(
            uncounted(text),
            [(ID_A, 0, "inline_code"), (ID_A, 0, "link"), (ID_A, 1, "inline_code")],
        )


if __name__ == "__main__":
    unittest.main()
