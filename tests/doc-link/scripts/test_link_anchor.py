import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJECT_ROOT / "plugins" / "doc-link" / "scripts"))

import link_anchor  # noqa: E402
from markdown_reader import read_document  # noqa: E402

BEFORE = "# A\n\n## Example\n\nbody\n"
AFTER = "---\ndoc_link_id: dl-aaaaaa\n---\n\n# A dl-bbbbbb\n\n## Example dl-cccccc\n\nbody\n"


class LinksOfTest(unittest.TestCase):
    def links(self, text):
        return [
            (link.kind, link.path, link.fragment, link.title, link.line)
            for link in link_anchor.links_of(read_document(text))
        ]

    def test_inline_links_and_definitions_are_returned(self):
        text = '[a](x.md#f "t") and [b][r]\n\n[r]: y.md#g\n'
        self.assertEqual(
            self.links(text),
            [
                ("definition", "y.md", "g", "", 2),
                ("inline", "x.md", "f", "t", 0),
            ],
        )

    def test_definitions_with_a_dlid_title_are_formal_references_and_not_returned(self):
        self.assertEqual(self.links('[r]: y.md "abc123abc123 dl-3n8q2v"\n'), [])

    def test_links_with_a_scheme_are_not_returned(self):
        self.assertEqual(self.links("[a](https://example.com/x#f)\n"), [])

    def test_a_same_document_link_has_an_empty_path(self):
        self.assertEqual(self.links("[a](#f)\n"), [("inline", "", "f", "", 0)])

    def test_a_link_inside_a_label_or_an_image_description_adds_no_other_link(self):
        # 定義の行が無いものとして読むと、元の文書に無いインラインリンク `x.md` が現れる書き方
        for text in (
            "[a [b][r] c](x.md)\n\n[r]: y.md\n",
            "![d [b](x.md) c][r]\n\n[r]: y.md\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(
                    self.links(text), [("definition", "y.md", None, "", 2)]
                )

    def test_a_use_of_a_label_defined_twice_is_not_an_inline_link(self):
        text = "[a][r]\n\n[r]: y.md\n[r]: z.md\n"
        self.assertEqual(self.links(text), [("definition", "y.md", None, "", 2)])

    def test_percent_encoding_is_decoded(self):
        self.assertEqual(
            self.links("[a](x%20y.md#%E6%97%A5)\n"), [("inline", "x y.md", "日", "", 0)]
        )


class ResolveLinkTest(unittest.TestCase):
    def test_relative_to_the_source(self):
        self.assertEqual(
            link_anchor.resolve_link("docs/a/b.md", "../c.md"), "docs/c.md"
        )

    def test_outside_the_root_is_none(self):
        self.assertIsNone(link_anchor.resolve_link("a.md", "../x.md"))

    def test_absolute_path_is_none(self):
        self.assertIsNone(link_anchor.resolve_link("a.md", "/x.md"))


class LocateFragmentTest(unittest.TestCase):
    def locate(self, text, fragment):
        return link_anchor.locate_fragment(read_document(text), fragment)

    def test_current_anchor_resolves_to_the_heading(self):
        kind, index = self.locate(AFTER, "example-dl-cccccc")
        self.assertEqual((kind, index), (link_anchor.LOCATED_HEADING, 1))

    def test_explicit_anchor(self):
        text = '<a id="sec-1"></a>\n\n## Example dl-cccccc\n'
        self.assertEqual(
            self.locate(text, "sec-1"), (link_anchor.LOCATED_EXPLICIT, None)
        )

    def test_the_anchor_before_the_section_id_is_recovered(self):
        self.assertEqual(
            self.locate(AFTER, "example"), (link_anchor.LOCATED_BEFORE_ID, 1)
        )

    def test_an_unrelated_fragment_is_not_located(self):
        self.assertEqual(
            self.locate(AFTER, "nothing"), (link_anchor.LOCATED_NONE, None)
        )

    def test_a_heading_without_a_section_id_keeps_its_anchor(self):
        self.assertEqual(
            self.locate(BEFORE, "example"), (link_anchor.LOCATED_HEADING, 1)
        )

    def test_a_current_anchor_wins_over_a_before_id_anchor(self):
        # 1 つ目の見出しの付与前のアンカー `foo` が、2 つ目の見出し（ID なし）の現在のアンカーと同じ
        text = "# Foo dl-aaaaaa\n\n# Foo\n"
        kind, index = self.locate(text, "foo")
        self.assertEqual((kind, index), (link_anchor.LOCATED_HEADING, 1))


if __name__ == "__main__":
    unittest.main()
