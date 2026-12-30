"""`link_writer`（リンク定義の書き直しと検証）のテスト。書き込みの失敗は、`test_update_links.py` が入口から確かめる。"""

import sys
import unittest
from dataclasses import replace
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(
    0,
    str(PROJECT_ROOT / "plugins" / "doc-link" / "skills" / "update-links" / "scripts"),
)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_support import ProjectTestCase  # noqa: E402

import definition_position  # noqa: E402
import link_writer  # noqa: E402
from link_rewrite_plan import DocumentPlan, Rewrite  # noqa: E402
from markdown_reader import read_document  # noqa: E402

TITLE = "0123456789ab dl-3n8q2v"


def plan_of(text, *values, path="m.md"):
    """`text` のリンク定義に、順に `values`（`title`・`path`・`fragment` の辞書）を書く計画。空の辞書は書かない。"""
    positions = definition_position.read_definition_positions(read_document(text))
    rewrites = []
    for position, value in zip(positions, values, strict=True):
        if not value:
            continue
        spans = {
            name: replace(span, line=span.line + 1)
            for name, span in vars(position).items()
            if isinstance(span, definition_position.Span)
        }
        one_based = replace(position, line=position.line + 1, **spans)
        rewrites.append(
            Rewrite(
                definition=one_based,
                title=value.get("title"),
                path=value.get("path"),
                fragment=value.get("fragment"),
                source_doc_id=None,
                target_before="",
                resolved_path="",
                dlid="dl-3n8q2v",
            )
        )
    return DocumentPlan(path, text.encode("utf-8"), tuple(rewrites))


class RenderTest(unittest.TestCase):
    """書いた後の内容（DES-016 §6.1）。"""

    def assert_rendered(self, before, after, **values):
        plan = plan_of(before, values)
        data = link_writer.render(plan)
        self.assertEqual(data.decode("utf-8"), after)
        self.assertEqual(link_writer.verify(plan, data, data), [])

    def test_the_example_with_angle_brackets(self):
        self.assert_rendered(
            "[label]: <../foo bar.md#old>\n",
            f'[label]: <../foo bar.md#new> "{TITLE}"\n',
            title=TITLE,
            fragment="new",
        )

    def test_the_example_with_a_moved_document(self):
        self.assert_rendered(
            f'[label]: ../foo.md#見出し "{TITLE}"\n',
            f'[label]: ../bar/foo%20bar.md#見出し "{TITLE}"\n',
            path="../bar/foo bar.md",
        )

    def test_only_the_title_is_added(self):
        for before, after in (
            ("[a]: a.md\n", f'[a]: a.md "{TITLE}"\n'),
            ("[a]: a.md", f'[a]: a.md "{TITLE}"'),
            ("[a]: a.md  \n", f'[a]: a.md "{TITLE}"  \n'),
            ("[a]:\n  a.md\n", f'[a]:\n  a.md "{TITLE}"\n'),
            ("> - [a]: <a.md>\n", f'> - [a]: <a.md> "{TITLE}"\n'),
        ):
            with self.subTest(before=before):
                self.assert_rendered(before, after, title=TITLE)

    def test_every_value_at_once(self):
        self.assert_rendered(
            "[a.md]: a.md?q=1#a.md\n",
            f'[a.md]: ../b.md?q=1#節 "{TITLE}"\n',
            title=TITLE,
            path="../b.md",
            fragment="節",
        )

    def test_a_missing_fragment_is_added_with_its_mark(self):
        for before, after in (
            ("[a]: a.md?q=1\n", '[a]: a.md?q=1#節 "T"\n'),
            ("[a]: <a b.md>\n", '[a]: <a b.md#節> "T"\n'),
            ("[a]: a.md#\n", '[a]: a.md#節 "T"\n'),
        ):
            with self.subTest(before=before):
                self.assert_rendered(before, after, title="T", fragment="節")

    def test_an_empty_path_gets_the_path_before_the_fragment(self):
        self.assert_rendered("[a]: #節\n", "[a]: b.md#節\n", path="b.md")
        self.assert_rendered(
            "[a]: #古い\n", "[a]: b.md#節\n", path="b.md", fragment="節"
        )

    def test_only_ascii_that_can_break_the_parse_is_encoded(self):
        self.assert_rendered(
            "[a]: a.md#x\n",
            "[a]: ../%28%E3%81%82%29.md#x\n".replace("%E3%81%82", "あ"),
            path="../(あ).md",
        )
        self.assert_rendered(
            "[a]: a.md#x\n",
            "[a]: 100%25%3F%23%3C%3E%22%5C%26~_-.md#x\n",
            path='100%?#<>"\\&~_-.md',
        )

    def test_newlines_the_mark_and_the_other_bytes_are_kept(self):
        before = "\ufeff# 題\r\n\n[a]: a.md  \r\n[b]: b.md\n\r\n[c]: c.md\r"
        plan = plan_of(before, {"title": TITLE}, {}, {"path": "日 本.md"})
        data = link_writer.render(plan)
        self.assertEqual(
            data.decode("utf-8"),
            before.replace("a.md ", f'a.md "{TITLE}" ').replace("c.md", "日%20本.md"),
        )
        self.assertEqual(link_writer.verify(plan, data, data), [])


class VerifyTest(unittest.TestCase):
    """書いた後の検証（DES-016 §6.2 の 3 点）。"""

    TEXT = (
        "---\ndoc_link_id: dl-000001\n---\n# 題\n\n[i](x.md) 本文\n\n"
        "[a]: a.md#x\n[b]: b.md\n[b]: c.md\n"
    )

    def problems(self, old, new):
        """作った内容そのものに、計画に無い違い（`old` → `new`）が入ったときの、検証の結果。"""
        plan = plan_of(self.TEXT, {"title": TITLE}, {}, {})
        data = link_writer.render(plan).decode("utf-8")
        self.assertIn(old, data)
        broken = data.replace(old, new).encode("utf-8")
        return link_writer.verify(plan, broken, broken)

    def test_the_planned_content_passes(self):
        self.assertEqual(self.problems("本文", "本文"), [])

    def test_content_that_differs_from_the_built_one_is_located(self):
        plan = plan_of(self.TEXT, {"title": TITLE}, {}, {})
        data = link_writer.render(plan)
        current = data.replace("本文".encode(), "本".encode())
        self.assertEqual(
            link_writer.verify(plan, data, current), [("6 行目", "書いた内容と違う")]
        )
        self.assertEqual(
            link_writer.verify(plan, data, data + b"x\n"),
            [(link_writer.WHOLE_DOCUMENT, "書いた内容と違う")],
        )

    def test_a_planned_value_that_is_not_in_the_result_is_found(self):
        for old, new in (
            (f' "{TITLE}"', ""),
            (TITLE, "別の title"),
            ("a.md#x", "z.md#x"),
            ("a.md#x", "a.md#y"),
            ("a.md#x", "a.md"),
            ("a.md#x", "a.md?q#x"),
            ("[a]:", "[z]:"),
        ):
            with self.subTest(new=new):
                self.assertIn("8 行目", dict(self.problems(old, new)))

    def test_every_other_definition_must_be_the_same_including_the_unused_one(self):
        self.assertIn("9 行目", dict(self.problems("b.md", "z.md")))
        self.assertIn("10 行目", dict(self.problems("c.md", "z.md")))

    def test_a_definition_that_disappears_is_found(self):
        self.assertIn("リンク定義", dict(self.problems("[b]: c.md", "b c.md")))

    def test_headings_frontmatter_and_inline_links_must_be_the_same(self):
        for old, new, name in (
            ("# 題", "# 別", "見出し"),
            ("dl-000001", "dl-000002", "frontmatter"),
            ("(x.md)", "(y.md)", "インラインリンク"),
        ):
            with self.subTest(name=name):
                self.assertIn(name, dict(self.problems(old, new)))


class ApplyTest(ProjectTestCase):
    def test_an_empty_plan_does_not_touch_the_document(self):
        self.write("m.md", "[a]: a.md\n")
        result = link_writer.apply_plan(self.root, [DocumentPlan("m.md", b"other", ())])
        self.assertEqual(result, link_writer.WriteResult((), ()))
        self.assertEqual(self.work_files(), [])

    def test_the_target_after_is_read_from_the_written_document(self):
        text = "[a]: a.md#x\n"
        self.write("m.md", text)
        plan = plan_of(text, {"path": "日 本/(b).md"})
        result = link_writer.apply_plan(self.root, [plan])
        self.assertEqual(
            [item.target_after for item in result.written], ["日 本/(b).md#x"]
        )
        self.assertEqual(self.work_files(), [])


if __name__ == "__main__":
    unittest.main()
