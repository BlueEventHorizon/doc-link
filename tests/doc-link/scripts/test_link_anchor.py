import sys
import tempfile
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
        return link_anchor.locate_fragment(text, read_document(text), fragment)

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


class AnchorChangesTest(unittest.TestCase):
    def test_headings_that_got_a_section_id(self):
        self.assertEqual(
            link_anchor.anchor_changes(BEFORE, AFTER),
            {"a": "a-dl-bbbbbb", "example": "example-dl-cccccc"},
        )

    def test_headings_that_already_had_a_section_id_are_not_changes(self):
        old = "# A dl-bbbbbb\n\n## Example\n"
        new = "# A dl-bbbbbb\n\n## Example dl-cccccc\n"
        self.assertEqual(
            link_anchor.anchor_changes(old, new), {"example": "example-dl-cccccc"}
        )

    def test_reissued_legacy_id_changes_the_anchor(self):
        old = "# Foo dl-aaaaaa\n# Foo\n# Foo\n"
        new = "# Foo <!-- dl-bbbbbb -->\n# Foo\n# Foo\n"
        self.assertEqual(
            link_anchor.anchor_changes(old, new),
            {"foo-dl-aaaaaa": "foo", "foo": "foo-1", "foo-1": "foo-2"},
        )

    def test_nothing_written_is_no_change(self):
        self.assertEqual(link_anchor.anchor_changes(BEFORE, BEFORE), {})

    def test_duplicate_headings_use_the_numbered_anchor_of_the_old_document(self):
        old = "# Foo\n# Foo\n"
        new = "# Foo dl-aaaaaa\n# Foo dl-bbbbbb\n"
        self.assertEqual(
            link_anchor.anchor_changes(old, new),
            {"foo": "foo-dl-aaaaaa", "foo-1": "foo-dl-bbbbbb"},
        )

    def test_a_different_number_of_headings_is_treated_as_no_change(self):
        self.assertEqual(
            link_anchor.anchor_changes("# A\n", "# A dl-aaaaaa\n# B dl-bbbbbb\n"),
            {},
        )


class FindBrokenLinksTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))

    def scan(self, sources, changed=None):
        if changed is None:
            changed = {"docs/a.md": link_anchor.anchor_changes(BEFORE, AFTER)}
        return link_anchor.find_broken_links(self.root, changed, sources)

    def test_a_link_from_another_document_is_found_with_the_current_anchor(self):
        self.write("docs/a.md", AFTER)
        self.write("docs/b.md", "# B\n\n[x](a.md#example)\n")
        scan = self.scan(["docs/a.md", "docs/b.md"])
        self.assertEqual(
            scan.links,
            (
                link_anchor.BrokenLink(
                    "docs/b.md", 3, "a.md#example", "example-dl-cccccc"
                ),
            ),
        )

    def test_a_link_inside_the_changed_document_is_found(self):
        self.write("docs/a.md", AFTER + "\n[self](#example)\n")
        scan = self.scan(["docs/a.md"])
        self.assertEqual([link.target for link in scan.links], ["#example"])

    def test_a_link_to_a_reissued_legacy_id_is_found(self):
        before = "# Foo dl-aaaaaa\n"
        after = "# Foo <!-- dl-bbbbbb -->\n"
        self.write("docs/a.md", after + "\n[self](#foo-dl-aaaaaa)\n")
        scan = self.scan(
            ["docs/a.md"], {"docs/a.md": link_anchor.anchor_changes(before, after)}
        )
        self.assertEqual(scan.links[0].current_anchor, "foo")

    def test_a_reference_definition_is_found(self):
        self.write("docs/a.md", AFTER)
        self.write("docs/b.md", "[x][r]\n\n[r]: a.md#example\n")
        scan = self.scan(["docs/b.md"])
        self.assertEqual([link.line for link in scan.links], [3])

    def test_a_link_that_still_resolves_is_not_found(self):
        self.write("docs/a.md", AFTER)
        self.write("docs/b.md", "[x](a.md#example-dl-cccccc) [y](a.md)\n")
        self.assertEqual(self.scan(["docs/b.md"]).links, ())

    def test_a_link_to_another_document_is_not_found(self):
        self.write("docs/a.md", AFTER)
        self.write("docs/c.md", "## Example\n")
        self.write("docs/b.md", "[x](c.md#example)\n")
        self.assertEqual(self.scan(["docs/b.md"]).links, ())

    def test_an_external_link_is_not_found(self):
        self.write("docs/a.md", AFTER)
        self.write("docs/b.md", "[x](https://example.com/a.md#example)\n")
        self.assertEqual(self.scan(["docs/b.md"]).links, ())

    def test_a_fragment_of_a_heading_that_did_not_change_is_not_found(self):
        self.write("docs/a.md", AFTER)
        self.write("docs/b.md", "[x](a.md#nothing)\n")
        self.assertEqual(self.scan(["docs/b.md"]).links, ())

    def test_an_unreadable_source_is_reported(self):
        self.write("docs/a.md", AFTER)
        scan = self.scan(["docs/a.md", "docs/missing.md"])
        self.assertEqual(scan.unreadable, ("docs/missing.md",))

    def test_nothing_is_written(self):
        self.write("docs/a.md", AFTER)
        self.write("docs/b.md", "[x](a.md#example)\n")
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.scan(["docs/a.md", "docs/b.md"])
        after = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
