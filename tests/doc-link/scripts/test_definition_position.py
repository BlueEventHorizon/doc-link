"""リンク定義の原文の位置（`definition_position`）の試験。"""

import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJECT_ROOT / "plugins" / "doc-link" / "scripts"))

from definition_position import Span, line_span, read_definition_positions  # noqa: E402
from markdown_reader import read_document, split_destination, split_lines  # noqa: E402

NEW_TITLE = "0123456789ab dl-3n8q2v"


def locate(text):
    return read_definition_positions(read_document(text))


def cut(text, span):
    """範囲が指す原文の文字列。不明なら `None`。"""
    return None if span is None else split_lines(text)[span.line][span.start : span.end]


def follows_hash(text, span):
    """範囲の直前の文字が `#` か。"""
    return split_lines(text)[span.line][: span.start].endswith("#")


def insert_title(text, span):
    lines = split_lines(text)
    line = lines[span.line]
    lines[span.line] = f'{line[: span.start]} "{NEW_TITLE}"{line[span.end :]}'
    return "".join(lines)


# 名前: (原文, 宛先, パス, フラグメント, title の記法があるか)。どれもリンク定義は 1 つである
FORMS = {
    "plain": ("[a]: b.md#x\n", "b.md#x", "b.md", "x", False),
    "no_newline_at_the_end": ("[a]: b.md#x", "b.md#x", "b.md", "x", False),
    "trailing_spaces": ("[a]: b.md#x  \n", "b.md#x", "b.md", "x", False),
    "indented": ("   [a]:\t b.md#x\n", "b.md#x", "b.md", "x", False),
    "angle_brackets": ("[a]: <b.md#x>\n", "b.md#x", "b.md", "x", False),
    "angle_brackets_with_title": ('[a]: <b.md> "t"\n', "b.md", "b.md", "", True),
    "empty_angle_brackets": ("[a]: <>\n", "", "", "", False),
    "spaces_and_japanese": (
        "[参照]: <../設計 書/foo bar.md#見出し 1>\n",
        "../設計 書/foo bar.md#見出し 1",
        "../設計 書/foo bar.md",
        "見出し 1",
        False,
    ),
    "percent_encoded": (
        "[a]: foo%20bar%3F%23.md#%E7%AB%A0\n",
        "foo%20bar%3F%23.md#%E7%AB%A0",
        "foo%20bar%3F%23.md",
        "%E7%AB%A0",
        False,
    ),
    "destination_on_the_next_line": (
        "[a]:\n  b.md#x\n",
        "b.md#x",
        "b.md",
        "x",
        False,
    ),
    "title_on_the_next_line": ('[a]: b.md#x\n  "t"\n', "b.md#x", "b.md", "x", True),
    "destination_and_title_on_their_own_lines": (
        "[a]:\n<b.md#x>\n'複数\n行'\n",
        "b.md#x",
        "b.md",
        "x",
        True,
    ),
    "label_over_two_lines": ("[a\nb]: b.md#x\n", "b.md#x", "b.md", "x", False),
    "in_a_quote": ("> [a]: b.md#x\n", "b.md#x", "b.md", "x", False),
    "in_a_quote_over_lines": (
        "> [a]:\n>   b.md#x\n>\n> 本文\n",
        "b.md#x",
        "b.md",
        "x",
        False,
    ),
    "in_a_quote_with_title_on_the_next_line": (
        '> [a]:\n>   b.md#x\n> "t"\n',
        "b.md#x",
        "b.md",
        "x",
        True,
    ),
    "in_a_list": ("- 項目\n\n  [a]: b.md#x\n", "b.md#x", "b.md", "x", False),
    "in_a_list_in_a_quote": (
        "> 1. [a]:\n>    b.md#x\n",
        "b.md#x",
        "b.md",
        "x",
        False,
    ),
    "query": ("[a]: b.md?v=1#x\n", "b.md?v=1#x", "b.md", "x", False),
    "query_without_fragment": ("[a]: b.md?v=1\n", "b.md?v=1", "b.md", "", False),
    "empty_query": ("[a]: b.md?#x\n", "b.md?#x", "b.md", "x", False),
    "second_separators": (
        "[a]: b.md?v=1?w=%23#x?y#z\n",
        "b.md?v=1?w=%23#x?y#z",
        "b.md",
        "x?y#z",
        False,
    ),
    "query_only": ("[a]: ?v=1#x\n", "?v=1#x", "", "x", False),
    "question_mark_in_the_fragment": (
        "[a]: b.md#x?y\n",
        "b.md#x?y",
        "b.md",
        "x?y",
        False,
    ),
    "fragment_only": ("[a]: #x\n", "#x", "", "x", False),
    "empty_fragment": ("[a]: b.md#\n", "b.md#", "b.md", "", False),
    "empty_title_double": ('[a]: b.md#x ""\n', "b.md#x", "b.md", "x", True),
    "empty_title_single": ("[a]: b.md#x ''\n", "b.md#x", "b.md", "x", True),
    "empty_title_parentheses": ("[a]: b.md#x ()\n", "b.md#x", "b.md", "x", True),
    "empty_title_on_the_next_line": (
        '[a]: b.md#x\n""\n',
        "b.md#x",
        "b.md",
        "x",
        True,
    ),
    "title_returned_to_the_text": (
        '[a]: b.md#x\n"t" 本文\n',
        "b.md#x",
        "b.md",
        "x",
        False,
    ),
    "unclosed_title_returned_to_the_text": (
        '[a]: b.md#x\n"t\n本文\n',
        "b.md#x",
        "b.md",
        "x",
        False,
    ),
    "same_text_twice_in_the_line": (
        '[b.md#x]: b.md#x "b.md#x"\n',
        "b.md#x",
        "b.md",
        "x",
        True,
    ),
    "same_text_twice_without_title": (
        "> [b.md#b.md]: b.md#b.md\n",
        "b.md#b.md",
        "b.md",
        "b.md",
        False,
    ),
    "character_references_away_from_the_separators": (
        "[a]: x&#97;&amp;.md?v=&#49;#y&#97;\n",
        "x&#97;&amp;.md?v=&#49;#y&#97;",
        "x&#97;&amp;.md",
        "y&#97;",
        False,
    ),
    "crlf": ("本文\r\n\r\n[a]: b.md#x\r\n", "b.md#x", "b.md", "x", False),
    "crlf_over_lines": (
        "[a]:\r\n  <b.md#x>  \r\n\r\n本文\r\n",
        "b.md#x",
        "b.md",
        "x",
        False,
    ),
    "frontmatter": (
        "---\ndoc_link_id: dl-000001\n---\n\n[a]: b.md#x\n",
        "b.md#x",
        "b.md",
        "x",
        False,
    ),
    "url": (
        "[a]: https://example.com/b?v=1#x\n",
        "https://example.com/b?v=1#x",
        "https://example.com/b",
        "x",
        False,
    ),
}


class FormsTest(unittest.TestCase):
    """書き方ごとに確かめる。"""

    def test_every_span_cuts_the_expected_text(self):
        for name, (text, destination, path, fragment, has_title) in FORMS.items():
            with self.subTest(form=name):
                (position,) = locate(text)
                self.assertEqual(cut(text, position.destination), destination)
                self.assertEqual(cut(text, position.path), path)
                self.assertEqual(cut(text, position.fragment), fragment)
                self.assertEqual(position.has_title, has_title)
                self.assertEqual(
                    follows_hash(text, position.fragment), "#" in destination
                )

    def test_the_path_and_the_fragment_match_the_parsed_reference(self):
        for name, (text, *_expected) in FORMS.items():
            with self.subTest(form=name):
                (position,) = locate(text)
                (reference,) = read_document(text).references
                self.assertEqual(position.line, reference.start_line)
                if "&" in text:
                    continue  # 文字参照は、原文の表記と解析後の値が違う
                path = cut(text, position.path)
                fragment = cut(text, position.fragment)
                self.assertEqual(split_destination(path)[0], reference.path)
                self.assertEqual(
                    split_destination("#" + fragment)[1], reference.fragment or ""
                )
                self.assertEqual(
                    follows_hash(text, position.fragment),
                    reference.fragment is not None,
                )

    def test_the_title_position_directly_follows_the_destination(self):
        for name, (text, *_expected) in FORMS.items():
            with self.subTest(form=name):
                (position,) = locate(text)
                inner = position.destination
                rest = split_lines(text)[inner.line][inner.end :]
                end = inner.end + (1 if rest.startswith(">") else 0)
                self.assertEqual(position.title_position, Span(inner.line, end, end))

    def test_a_title_inserted_at_the_position_becomes_the_title(self):
        for name, (text, *_expected, has_title) in FORMS.items():
            if has_title:
                continue
            with self.subTest(form=name):
                (position,) = locate(text)
                (before,) = read_document(text).references
                after_text = insert_title(text, position.title_position)
                (after,) = read_document(after_text).references
                self.assertEqual(after.title, NEW_TITLE)
                self.assertEqual((after.label, after.href), (before.label, before.href))
                self.assertEqual(after.start_line, before.start_line)
                self.assertTrue(locate(after_text)[0].has_title)


class DefinitionTest(unittest.TestCase):
    def test_the_label_keeps_the_original_spelling(self):
        (position,) = locate("[dl-3n8q2v]: b.md\n")
        self.assertEqual(position.label, "dl-3n8q2v")

    def test_a_missing_fragment_is_an_empty_span_at_the_end_of_the_destination(self):
        for text, end, with_hash in (
            ("[a]: b.md\n", 9, False),
            ("[a]: <b.md>\n", 10, False),
            ("[a]: b.md?v=1\n", 13, False),
            ("[a]: b.md#\n", 10, True),
        ):
            with self.subTest(text=text):
                (position,) = locate(text)
                self.assertEqual(position.fragment, Span(0, end, end))
                self.assertEqual(follows_hash(text, position.fragment), with_hash)

    def test_lines_are_counted_from_zero_in_the_whole_document(self):
        text = "\n---\ndoc_link_id: dl-000001\n---\n[a]:\n  b.md#x\n"
        (position,) = locate(text)
        self.assertEqual(position.line, 4)
        self.assertEqual(position.destination, Span(5, 2, 8))
        self.assertEqual(position.title_position, Span(5, 8, 8))

    def test_duplicate_labels_are_all_returned_in_order(self):
        text = '[ref]: a.md#x\n[REF]: b.md#y "t"\n\n> [Ref]: <c.md>\n'
        positions = locate(text)
        self.assertEqual([p.label for p in positions], ["ref", "REF", "Ref"])
        self.assertEqual([p.line for p in positions], [0, 1, 3])
        self.assertEqual(
            [cut(text, p.destination) for p in positions], ["a.md#x", "b.md#y", "c.md"]
        )
        self.assertEqual([p.has_title for p in positions], [False, True, False])
        # 有効なリンク定義は、使う側が行で見分ける
        (active,) = read_document(text).references
        self.assertEqual(
            [p.label for p in positions if p.line == active.start_line], ["ref"]
        )

    def test_the_same_definition_twice_has_different_lines(self):
        positions = locate("[a]: b.md\n[a]: b.md\n")
        self.assertEqual([p.destination.line for p in positions], [0, 1])

    def test_text_that_the_parser_does_not_accept_is_not_returned(self):
        for text in (
            "```\n[a]: b.md\n```\n",
            "    [a]: b.md\n",
            "段落\n[a]: b.md\n",
            '[a]: b.md "t" 本文\n',
            '[a]: b.md "" 本文\n',
            "[a]: foo bar.md\n",
            "[a]\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(locate(text), ())


class UnknownTest(unittest.TestCase):
    """1 か所に決まらない値は、不明（`None`）になる。"""

    def test_a_hidden_hash_makes_the_path_and_the_fragment_unknown(self):
        for destination in ("b.md&#35;x", "b.md&num;x", "b.md\\#x", "b.md&#35;x#y"):
            for text in (f"[a]: {destination}\n", f"[a]: <{destination}>\n"):
                with self.subTest(text=text):
                    (position,) = locate(text)
                    self.assertEqual(cut(text, position.destination), destination)
                    self.assertIsNone(position.path)
                    self.assertIsNone(position.fragment)
                    after = insert_title(text, position.title_position)
                    (reference,) = read_document(after).references
                    self.assertEqual(reference.title, NEW_TITLE)

    def test_a_hidden_question_mark_makes_only_the_path_unknown(self):
        for destination in ("b.md&#63;v=1#x", "b.md\\?v=1#x"):
            with self.subTest(destination=destination):
                text = f"[a]: {destination}\n"
                (position,) = locate(text)
                self.assertEqual(cut(text, position.destination), destination)
                self.assertIsNone(position.path)
                self.assertEqual(cut(text, position.fragment), "x")

    def test_a_line_that_differs_from_the_parsed_text_makes_all_positions_unknown(self):
        # 解析器は NUL を U+FFFD に置き換えるので、読んだ文字列が原文の行に無い
        (position,) = locate("[a]: b\0.md#x\n")
        self.assertEqual(position.line, 0)
        self.assertIsNone(position.destination)
        self.assertIsNone(position.path)
        self.assertIsNone(position.fragment)
        self.assertIsNone(position.title_position)

    def test_a_destination_that_contains_a_line_break_is_unknown(self):
        # 行末の `\` は、解析器が改行まで宛先に含める
        (position,) = locate("[a]: b.md\\\n")
        self.assertIsNone(position.destination)
        self.assertIsNone(position.path)
        self.assertIsNone(position.fragment)
        self.assertIsNone(position.title_position)

    def test_line_span_requires_one_match_in_the_line(self):
        self.assertEqual(line_span(["> ab\n"], "ab\n", 0, 1, 2), Span(0, 3, 4))
        for lines, source, start, end in (
            (["ab ab\n"], "ab\n", 1, 2),
            (["xy\n"], "ab\n", 1, 2),
            (["ab\n"], "ab\ncd\n", 3, 4),
            (["ab\n", "cd\n"], "ab\ncd\n", 1, 4),
        ):
            with self.subTest(lines=lines, source=source):
                self.assertIsNone(line_span(lines, source, 0, start, end))


if __name__ == "__main__":
    unittest.main()
