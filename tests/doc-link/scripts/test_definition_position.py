"""リンク定義の原文の位置（`definition_position`）の試験。

位置は、返った範囲で原文を切り出した文字列が期待と一致することで確かめる。
"""

import sys
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[3] / "plugins" / "doc-link" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import definition_position  # noqa: E402
import markdown_reader  # noqa: E402

TITLE = '"0123456789ab dl-000001"'


def read(text):
    document = markdown_reader.read_document(text)
    return document, definition_position.read_definition_positions(document)


class PositionTestCase(unittest.TestCase):
    def read_one(self, text):
        document, positions = read(text)
        self.assertEqual(len(positions), 1)
        return document, positions[0]

    def cut(self, document, span):
        self.assertIsNotNone(span)
        return document.lines[span.line][span.start : span.end]

    def insert(self, document, span, value):
        """空の範囲に `value` を入れた文書の全文。"""
        self.assertEqual(span.start, span.end)
        lines = list(document.lines)
        line = lines[span.line]
        lines[span.line] = line[: span.start] + value + line[span.end :]
        return "".join(lines)

    def assert_parts(self, text, destination, path, fragment):
        document, position = self.read_one(text)
        self.assertEqual(self.cut(document, position.destination), destination)
        self.assertEqual(self.cut(document, position.path), path)
        self.assertEqual(self.cut(document, position.fragment), fragment)
        return document, position


class DestinationTest(PositionTestCase):
    def test_a_plain_definition_returns_every_part(self):
        text = f"本文\n\n  [Label]: ../foo.md#見出し {TITLE}\n"
        document, position = self.assert_parts(
            text, "../foo.md#見出し", "../foo.md", "見出し"
        )
        self.assertEqual(position.label, "Label")
        self.assertEqual(position.normalized_label, document.references[0].label)
        self.assertEqual(position.line, 2)
        self.assertTrue(position.active)
        self.assertTrue(position.has_title)
        self.assertEqual(
            self.insert(document, position.title_position, "|"),
            text.replace("見出し ", "見出し| "),
        )

    def test_angle_brackets_are_outside_the_destination(self):
        document, position = self.assert_parts(
            "[a]: <../foo bar.md#old>\n", "../foo bar.md#old", "../foo bar.md", "old"
        )
        self.assertEqual(
            self.insert(document, position.title_position, f" {TITLE}"),
            f"[a]: <../foo bar.md#old> {TITLE}\n",
        )

    def test_an_empty_destination_in_angle_brackets_is_an_empty_range(self):
        document, position = self.assert_parts("[a]: <>\n", "", "", "")
        self.assertEqual(self.insert(document, position.destination, "x"), "[a]: <x>\n")
        self.assertEqual(
            self.insert(document, position.title_position, "x"), "[a]: <>x\n"
        )

    def test_a_query_is_in_neither_the_path_nor_the_fragment(self):
        for destination, path, fragment in (
            ("a.md?v=1#b", "a.md", "b"),
            ("a.md?v=1", "a.md", ""),
            ("a%3Fb.md?x=%23&y=?#b", "a%3Fb.md", "b"),
            ("?v=1#b", "", "b"),
            ("a.md#b?c", "a.md", "b?c"),
        ):
            with self.subTest(destination=destination):
                self.assert_parts(f"[a]: {destination}\n", destination, path, fragment)

    def test_without_a_hash_the_fragment_is_the_end_of_the_destination(self):
        for text, expected in (
            ("[a]: b.md\n", "[a]: b.md#x\n"),
            ("[a]: <b.md>\n", "[a]: <b.md#x>\n"),
            ("[a]: b.md?v=1\n", "[a]: b.md?v=1#x\n"),
        ):
            with self.subTest(text=text):
                document, position = self.read_one(text)
                self.assertEqual(
                    self.insert(document, position.fragment, "#x"), expected
                )

    def test_an_empty_fragment_is_after_its_hash(self):
        document, position = self.assert_parts("[a]: b.md#\n", "b.md#", "b.md", "")
        self.assertEqual(self.insert(document, position.fragment, "x"), "[a]: b.md#x\n")

    def test_an_empty_path_is_the_start_of_the_destination(self):
        document, position = self.assert_parts("[a]: #b\n", "#b", "", "b")
        self.assertEqual(self.insert(document, position.path, "c.md"), "[a]: c.md#b\n")

    def test_the_same_text_twice_in_a_line_is_not_mistaken(self):
        for text in (
            "[a.md#b]: a.md#b\n",
            "[a.md#b]: a.md#b 'a.md#b'\n",
            "[a.md#b]:a.md#b\n",
        ):
            with self.subTest(text=text):
                document, position = self.assert_parts(text, "a.md#b", "a.md", "b")
                self.assertEqual(position.label, "a.md#b")
                before = document.lines[0][: position.destination.start]
                self.assertEqual(before.rstrip(), "[a.md#b]:")

    def test_the_same_destination_on_several_lines_keeps_each_line(self):
        _document, positions = read("[a]: x.md\n[b]: x.md\n")
        self.assertEqual([p.destination.line for p in positions], [0, 1])


class LineTest(PositionTestCase):
    def test_a_destination_on_the_next_line_has_its_own_line(self):
        _document, position = self.assert_parts(
            "[a]:\n    b.md#c\n    'd'\n", "b.md#c", "b.md", "c"
        )
        self.assertEqual(position.line, 0)
        self.assertEqual(position.destination.line, 1)
        self.assertEqual(position.title_position.line, 1)
        self.assertTrue(position.has_title)

    def test_a_label_and_a_title_over_several_lines(self):
        _document, position = self.assert_parts(
            "[長い\n  ラベル]: b.md#c 'd\ne'\n", "b.md#c", "b.md", "c"
        )
        self.assertEqual(position.label, "長い\nラベル")
        self.assertEqual((position.line, position.destination.line), (0, 1))
        title = position.title_source
        self.assertEqual(title.source[title.start : title.end], "'d\ne'")

    def test_definitions_in_quotes_and_lists(self):
        for text, line in (
            ("> [a]: <b.md#c>\n", 0),
            ("> > [a]:\n> >   <b.md#c>\n", 1),
            ("- [a]: <b.md#c>\n", 0),
            ("本文\n\n1. 項目\n\n   [a]:\n   <b.md#c>\n", 5),
            ("- > [a]:\n  >\t<b.md#c>\n", 1),
        ):
            with self.subTest(text=text):
                document, position = self.assert_parts(text, "b.md#c", "b.md", "c")
                self.assertEqual(position.destination.line, line)
                self.assertEqual(
                    self.insert(document, position.title_position, f" {TITLE}"),
                    text.replace("<b.md#c>", f"<b.md#c> {TITLE}"),
                )

    def test_crlf_and_mixed_newlines_and_a_bom_do_not_shift_positions(self):
        for text in (
            "本文\r\n\r\n[a]:\r\n  b.md#c\r\n",
            "本文\r\n\n[a]:\r  b.md#c\n",
            "\ufeff本文\r\n\r\n[a]:\n  b.md#c",
        ):
            with self.subTest(text=text):
                document, position = self.assert_parts(text, "b.md#c", "b.md", "c")
                self.assertEqual((position.line, position.destination.line), (2, 3))
                self.assertEqual(
                    self.insert(document, position.title_position, "|"),
                    text.replace("b.md#c", "b.md#c|"),
                )

    def test_line_numbers_include_the_frontmatter(self):
        document, position = self.assert_parts(
            "---\ndoc_link_id: dl-000001\n---\n\n[a]: b.md\n", "b.md", "b.md", ""
        )
        self.assertEqual((position.line, position.destination.line), (4, 4))
        self.assertEqual(position.line, document.references[0].start_line)
        self.assertTrue(position.active)

    def test_text_that_only_looks_like_a_definition_is_not_returned(self):
        _document, positions = read("```\n[a]: b.md\n```\n\n本文\n[b]: c.md\n")
        self.assertEqual(positions, ())


class TitleTest(PositionTestCase):
    def test_every_notation_of_a_title_is_a_title(self):
        for title in ('"t"', "'t'", "(t)", '""', "''", "()", '\n""'):
            with self.subTest(title=title):
                _document, position = self.read_one(f"[a]: b.md {title}\n")
                self.assertTrue(position.has_title)
                source = position.title_source
                self.assertEqual(
                    source.source[source.start : source.end], title.strip()
                )

    def test_a_missing_title_is_inserted_before_trailing_spaces(self):
        document, position = self.read_one("[a]: b.md  \n")
        self.assertFalse(position.has_title)
        self.assertEqual(
            self.insert(document, position.title_position, f" {TITLE}"),
            f"[a]: b.md {TITLE}  \n",
        )

    def test_a_next_line_that_is_not_adopted_as_a_title_is_not_a_title(self):
        # 閉じた後に余分な文字があると、解析器は次の行を title とせず、本文とする
        _document, position = self.read_one('[a]: b.md\n"t" 本文\n')
        self.assertFalse(position.has_title)
        self.assertIsNone(position.title_source)


class LabelTest(PositionTestCase):
    def test_the_label_keeps_the_original_spelling(self):
        _document, position = self.read_one("[dl-3n8q2v]: b.md\n")
        self.assertEqual(position.label, "dl-3n8q2v")
        self.assertNotEqual(position.normalized_label, "dl-3n8q2v")

    def test_only_the_first_definition_of_a_label_is_active(self):
        document, positions = read("[a]: b.md\n[A]: c.md\n\n> [a]: d.md\n")
        self.assertEqual([p.active for p in positions], [True, False, False])
        self.assertEqual([p.label for p in positions], ["a", "A", "a"])
        self.assertEqual([p.line for p in positions], [0, 1, 3])
        self.assertEqual(len({p.normalized_label for p in positions}), 1)
        self.assertEqual(
            [self.cut(document, p.destination) for p in positions],
            ["b.md", "c.md", "d.md"],
        )


class UnknownPositionTest(PositionTestCase):
    def assert_all_unknown(self, position):
        for name in ("destination", "path", "fragment", "title_position"):
            with self.subTest(name=name):
                self.assertIsNone(getattr(position, name))

    def test_a_line_found_twice_in_the_original_is_unknown(self):
        # 解析器が読んだ 2 行目は `>` だけだが、原文の行には、引用の記号と宛先の 2 つの `>` がある
        _document, position = self.read_one("> [a]:\n>      >\n")
        self.assertEqual(position.line, 0)
        self.assert_all_unknown(position)

    def test_a_line_the_parser_replaced_is_unknown(self):
        _document, position = self.read_one("[a\0]: b.md\n")
        self.assert_all_unknown(position)

    def test_an_encoded_hash_leaves_only_its_parts_unknown(self):
        document, position = self.read_one("[a]: <b.md&#35;c>\n")
        self.assertEqual(self.cut(document, position.destination), "b.md&#35;c")
        self.assertIsNone(position.path)
        self.assertIsNone(position.fragment)
        self.assertIsNotNone(position.title_position)

    def test_an_encoded_question_mark_leaves_only_the_path_unknown(self):
        document, position = self.read_one("[a]: b.md&#63;v=1#c\n")
        self.assertIsNone(position.path)
        self.assertEqual(self.cut(document, position.fragment), "c")


if __name__ == "__main__":
    unittest.main()
