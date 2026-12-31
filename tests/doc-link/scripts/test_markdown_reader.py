import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from markdown_samples import random_documents  # noqa: E402

import markdown_reader  # noqa: E402
from markdown_reader import is_dlid, read_document, read_frontmatter, split_lines  # noqa: E402

ID_A = "DLID-0123456789ab"
ID_B = "DLID-abcdefghjkmn"
ID_C = "DLID-pqrstvwxyz01"
SHORT_A = "dl-7k3m2x"
SHORT_B = "dl-0123ab"


def frontmatter_of(text):
    return read_frontmatter(split_lines(text))


class DlidFormatTest(unittest.TestCase):
    def test_valid(self):
        self.assertTrue(is_dlid(ID_A))
        self.assertTrue(is_dlid(ID_B))
        self.assertTrue(is_dlid(ID_C))

    def test_uppercase_is_not_recognized(self):
        self.assertFalse(is_dlid("DLID-0123456789AB"))
        self.assertFalse(is_dlid("dlid-0123456789ab"))

    def test_excluded_letters_and_length(self):
        for value in (
            "DLID-0123456789il",
            "DLID-0123456789ou",
            "DLID-0123456789a",
            "DLID-0123456789abc",
            "0123456789ab",
            "DLID-0123456789ab ",
        ):
            with self.subTest(value=value):
                self.assertFalse(is_dlid(value))


class DlidFindAndStripTest(unittest.TestCase):
    def test_find_at_end(self):
        self.assertEqual(markdown_reader.find_dlid_at_end(f"見出し {ID_A}"), ID_A)
        self.assertEqual(markdown_reader.find_dlid_at_end(ID_B), ID_B)

    def test_find_at_end_none_when_not_at_end_or_absent(self):
        for text in (f"{ID_A} の見出し", "見出し", "", "見出し DLID-0123456789AB"):
            with self.subTest(text=text):
                self.assertIsNone(markdown_reader.find_dlid_at_end(text))

    def test_strip_removes_every_dlid_and_keeps_the_rest(self):
        self.assertEqual(markdown_reader.strip_dlids(f"a {ID_A} b {ID_B}"), "a  b ")
        self.assertEqual(
            markdown_reader.strip_dlids("DLID-0123456789AB"), "DLID-0123456789AB"
        )

    def test_find_and_strip_agree_with_is_dlid(self):
        # 書式の定義が 1 か所であること: 認識・抽出・除去が同じ値を DLID とみなす
        for value in (ID_A, ID_B, ID_C):
            self.assertTrue(is_dlid(value))
            self.assertEqual(markdown_reader.find_dlid_at_end(value), value)
            self.assertEqual(markdown_reader.strip_dlids(value), "")


class ShortFormatTest(unittest.TestCase):
    """短縮形式（`dl-` + 6 文字）と長い形式を、どちらも認識する（REQ-002 FR-001・D-075・D-078）。"""

    def test_both_formats_are_recognized(self):
        for value in (SHORT_A, SHORT_B, ID_A):
            with self.subTest(value=value):
                self.assertTrue(is_dlid(value))

    def test_unrecognized_short_values(self):
        for value in (
            "dl-7K3M2X",  # 大文字
            "DL-7k3m2x",  # プレフィックスの大文字
            "dl-7k3m2",  # 短い
            "dl-7k3m2xa",  # 長い
            "dl-7k3m2i",  # 文字集合の外（i）
            "dl-7k3m2l",  # 文字集合の外（l）
            "dl-7k3m2o",  # 文字集合の外（o）
            "dl-7k3m2u",  # 文字集合の外（u）
            "dl-7k3m2x ",
            "d~7k3m2x",
            "dl_7k3m2x",
        ):
            with self.subTest(value=value):
                self.assertFalse(is_dlid(value))

    def test_value_length_of_each_format_is_not_interchangeable(self):
        self.assertFalse(is_dlid("DLID-7k3m2x"))
        self.assertFalse(is_dlid("dl-0123456789ab"))

    def test_find_at_end_takes_the_last_word_only(self):
        self.assertEqual(markdown_reader.find_dlid_at_end(f"見出し {SHORT_A}"), SHORT_A)
        self.assertEqual(
            markdown_reader.find_dlid_at_end(f"見出し {SHORT_A}  \t"), SHORT_A
        )
        for text in (
            f"{SHORT_A} の見出し",
            "見出しdl-7k3m2x",  # 語の途中
            "見出し xdl-7k3m2x",
            "見出し dl-7k3m2xx",
            "見出し dl-7k3m2X",
        ):
            with self.subTest(text=text):
                self.assertIsNone(markdown_reader.find_dlid_at_end(text))

    def test_strip_removes_only_whole_words(self):
        self.assertEqual(
            markdown_reader.strip_dlids(f"a {SHORT_A} b {ID_A} c"), "a  b  c"
        )
        for text in ("adl-7k3m2x", "dl-7k3m2xa", "dl-7k3m2x9", "x-dl-7k3m2xz"):
            with self.subTest(text=text):
                self.assertEqual(markdown_reader.strip_dlids(text), text)

    def test_mixed_formats_in_one_document(self):
        document = read_document(
            f"---\ndoc_link_id: {SHORT_A}\n---\n# T {ID_A}\n\n## U {SHORT_B}\n"
        )
        self.assertEqual(document.frontmatter.doc_link_id, SHORT_A)
        self.assertEqual([h.section_id for h in document.headings], [ID_A, SHORT_B])
        self.assertEqual([h.text_without_id for h in document.headings], ["T", "U"])


class FrontmatterTest(unittest.TestCase):
    def test_with_doc_link_id(self):
        fm = frontmatter_of(f"---\ntitle: T\ndoc_link_id: {ID_A}\n---\n\n# H\n")
        self.assertTrue(fm.present)
        self.assertEqual((fm.start_line, fm.end_line, fm.body_start_line), (0, 3, 4))
        self.assertEqual(fm.doc_link_id, ID_A)
        self.assertEqual(fm.keys["title"], "T")

    def test_without_frontmatter(self):
        fm = frontmatter_of("# H\n\ntext\n")
        self.assertFalse(fm.present)
        self.assertIsNone(fm.doc_link_id)

    def test_no_closing_line_is_not_frontmatter(self):
        text = f"---\ndoc_link_id: {ID_A}\n\n# H\n"
        fm = frontmatter_of(text)
        self.assertFalse(fm.present)
        self.assertIsNone(fm.doc_link_id)

    def test_leading_blank_lines_are_skipped(self):
        fm = frontmatter_of(f"\n\n  ---  \ndoc_link_id: {ID_A}\n---\n")
        self.assertTrue(fm.present)
        self.assertEqual(fm.start_line, 2)
        self.assertEqual(fm.doc_link_id, ID_A)

    def test_not_first_nonblank_line_is_not_frontmatter(self):
        fm = frontmatter_of(f"text\n---\ndoc_link_id: {ID_A}\n---\n")
        self.assertFalse(fm.present)

    def test_frontmatter_without_doc_link_id(self):
        fm = frontmatter_of("---\ntitle: T\n---\nbody\n")
        self.assertTrue(fm.present)
        self.assertIsNone(fm.doc_link_id)

    def test_unrecognized_values_are_all_missing(self):
        cases = {
            "absent": "title: T",
            "empty": "doc_link_id:",
            "empty_with_space": "doc_link_id:   ",
            "null": "doc_link_id: null",
            "tilde": "doc_link_id: ~",
            "sequence": "doc_link_id: [DLID-0123456789ab]",
            "block_sequence": "doc_link_id:\n  - DLID-0123456789ab",
            "mapping": "doc_link_id: {a: DLID-0123456789ab}",
            "block_scalar": "doc_link_id: |\n  DLID-0123456789ab",
            "uppercase": "doc_link_id: DLID-0123456789AB",
            "short": "doc_link_id: DLID-0123456789a",
            "no_prefix": "doc_link_id: 0123456789ab",
            "unclosed_quote": 'doc_link_id: "DLID-0123456789ab',
            "trailing_garbage": 'doc_link_id: "DLID-0123456789ab"x',
            "indented_key": "  doc_link_id: DLID-0123456789ab",
        }
        for name, body in cases.items():
            with self.subTest(name=name):
                fm = frontmatter_of(f"---\n{body}\n---\n")
                self.assertTrue(fm.present)
                self.assertIsNone(fm.doc_link_id)

    def test_quoted_and_commented_values_are_recognized(self):
        for body in (
            f'doc_link_id: "{ID_A}"',
            f"doc_link_id: '{ID_A}'",
            f"doc_link_id: {ID_A} # memo",
            f'doc_link_id: "{ID_A}" # memo',
        ):
            with self.subTest(body=body):
                self.assertEqual(
                    frontmatter_of(f"---\n{body}\n---\n").doc_link_id, ID_A
                )

    def test_quoted_key_is_the_same_key(self):
        for body in (
            f'"doc_link_id": {ID_A}',
            f"'doc_link_id': {ID_A}",
            f'"doc_link_id" : "{ID_A}" # memo',
        ):
            with self.subTest(body=body):
                self.assertEqual(
                    frontmatter_of(f"---\n{body}\n---\n").doc_link_id, ID_A
                )

    def test_key_value_span(self):
        cases = {
            "doc_link_id: abc": ("doc_link_id", "abc", ""),
            "doc_link_id:  abc  # memo": ("doc_link_id", "abc", "  # memo"),
            'doc_link_id: "a b" # memo': ("doc_link_id", '"a b"', " # memo"),
            '"doc_link_id": abc': ("doc_link_id", "abc", ""),
            "doc_link_id:": ("doc_link_id", "", ""),
            "doc_link_id: ": ("doc_link_id", "", ""),
            "doc_link_id: \t": ("doc_link_id", "", ""),
            "doc_link_id: # memo": ("doc_link_id", "", "# memo"),
            "doc_link_id: [a, b] # memo": ("doc_link_id", "[a, b]", " # memo"),
            "doc_link_id: abc\r\n": ("doc_link_id", "abc", ""),
        }
        for line, (key, value, rest) in cases.items():
            with self.subTest(line=line):
                found_key, start, end = markdown_reader.key_value_span(line)
                body = line.rstrip("\r\n")
                self.assertEqual(
                    (found_key, body[start:end], body[end:]), (key, value, rest)
                )
        for line in ("  indented: x", "- item", "no colon", ""):
            with self.subTest(line=line):
                self.assertIsNone(markdown_reader.key_value_span(line))

    def test_yaml_syntax_error_does_not_hide_doc_link_id(self):
        text = f"---\ntitle: [unclosed\n: broken: : :\n\tbad indent\ndoc_link_id: {ID_A}\n---\n"
        self.assertEqual(frontmatter_of(text).doc_link_id, ID_A)

    def test_first_of_duplicate_keys_is_used(self):
        text = f"---\ndoc_link_id: {ID_A}\ndoc_link_id: {ID_B}\n---\n"
        self.assertEqual(frontmatter_of(text).doc_link_id, ID_A)

    def test_crlf_lines(self):
        text = f"---\r\ndoc_link_id: {ID_A}\r\n---\r\n# H\r\n"
        fm = frontmatter_of(text)
        self.assertTrue(fm.present)
        self.assertEqual(fm.doc_link_id, ID_A)


class HeadingTest(unittest.TestCase):
    def headings(self, text):
        return read_document(text).headings

    def test_atx_setext_and_closing_hashes(self):
        text = f"# One {ID_A}\n\n## Two {ID_B} ##\n\nThree\n=====\n\nFour\n----\n"
        headings = self.headings(text)
        self.assertEqual(
            [(h.level, h.start_line, h.end_line) for h in headings],
            [(1, 0, 1), (2, 2, 3), (1, 4, 6), (2, 7, 9)],
        )
        self.assertEqual([h.section_id for h in headings], [ID_A, ID_B, None, None])
        self.assertEqual(headings[1].text, f"Two {ID_B}")

    def test_multiline_setext_takes_last_word_of_last_line(self):
        headings = self.headings(f"Line one\nLine two {ID_A}\n---\n")
        self.assertEqual(len(headings), 1)
        self.assertEqual(headings[0].section_id, ID_A)
        self.assertEqual((headings[0].start_line, headings[0].end_line), (0, 3))

    def test_section_id_must_be_last_word(self):
        headings = self.headings(f"# {ID_A} tail\n\n# only {ID_B.upper()}\n")
        self.assertEqual([h.section_id for h in headings], [None, None])

    def test_comment_ids_preserve_visible_heading_and_anchor(self):
        headings = self.headings(
            f"# Title\n\n## Title<!-- {SHORT_A} --> ##\n\n"
            f"Three\nFour<!-- {ID_A} -->\n====\n\n# Title {ID_B}\n"
        )
        self.assertEqual([h.section_id for h in headings], [None, SHORT_A, ID_A, ID_B])
        self.assertEqual(
            [h.text_without_id for h in headings],
            [
                "Title",
                "Title",
                "Three\nFour",
                "Title",
            ],
        )
        self.assertEqual(
            [h.anchor for h in headings],
            ["title", "title-1", "threefour", f"title-{ID_B.lower()}"],
        )

    def test_a_comment_after_a_separating_space_is_read_and_keeps_the_space_in_the_anchor(
        self,
    ):
        # GitHub は見出しの末尾の空白を残し、アンカーの末尾に `-` が付く（Issue #53）
        spaced = self.headings(f"# Title <!-- {SHORT_A} -->\n")[0]
        glued = self.headings(f"# Title<!-- {SHORT_A} -->\n")[0]
        plain = self.headings("# Title\n")[0]
        for heading in (spaced, glued):
            self.assertEqual(heading.section_id, SHORT_A)
            self.assertEqual(heading.id_markup, f"<!-- {SHORT_A} -->")
            self.assertEqual(heading.text_without_id, "Title")
            self.assertEqual(heading.anchor_before_id, "title")
        self.assertEqual(spaced.anchor, "title-")
        self.assertEqual(glued.anchor, plain.anchor)

    def test_the_anchor_of_each_heading_kind_is_the_same_as_without_the_id(self):
        # 新しく書く表記（区切り空白なし）は、ATX・閉じ `#`・Setext・同名見出しのアンカーを変えない
        cases = (
            ("## 概要", f"## 概要<!-- {SHORT_A} -->"),
            ("## 概要 ##", f"## 概要<!-- {SHORT_A} --> ##"),
            ("Overview\n---", f"Overview<!-- {SHORT_A} -->\n---"),
            ("Two\nLines\n===", f"Two\nLines<!-- {SHORT_A} -->\n==="),
            ("> ## A", f"> ## A<!-- {SHORT_A} -->"),
            ("## `code`", f"## `code`<!-- {SHORT_A} -->"),
        )
        for before, after in cases:
            with self.subTest(after=after):
                self.assertEqual(
                    [h.anchor for h in self.headings(after)],
                    [h.anchor for h in self.headings(before)],
                )
        before = "## A\n## A\n## A\n"
        after = f"## A<!-- {SHORT_A} -->\n## A<!-- {SHORT_B} -->\n## A\n"
        self.assertEqual(
            [h.anchor for h in self.headings(after)],
            [h.anchor for h in self.headings(before)],
        )

    def test_only_a_trailing_dlid_comment_on_the_heading_counts(self):
        for text in (
            f"# Title\n\n<!-- {SHORT_A} -->\n",
            f"# Title `<!-- {SHORT_A} -->`\n",
            f"# Title \\<!-- {SHORT_A} -->\n",
            f"# Title <!-- {SHORT_A} --> tail\n",
            f"# Title <!-- note: {SHORT_A} -->\n",
        ):
            with self.subTest(text=text):
                self.assertIsNone(self.headings(text)[0].section_id)

    def test_section_ranges(self):
        text = "# A\nbody\n## B\nb\n### C\nc\n## D\nd\n# E\ne\n"
        headings = self.headings(text)
        self.assertEqual(
            [(h.start_line, h.section_end_line) for h in headings],
            [(0, 8), (2, 6), (4, 6), (6, 8), (8, 10)],
        )

    def test_section_range_with_frontmatter_offset(self):
        text = f"---\ndoc_link_id: {ID_A}\n---\n# A\n## B\n"
        headings = self.headings(text)
        self.assertEqual(
            [(h.start_line, h.section_end_line) for h in headings], [(3, 5), (4, 5)]
        )

    def test_headings_in_code_blocks_are_not_headings(self):
        text = (
            "# Real\n\n```\n# fenced\n```\n\n    # indented\n\n~~~md\n## tilde\n~~~\n"
        )
        self.assertEqual([h.text for h in self.headings(text)], ["Real"])

    def test_headings_in_html_blocks_are_not_headings(self):
        text = "# Real\n\n<div>\n# in html\n</div>\n\n<!--\n## in comment\n-->\n"
        self.assertEqual([h.text for h in self.headings(text)], ["Real"])

    def test_atx_without_space_is_not_heading(self):
        self.assertEqual(self.headings("#nospace\n"), ())

    def test_unclosed_frontmatter_dashes_do_not_become_headings_spuriously(self):
        text = "---\ntitle: T\n\n# H\n"
        headings = self.headings(text)
        self.assertEqual([(h.level, h.text) for h in headings], [(1, "H")])

    def test_heading_text_excludes_closing_hashes(self):
        headings = self.headings(f"## Title {ID_A} ###\n")
        self.assertEqual(headings[0].text, f"Title {ID_A}")
        self.assertEqual(headings[0].section_id, ID_A)

    def test_text_without_id_removes_the_trailing_section_id(self):
        headings = self.headings(
            f"# One  two  {ID_A}\n\n## Three {ID_B} ##\n\nFour {ID_C}\n====\n"
        )
        self.assertEqual(
            [h.text_without_id for h in headings], ["One  two", "Three", "Four"]
        )

    def test_text_without_id_keeps_the_text_when_there_is_no_section_id(self):
        headings = self.headings(f"#  Plain title  \n\n# {ID_A} tail\n")
        self.assertEqual(
            [h.text_without_id for h in headings], ["Plain title", f"{ID_A} tail"]
        )

    def test_text_without_id_is_empty_for_a_heading_of_only_the_id(self):
        self.assertEqual(self.headings(f"# {ID_A}\n")[0].text_without_id, "")


class ReferenceDefinitionTest(unittest.TestCase):
    def definitions(self, text):
        return read_document(text).references

    def test_title_last_word_and_preceding_word(self):
        hashed = "a" * 12
        text = f'[x]: ./a.md "{hashed} {ID_A}"\n[y]: ./b.md "{ID_B}"\n[z]: ./c.md "note"\n[w]: ./d.md\n'
        defs = {d.label: d for d in self.definitions(text)}
        self.assertEqual((defs["X"].dlid, defs["X"].preceding_word), (ID_A, hashed))
        self.assertEqual((defs["Y"].dlid, defs["Y"].preceding_word), (ID_B, None))
        self.assertEqual((defs["Z"].dlid, defs["Z"].preceding_word), (None, None))
        self.assertEqual((defs["W"].title, defs["W"].dlid), ("", None))

    def test_preceding_word_is_not_judged(self):
        text = f'[x]: ./a.md "not-a-hash {ID_A}"\n'
        self.assertEqual(self.definitions(text)[0].preceding_word, "not-a-hash")

    def test_uppercase_dlid_is_not_a_dlid(self):
        self.assertIsNone(self.definitions(f'[x]: ./a.md "{ID_A.upper()}"\n')[0].dlid)

    def test_path_and_fragment_are_decoded(self):
        d = self.definitions(
            f'[x]: ./dir/a%20b.md#%E8%A6%8B%E5%87%BA%E3%81%97 "{ID_A}"\n'
        )[0]
        self.assertEqual(d.path, "./dir/a b.md")
        self.assertEqual(d.fragment, "見出し")

    def test_self_reference_has_empty_path(self):
        d = self.definitions(f'[x]: #sec "{ID_A}"\n')[0]
        self.assertEqual((d.path, d.fragment), ("", "sec"))

    def test_definition_position(self):
        text = f'---\ndoc_link_id: {ID_A}\n---\n\ntext\n\n[x]: ./a.md "{ID_B}"\n'
        d = self.definitions(text)[0]
        self.assertEqual((d.start_line, d.end_line), (6, 7))

    def test_definition_in_code_block_is_not_a_definition(self):
        text = f'```\n[x]: ./a.md "{ID_A}"\n```\n'
        self.assertEqual(self.definitions(text), ())


class LinkRulesTest(unittest.TestCase):
    """DES-008 §2 の規則 1〜10 を、markdown-it-py の解析結果で確かめる（各規則に少なくとも 1 つの fixture）。"""

    def read(self, text):
        return read_document(text)

    def test_rule_1_label_without_definition_is_not_a_link(self):
        doc = self.read("[text][nolabel] and [nolabel2]\n\n[other]: ./a.md\n")
        self.assertEqual(doc.links, ())

    def test_rule_2_first_definition_wins(self):
        text = f'[foo]: ./first.md "{ID_A}"\n[foo]: ./second.md "{ID_B}"\n\n[foo]\n'
        doc = self.read(text)
        self.assertEqual(
            [(d.href, d.dlid) for d in doc.references], [("./first.md", ID_A)]
        )
        self.assertEqual(
            [(link.href, link.title) for link in doc.links], [("./first.md", ID_A)]
        )

    def test_rule_3_label_normalization_and_case_fold(self):
        text = '[  Foo   Bar  ]: ./a.md "t"\n\n[foo bar] [FOO\tBAR] [ẞ] [Ｆoo bar]\n\n[SS]: ./ss.md "t"\n'
        doc = self.read(text)
        self.assertEqual([d.label for d in doc.references], ["FOO BAR", "SS"])
        self.assertEqual(
            [link.href for link in doc.links], ["./a.md", "./a.md", "./ss.md"]
        )

    def test_rule_3_fullwidth_and_halfwidth_are_different(self):
        doc = self.read("[Ａ]: ./full.md\n\n[A] [Ａ]\n")
        self.assertEqual([link.href for link in doc.links], ["./full.md"])

    def test_rule_4_escapes_and_entities_are_expanded(self):
        text = '[x]: ./a\\_b&amp;c.md "t&amp;\\*u &#35;"\n\n[x]\n'
        doc = self.read(text)
        self.assertEqual(doc.references[0].title, "t&*u #")
        self.assertEqual(doc.references[0].href, "./a_b&c.md")
        self.assertEqual(doc.links[0].title, "t&*u #")

    def test_rule_5_unbracketed_destination_with_space_is_not_a_definition(self):
        doc = self.read('[x]: ./a b.md "t"\n\n[x]\n')
        self.assertEqual(doc.references, ())
        self.assertEqual(doc.links, ())

    def test_rule_6_scheme_destination_is_not_a_reference(self):
        text = f'[x]: https://example.com/a.md "{ID_A}"\n[y]: mailto:a@example.com "{ID_B}"\n[z]: ./a.md "{ID_C}"\n'
        doc = self.read(text)
        self.assertEqual(
            [(d.label, markdown_reader.has_scheme(d.href)) for d in doc.references],
            [("X", True), ("Y", True), ("Z", False)],
        )
        self.assertFalse(markdown_reader.has_scheme("./a:b.md"))
        self.assertFalse(markdown_reader.has_scheme("a.md#x:y"))

    def test_rule_7_fragment_and_query_are_split_from_the_path(self):
        self.assertEqual(markdown_reader.split_destination("a.md#sec"), ("a.md", "sec"))
        self.assertEqual(markdown_reader.split_destination("a.md"), ("a.md", None))
        self.assertEqual(markdown_reader.split_destination("#sec"), ("", "sec"))
        self.assertEqual(markdown_reader.split_destination("a.md#"), ("a.md", ""))
        self.assertEqual(markdown_reader.split_destination("a.md#x#y"), ("a.md", "x#y"))
        self.assertEqual(
            markdown_reader.split_destination("a.md?q=1#sec"), ("a.md", "sec")
        )
        self.assertEqual(markdown_reader.split_destination("a.md?q=1"), ("a.md", None))
        self.assertEqual(markdown_reader.split_destination("a.md#x?y"), ("a.md", "x?y"))

    def test_rule_8_percent_encoding_is_decoded_after_the_split(self):
        self.assertEqual(
            markdown_reader.split_destination("dir/%E6%97%A5%E6%9C%AC.md#a%20b"),
            ("dir/日本.md", "a b"),
        )
        # 符号化した `?` と `#` は、区切りではなくファイル名の一部である
        self.assertEqual(
            markdown_reader.split_destination("a%3Fb%23c.md#x"), ("a?b#c.md", "x")
        )
        doc = self.read("[x]: ./日本 語.md#見出し 1\n")
        self.assertEqual(doc.references, ())
        doc = self.read('[x]: <./日本 語.md#見出し> "t"\n')
        self.assertIn("%", doc.references[0].href)
        self.assertEqual(
            (doc.references[0].path, doc.references[0].fragment),
            ("./日本 語.md", "見出し"),
        )

    def test_rule_9_image_is_not_a_link(self):
        doc = self.read(
            f'![alt](a.png "{ID_A}") ![ref][img]\n\n[img]: ./i.png "{ID_B}"\n'
        )
        self.assertEqual(doc.links, ())

    def test_rule_10_autolink_and_html_anchor_have_no_title(self):
        text = '<https://example.com/a.md> <a href="./a.md" title="t">h</a>\n\n<div><a href="./b.md" title="t">h</a></div>\n'
        doc = self.read(text)
        self.assertEqual(
            [(link.kind, link.title) for link in doc.links], [("autolink", None)]
        )
        self.assertEqual(doc.references, ())

    def test_inline_link_has_title_but_is_not_a_definition(self):
        doc = self.read(f'[x](./a.md "{ID_A}")\n')
        self.assertEqual(
            [(link.kind, link.title) for link in doc.links], [("link", ID_A)]
        )
        self.assertEqual(doc.references, ())

    def test_inline_link_line_is_the_line_of_the_link_in_a_multiline_paragraph(self):
        doc = self.read(
            "---\nk: v\n---\n# T\n\n"
            "l1 [a](./a.md)\n"
            "l2 [b](./b.md)\\\n"
            "l3 [c](./c.md) [d](./d.md)\n"
            "[e\nf](./e.md)\n"
        )
        self.assertEqual(
            [(link.href, link.line) for link in doc.links],
            [
                ("./a.md", 5),
                ("./b.md", 6),
                ("./c.md", 7),
                ("./d.md", 7),
                ("./e.md", 8),
            ],
        )

    def test_inline_link_line_counts_newlines_that_are_not_tokens(self):
        # Issue #66: コードスパン・インラインの HTML・画像の説明・リンク先と title の間の改行は、
        # softbreak のトークンにならない。リンクの行は、ソース上の位置から求める
        cases = {
            "code span": "`one\ntwo` [t](b.md)\n",
            "two code spans": "`a\nb` `c\nd` [t](b.md)\n",
            "inline html": "<span\nclass=x>y</span> [t](b.md)\n",
            "image description": "![a\nb](i.png) [t](b.md)\n",
            "between destination and title": '[a](x.md\n"T") [t](b.md)\n',
            "link text": "[a\nb](x.md) [t](b.md)\n",
            "emphasis": "*a\nb* [t](b.md)\n",
            "in a block quote": "> `a\n> b` [t](b.md)\n",
            "in a list item": "- `a\n  b` [t](b.md)\n",
            "after a hard break": "a\\\n`b\nc` [t](b.md)\n",
        }
        for name, text in cases.items():
            with self.subTest(name):
                expected = [
                    index
                    for index, row in enumerate(text.split("\n"))
                    if "[t](b.md)" in row
                ]
                actual = [
                    link.line for link in self.read(text).links if link.href == "b.md"
                ]
                self.assertEqual(actual, expected)

    def test_inline_link_line_with_frontmatter_offset_and_code_span_newline(self):
        doc = self.read("---\nk: v\n---\n# T\n\n`one\ntwo` [t](b.md)\n")
        self.assertEqual([link.line for link in doc.links], [6])

    def test_autolink_line_after_a_code_span_with_a_newline(self):
        doc = self.read("`a\nb` <https://example.com>\n")
        self.assertEqual(
            [(link.kind, link.line) for link in doc.links], [("autolink", 1)]
        )

    def test_link_like_text_in_a_code_span_is_not_a_link(self):
        self.assertEqual(self.read("`[x](b.md)` and `[y]\n(c.md)`\n").links, ())

    def test_the_example_reported_in_issue_66(self):
        doc = self.read(
            "# ![outer ![inner](i.png)](o.png)\n\n`one\ntwo` [target](b.md)\n"
        )
        self.assertEqual([(link.href, link.line) for link in doc.links], [("b.md", 3)])
        self.assertEqual([heading.anchor for heading in doc.headings], ["outer-inner"])

    def test_inline_link_line_in_separate_blocks_is_the_block_line(self):
        doc = self.read("[a](./a.md)\n\n- [b](./b.md)\n\n> [c](./c.md)\n")
        self.assertEqual([link.line for link in doc.links], [0, 2, 4])


class UnclosedFrontmatterTest(unittest.TestCase):
    def unclosed(self, text):
        return markdown_reader.has_unclosed_frontmatter(
            markdown_reader.split_lines(text)
        )

    def test_opening_line_without_closing_line_is_unclosed(self):
        self.assertTrue(self.unclosed("---\ntitle: x\n# T\n"))
        self.assertTrue(self.unclosed("\n\n---\ntitle: x\n"))

    def test_closed_missing_and_empty_frontmatter_are_not_unclosed(self):
        self.assertFalse(self.unclosed("---\ntitle: x\n---\n# T\n"))
        self.assertFalse(self.unclosed("# T\n"))
        self.assertFalse(self.unclosed(""))
        self.assertFalse(self.unclosed("\n\n"))

    def test_accepts_a_tuple_of_lines(self):
        lines = tuple(markdown_reader.split_lines("---\nx: 1\n"))
        self.assertTrue(markdown_reader.has_unclosed_frontmatter(lines))


class AnchorTest(unittest.TestCase):
    def anchors(self, text):
        return [h.anchor for h in read_document(text).headings]

    def test_basic(self):
        self.assertEqual(self.anchors("# Hello World\n"), ["hello-world"])

    def test_punctuation_is_removed(self):
        self.assertEqual(self.anchors("# Foo: Bar (baz)!\n"), ["foo-bar-baz"])

    def test_hyphen_is_kept_and_other_dashes_removed(self):
        self.assertEqual(self.anchors("# A - B\n"), ["a---b"])
        self.assertEqual(self.anchors("# a–b—c\n"), ["abc"])

    def test_symbols_are_removed(self):
        self.assertEqual(self.anchors("# a+b=c $5 ©\n"), ["abc-5-"])

    def test_underscore_is_kept(self):
        self.assertEqual(self.anchors("# snake_case\n"), ["snake_case"])

    def test_letters_are_kept_and_lowercased(self):
        self.assertEqual(self.anchors("# 日本語 見出し Ünï\n"), ["日本語-見出し-ünï"])

    def test_ideographic_space_is_removed(self):
        self.assertEqual(self.anchors("# 日本語　見出し\n"), ["日本語見出し"])

    def test_fullwidth_punctuation_is_removed(self):
        self.assertEqual(self.anchors("# 見出し（注）：説明。\n"), ["見出し注説明"])

    def test_letter_number_is_kept_other_number_removed(self):
        self.assertEqual(self.anchors("# Ⅻ x²\n"), ["ⅻ-x"])

    def test_alphabetic_symbols_are_kept(self):
        # Ⓐ（U+24B6）は Symbol だが Alphabetic 特性を持つので取り除かない（小文字化されて ⓐ になる）
        self.assertEqual(self.anchors("# Ⓐ ⓩ\n"), ["ⓐ-ⓩ"])
        self.assertEqual(
            self.anchors("# \U0001f130 \U0001f170\n"), ["\U0001f130-\U0001f170"]
        )

    def test_non_alphabetic_symbols_next_to_the_kept_ranges_are_removed(self):
        # U+24B5 と U+24EA は範囲の外、U+1F14A は 1F130〜1F149 の外
        self.assertEqual(self.anchors("# a⒵b⓪c\U0001f14ad\n"), ["abcd"])

    def test_emoji_is_removed(self):
        self.assertEqual(self.anchors("# \U0001f600 hi\n"), ["-hi"])

    def test_markdown_markup_is_not_in_the_text(self):
        self.assertEqual(
            self.anchors("# **bold** `code` [link](x.md) ![img alt](i.png)\n"),
            ["bold-code-link-img-alt"],
        )

    def test_the_description_of_a_nested_image_is_part_of_the_text(self):
        # Issue #66: 説明の中の画像の説明も含める（markdown-it-py は alt="outer inner" と描画する）
        self.assertEqual(
            self.anchors("# ![outer ![inner](i.png)](o.png)\n"), ["outer-inner"]
        )
        self.assertEqual(
            self.anchors("# ![a ![b ![c](1.png)](2.png)](3.png)\n"), ["a-b-c"]
        )
        self.assertEqual(
            self.anchors("# x ![a `k` ![b](1.png)](2.png) y\n"), ["x-a-k-b-y"]
        )

    def test_entity_is_expanded_before_removal(self):
        self.assertEqual(self.anchors("# &amp; x &copy;\n"), ["-x-"])

    def test_section_id_is_part_of_the_text(self):
        self.assertEqual(self.anchors(f"# Title {ID_A}\n"), ["title-dlid-0123456789ab"])

    def test_setext_multiline_newline_is_removed(self):
        self.assertEqual(
            self.anchors("Line one\nLine two\n===\n"), ["line-oneline-two"]
        )

    def test_duplicates_get_numbers(self):
        self.assertEqual(
            self.anchors("# Foo\n# Foo\n# Foo\n"), ["foo", "foo-1", "foo-2"]
        )

    def test_replacing_a_legacy_id_with_a_comment_id_renumbers_the_same_headings(self):
        # 旧形式の ID はアンカーに含まれるので連番に入らず、コメント形式の ID は含まれないので入る
        self.assertEqual(
            self.anchors("# Foo dl-aaaaaa\n# Foo\n# Foo\n"),
            ["foo-dl-aaaaaa", "foo", "foo-1"],
        )
        self.assertEqual(
            self.anchors("# Foo<!-- dl-bbbbbb -->\n# Foo\n# Foo\n"),
            ["foo", "foo-1", "foo-2"],
        )

    def test_duplicate_numbers_collide_like_the_original_rule(self):
        self.assertEqual(
            self.anchors("# Foo\n# Foo\n# Foo-1\n# Foo 1\n"),
            ["foo", "foo-1", "foo-1-1", "foo-1-2"],
        )

    def test_anchor_base_has_no_numbering(self):
        self.assertEqual(markdown_reader.anchor_base("Foo Bar"), "foo-bar")

    def test_headings_in_code_blocks_do_not_take_numbers(self):
        self.assertEqual(
            self.anchors("# Foo\n\n```\n# Foo\n```\n\n# Foo\n"), ["foo", "foo-1"]
        )


class AnchorBeforeIdTest(unittest.TestCase):
    """`Heading.anchor_before_id`: [セクション ID]を付ける前の見出しが持っていたアンカー（Issue #39）。"""

    def pairs(self, text):
        return [(h.anchor, h.anchor_before_id) for h in read_document(text).headings]

    def test_equals_the_anchor_without_a_section_id(self):
        self.assertEqual(self.pairs("# Foo Bar\n"), [("foo-bar", "foo-bar")])

    def test_is_the_anchor_the_heading_had_before_the_section_id(self):
        for section_id in ("dl-3n8q2v", "DLID-0123456789ab"):
            with self.subTest(section_id=section_id):
                with_id = read_document(f"# Foo Bar {section_id}\n").headings[0]
                without_id = read_document("# Foo Bar\n").headings[0]
                self.assertNotEqual(with_id.anchor, with_id.anchor_before_id)
                self.assertEqual(with_id.anchor_before_id, without_id.anchor)

    def test_markup_and_punctuation_follow_the_same_rule_as_the_anchor(self):
        text = "# **Bold** `code` (x)! dl-3n8q2v\n"
        self.assertEqual(
            read_document(text).headings[0].anchor_before_id,
            read_document("# **Bold** `code` (x)!\n").headings[0].anchor,
        )

    def test_duplicates_are_numbered_without_the_section_ids(self):
        # 付与前は `foo`・`foo-1`・`foo-2`。付与後の `anchor` は見出しごとに異なる（番号は付かない）
        text = "# Foo dl-aaaaaa\n# Foo dl-bbbbbb\n# Foo dl-cccccc\n"
        self.assertEqual(
            [h.anchor_before_id for h in read_document(text).headings],
            ["foo", "foo-1", "foo-2"],
        )

    def test_headings_with_and_without_a_section_id_share_one_numbering(self):
        text = "# Foo\n# Foo dl-aaaaaa\n"
        self.assertEqual(
            [h.anchor_before_id for h in read_document(text).headings],
            ["foo", "foo-1"],
        )


class DefinitionUseTest(unittest.TestCase):
    def test_links_tell_whether_they_use_a_definition(self):
        text = (
            "---\ntitle: t\n---\n"
            '[a][r] [b](x.md "t") [r][] [r] <https://example.com>\n'
            "\n"
            '[r]:\n  y.md\n  "u"\n'
        )
        self.assertEqual(
            [(link.href, link.uses_definition) for link in read_document(text).links],
            [
                ("y.md", True),
                ("x.md", False),
                ("y.md", True),
                ("y.md", True),
                ("https://example.com", False),
            ],
        )

    def test_an_inline_link_equal_to_the_definition_does_not_use_it(self):
        text = '[a](y.md "u") [b][r]\n\n[r]: y.md "u"\n'
        self.assertEqual(
            [link.uses_definition for link in read_document(text).links], [False, True]
        )


class DuplicateDefinitionTest(unittest.TestCase):
    def test_later_definitions_are_returned_with_the_original_label(self):
        text = (
            "---\ntitle: t\n---\n"
            f"[Ref {SHORT_A}]: a.md\n"
            f"> [ref  {SHORT_A}]: b.md\n"
            "\n"
            f"- [REF {SHORT_A}]: c.md\n"
            "[other]: d.md\n"
        )
        document = read_document(text)
        self.assertEqual(
            [(d.label, d.line) for d in document.duplicate_definitions],
            [(f"ref  {SHORT_A}", 4), (f"REF {SHORT_A}", 6)],
        )
        self.assertEqual(
            [reference.href for reference in document.references], ["a.md", "d.md"]
        )

    def test_a_definition_in_a_code_block_is_not_a_duplicate(self):
        text = "[r]: a.md\n\n```\n[r]: b.md\n```\n"
        self.assertEqual(read_document(text).duplicate_definitions, ())


class AnchorBaseTest(unittest.TestCase):
    def bases(self, text):
        return [
            (h.anchor, h.anchor_base, h.anchor_before_id, h.anchor_base_before_id)
            for h in read_document(text).headings
        ]

    def test_a_heading_that_ends_with_a_number_is_not_the_same_name(self):
        self.assertEqual(
            self.bases("# 手順-1\n\n# 手順\n\n# 手順\n"),
            [
                ("手順-1", "手順-1", "手順-1", "手順-1"),
                ("手順", "手順", "手順", "手順"),
                ("手順-2", "手順", "手順-2", "手順"),
            ],
        )

    def test_the_base_before_the_section_id_is_kept_apart(self):
        self.assertEqual(
            self.bases(f"# A {SHORT_A}\n\n# A <!-- {SHORT_B} -->\n"),
            [
                (f"a-{SHORT_A}", f"a-{SHORT_A}", "a", "a"),
                ("a-", "a-", "a-1", "a"),
            ],
        )


class ExplicitAnchorTest(unittest.TestCase):
    def test_id_and_name_of_a_elements_outside_code(self):
        text = (
            '<a id="block"></a>\n\n文 <a name="inline"></a> <span id="other"></span>\n\n'
            '```\n<a id="code"></a>\n```\n'
        )
        self.assertEqual(
            read_document(text).explicit_anchors, frozenset({"block", "inline"})
        )


class ReadCommentsTest(unittest.TestCase):
    def comments(self, text):
        document = read_document(text)
        for comment in document.comments:
            source = "".join(document.lines[comment.start_line : comment.end_line + 1])
            self.assertTrue(source[comment.start_column :].startswith(comment.text))
            before_end = "".join(document.lines[: comment.end_line])
            end = len(before_end) + comment.end_column
            self.assertTrue(text[:end].endswith(comment.text))
        return [
            (c.text, c.start_line, c.start_column, c.end_line, c.end_column)
            for c in document.comments
        ]

    def test_comments_in_an_html_block(self):
        self.assertEqual(
            self.comments(
                "---\nk: v\n---\n<!-- a --> <!-- b -->\n\n<div>\n x<!-- c -->\n"
            ),
            [
                ("<!-- a -->", 3, 0, 3, 10),
                ("<!-- b -->", 3, 11, 3, 21),
                ("<!-- c -->", 6, 2, 6, 12),
            ],
        )

    def test_a_multiline_comment(self):
        self.assertEqual(
            self.comments("<!-- a\n\nb --> c\n"), [("<!-- a\n\nb -->", 0, 0, 2, 5)]
        )
        self.assertEqual(
            self.comments("x <!-- a\r\n  b --> c\r\n"),
            [("<!-- a\r\n  b -->", 0, 2, 1, 7)],
        )

    def test_an_unclosed_comment_ends_with_its_html_block(self):
        self.assertEqual(self.comments("<!-- a\nb \n"), [("<!-- a\nb ", 0, 0, 1, 2)])
        self.assertEqual(self.comments("<!-- a\n\n"), [("<!-- a\n", 0, 0, 1, 0)])
        self.assertEqual(
            self.comments("<div><!-- a\nb\n\nc\n"), [("<!-- a\nb", 0, 5, 1, 1)]
        )
        self.assertEqual(
            self.comments("> <!-- a\n> b\n\nc -->\n"), [("<!-- a\n> b", 0, 2, 1, 3)]
        )

    def test_an_unclosed_comment_in_a_paragraph_is_text(self):
        self.assertEqual(self.comments("x <!-- a\n\nb -->\n"), [])

    def test_the_shortest_comments(self):
        self.assertEqual(
            self.comments("<!--> x -->\n\n<!---> y -->\n\n<!---->\n"),
            [
                ("<!-->", 0, 0, 0, 5),
                ("<!--->", 2, 0, 2, 6),
                ("<!---->", 4, 0, 4, 7),
            ],
        )

    def test_columns_count_the_removed_marks_and_indents(self):
        for text, expected in (
            ("> a <!-- b -->  \n", (0, 4)),
            (">   > a\n>  >  b <!-- b -->\n", (1, 8)),
            ("- a\n    b <!-- b -->\n", (1, 6)),
            ("- > <!-- b -->\n", (0, 4)),
            ("1.\t<!-- b -->\n", (0, 3)),
            ("-\ta\n\n\t\t<div>\n", None),
            ("   a <!-- b -->\n", (0, 5)),
            ("a\u3000<!-- b -->\u3000\n", (0, 2)),
            ("\u3000\na <!-- b -->\n", (1, 2)),
            ("\0a <!-- b -->\n", (0, 3)),
        ):
            with self.subTest(text=text):
                found = [(c[1], c[2]) for c in self.comments(text)]
                self.assertEqual(found, [] if expected is None else [expected])

    def test_comments_in_headings_are_marked(self):
        text = (
            "# A <!-- a --> ##\n\n"
            "S <!-- b -->\nT <!-- c -->\n===\n\n"
            "> ## Q<!-- d -->\n> <!-- e -->\n"
        )
        self.assertEqual(
            [
                (c.text, c.start_line, c.start_column, c.in_heading)
                for c in read_document(text).comments
            ],
            [
                ("<!-- a -->", 0, 4, True),
                ("<!-- b -->", 2, 2, True),
                ("<!-- c -->", 3, 2, True),
                ("<!-- d -->", 6, 6, True),
                ("<!-- e -->", 7, 2, False),
            ],
        )

    def test_examples_in_code_are_not_comments(self):
        for text in (
            "```\n<!-- a -->\n```\n",
            "    <!-- a -->\n",
            "`<!-- a -->`\n",
            "\\<!-- a -->\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.comments(text), [])

    def test_the_same_string_in_code_is_not_mistaken_for_the_comment(self):
        self.assertEqual(
            self.comments("`<!-- a -->` <!-- a --> `<!-- a -->`\n"),
            [("<!-- a -->", 0, 13, 0, 23)],
        )
        self.assertEqual(
            self.comments("```\n<!-- a -->\n```\n\n`<!-- a -->`\nx <!-- a -->\n"),
            [("<!-- a -->", 5, 2, 5, 12)],
        )

    def test_comments_in_links_and_image_descriptions(self):
        self.assertEqual(
            [
                c[1:3]
                for c in self.comments(
                    "[a <!-- a -->](b.md) ![c ![d <!-- b -->](e.png)\n<!-- c -->](f.png)\n"
                )
            ],
            [(0, 3), (0, 29), (1, 0)],
        )

    def test_positions_in_random_documents(self):
        for text in random_documents(1000):
            with self.subTest(text=text):
                for comment, *_position in self.comments(text):
                    self.assertTrue(comment.startswith("<!--"))
                    # 閉じていないコメントのほかは、最初の `-->` で終わる
                    self.assertIn(comment.find("-->"), (-1, len(comment) - 3))


class ReadDirectMentionsTest(unittest.TestCase):
    def mentions(self, text):
        return [
            (mention.dlid, mention.line)
            for mention in markdown_reader.read_direct_mentions(read_document(text))
        ]

    def test_lines_in_paragraph_list_quote_table_and_heading(self):
        text = (
            f"---\ndoc_link_id: {ID_B}\n---\n"
            f"a\nb {SHORT_A}\n\n"
            f"- x\n  y {ID_A}\n\n"
            f"> q\n> r {SHORT_A}\n\n"
            f"| h |\n| - |\n| {SHORT_B} |\n\n"
            f"## 見出し {SHORT_B} の途中<!-- {ID_C} -->\n"
        )
        self.assertEqual(
            self.mentions(text),
            [(SHORT_A, 4), (ID_A, 7), (SHORT_A, 10), (SHORT_B, 14), (SHORT_B, 16)],
        )

    def test_not_mentions(self):
        for text in (
            f"---\ndoc_link_id: {SHORT_A}\n---\n",
            f"# h<!-- {SHORT_A} -->\n",
            f"# h {SHORT_A}\n",
            f"h {SHORT_A}\n===\n",
            f'[{SHORT_A}][r]\n\n[r]: b.md "{SHORT_B}"\n',
            f"[x][{SHORT_A}]\n\n[{SHORT_A}]: b.md\n",
            f'[x]({SHORT_A}.md "{SHORT_B}")\n',
            f'![{SHORT_A}](x.png "{SHORT_B}")\n',
            f"<https://example.com/{SHORT_A}>\n",
            f"`{SHORT_A}`\n",
            f"```\n{SHORT_A}\n```\n",
            f"    {SHORT_A}\n",
            f"x{SHORT_A} {SHORT_A}0\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.mentions(text), [])

    def test_text_next_to_excluded_ranges_keeps_its_line(self):
        text = f"`a\nb` [x\ny](b.md\n'{SHORT_B}') {SHORT_A}\n"
        self.assertEqual(self.mentions(text), [(SHORT_A, 3)])

    def test_html_is_counted(self):
        self.assertEqual(self.mentions(f"a <!-- {SHORT_A} -->\n"), [(SHORT_A, 0)])
        self.assertEqual(self.mentions(f"<div>\n{SHORT_A}\n</div>\n"), [(SHORT_A, 1)])

    def test_a_comment_in_a_line_does_not_change_what_is_excluded(self):
        text = (
            f"文 <!-- {SHORT_A} --> `<!-- {SHORT_B} -->` "
            f"[x <!-- {ID_A} -->](b.md) <!-- a\n{ID_B} -->\n"
        )
        self.assertEqual(self.mentions(text), [(SHORT_A, 0), (ID_B, 1)])
        self.assertEqual(
            [
                (found.dlid, found.line, found.reason)
                for found in markdown_reader.read_uncounted_mentions(
                    read_document(text)
                )
            ],
            [
                (SHORT_B, 0, markdown_reader.UNCOUNTED_INLINE_CODE),
                (ID_A, 0, markdown_reader.UNCOUNTED_LINK),
            ],
        )

    def test_an_undefined_label_is_plain_text(self):
        self.assertEqual(self.mentions(f"[x][{SHORT_A}]\n"), [(SHORT_A, 0)])

    def test_the_same_dlid_on_a_line_is_returned_once(self):
        self.assertEqual(
            self.mentions(f"{SHORT_A} {SHORT_A}\n{SHORT_A}\n"),
            [(SHORT_A, 0), (SHORT_A, 1)],
        )


if __name__ == "__main__":
    unittest.main()
