"""`satisfies_writer`（[充足の宣言]の書き込みと検証）のテスト。REQ-009「書き込みの境界」、DES-019 §9.2・§9.3。"""

import contextlib
import stat
import sys
import unittest
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parents[3] / "plugins" / "doc-link"
sys.path.insert(0, str(PLUGIN / "skills" / "update-satisfies" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from markdown_samples import insert_after_heading, random_documents  # noqa: E402
from project_support import ProjectTestCase  # noqa: E402

import document_replace  # noqa: E402
import satisfies_writer as writer  # noqa: E402
from content_hash import document_content_hash, section_content_hashes  # noqa: E402
from project_documents import Document  # noqa: E402
from satisfies import SatisfiedTarget  # noqa: E402
from satisfies_plan import DocumentPlan, SectionPlan  # noqa: E402

D1, D2, D3 = "dl-ddddd1", "dl-ddddd2", "dl-ddddd3"
ONE = (SatisfiedTarget("dl-aaaaa1", "0a1b2c"),)
TWO = (SatisfiedTarget("dl-aaaaa2"), SatisfiedTarget("dl-aaaaa1", "ffffff"))
ONE_TEXT = "<!-- satisfies: dl-aaaaa1(0a1b2c) -->"
TWO_TEXT = "<!-- satisfies: dl-aaaaa2 dl-aaaaa1(ffffff) -->"


def plan_of(text, targets_of, path="m.md"):
    """`text` の、見出しの添字から新しい[満たす先]への対応 `targets_of` を書く計画。"""
    document = Document(path, text)
    sections = []
    for index, targets in targets_of.items():
        heading = document.parsed.headings[index]
        before, faults = document.declarations.of_section(heading)
        assert not faults
        sections.append(SectionPlan(heading, before, targets))
    return DocumentPlan(path, document, tuple(sections))


def written(text, targets_of):
    """書いた後の文書。検証を通ることも確かめる。"""
    plan = plan_of(text, targets_of)
    data = writer.render(plan)
    problems = writer.verify(plan, data, data)
    assert problems == [], (text, data, problems)
    return data.decode("utf-8")


class RenderTest(unittest.TestCase):
    """書く位置と消す範囲（§9.2）。"""

    def assert_added(self, before, after, index=0):
        self.assertEqual(written(before, {index: ONE}), after)
        self.assertEqual(written(after, {index: ()}), before)

    def test_adding(self):
        for before, after in (
            ("# A\n\n本文\n", f"# A\n\n{ONE_TEXT}\n\n本文\n"),
            ("# A\n本文\n", f"# A\n{ONE_TEXT}\n\n本文\n"),
            ("# A\n\n\n\n本文", f"# A\n\n\n\n{ONE_TEXT}\n\n本文"),
            ("# A\n\n# B\n", f"# A\n\n{ONE_TEXT}\n\n# B\n"),
            ("A\n===\n\n本文\n", f"A\n===\n\n{ONE_TEXT}\n\n本文\n"),
        ):
            with self.subTest(before=before):
                self.assert_added(before, after)

    def test_adding_at_the_end_of_the_document(self):
        for before, after in (
            ("# A\n", f"# A\n{ONE_TEXT}\n"),
            ("# A\n\n", f"# A\n\n{ONE_TEXT}\n"),
            ("# A", f"# A\n{ONE_TEXT}"),
            ("# A\n  ", f"# A\n  \n{ONE_TEXT}"),
        ):
            with self.subTest(before=before):
                self.assert_added(before, after)

    def test_adding_in_a_quote_and_a_list(self):
        for before, after in (
            ("> # A\n>\n> 文\n", f"> # A\n>\n> {ONE_TEXT}\n>\n> 文\n"),
            ("- # A\n\n  文\n", f"- # A\n\n  {ONE_TEXT}\n\n  文\n"),
            ("10. A\n    ===\n", f"10. A\n    ===\n    {ONE_TEXT}\n"),
            ("> - A A\n>   ===\n", f"> - A A\n>   ===\n>   {ONE_TEXT}\n"),
        ):
            with self.subTest(before=before):
                self.assert_added(before, after)

    def test_wide_spaces_before_the_text_of_a_heading_are_not_the_prefix(self):
        space = "\u3000" * 4
        self.assert_added(
            f"{space}題\n===\n\n文\n", f"{space}題\n===\n\n{ONE_TEXT}\n\n文\n"
        )

    def test_the_line_end_follows_the_heading(self):
        for before, after in (
            ("# A\r\n文\r\n", f"# A\r\n{ONE_TEXT}\r\n\r\n文\r\n"),
            ("文\n# A\r\n文\n", f"文\n# A\r\n{ONE_TEXT}\r\n\r\n文\n"),
            ("文\r\n# A", f"文\r\n# A\r\n{ONE_TEXT}"),
            ("# A\r文\r", f"# A\r{ONE_TEXT}\r\r文\r"),
        ):
            with self.subTest(before=before):
                self.assert_added(before, after)

    def test_frontmatter_and_the_byte_order_mark_are_kept(self):
        self.assert_added(
            "---\ndoc_link_id: dl-000001\n---\n# A\n",
            f"---\ndoc_link_id: dl-000001\n---\n# A\n{ONE_TEXT}\n",
        )
        self.assert_added("\ufeff文\n\n# A\n", f"\ufeff文\n\n# A\n{ONE_TEXT}\n")

    def test_replacing_changes_only_the_comment(self):
        for before, after in (
            (f"# A\n\n{TWO_TEXT}  \n\n\n文\n", f"# A\n\n{ONE_TEXT}  \n\n\n文\n"),
            (f"# A\n  {TWO_TEXT}\r\n文\n", f"# A\n  {ONE_TEXT}\r\n文\n"),
            (f"> # A\n> {TWO_TEXT} \n> 文\n", f"> # A\n> {ONE_TEXT} \n> 文\n"),
            (f"# A\n{TWO_TEXT}", f"# A\n{ONE_TEXT}"),
        ):
            with self.subTest(before=before):
                self.assertEqual(written(before, {0: ONE}), after)

    def test_clearing_removes_every_following_blank_line_and_nothing_else(self):
        for before, after in (
            (f"# A\n\n{ONE_TEXT}\n\n \n\n文\n", "# A\n\n文\n"),
            (f"# A\n{ONE_TEXT}\n文\n", "# A\n文\n"),
            (f"> # A\n> {ONE_TEXT}\n>\n> 文\n", "> # A\n> 文\n"),
            (f"# A\n{ONE_TEXT}\n\n<!-- memo -->\n\n文\n", "# A\n<!-- memo -->\n\n文\n"),
            (f"# A\r\n\r\n{ONE_TEXT}", "# A\r\n"),
        ):
            with self.subTest(before=before):
                self.assertEqual(written(before, {0: ()}), after)

    def test_several_sections_at_once(self):
        before = f"# A\n\n文\n\n# B\n{TWO_TEXT}\n\n文\n\n# C\n\n# D\n{ONE_TEXT}"
        self.assertEqual(
            written(before, {3: (), 0: ONE, 2: TWO, 1: ONE}),
            f"# A\n\n{ONE_TEXT}\n\n文\n\n# B\n{ONE_TEXT}\n\n文\n\n"
            f"# C\n\n{TWO_TEXT}\n\n# D",
        )


class RandomDocumentsTest(unittest.TestCase):
    """部品を無作為に並べた文書に、書いて読む・変える・消す（DES-019 §11）。"""

    def assert_same_hashes(self, text, original):
        self.assertEqual(
            (document_content_hash(text), section_content_hashes(text)), original
        )

    def targets_in(self, text):
        """見出しの添字ごとの、読めた[満たす先]。宣言の無い節は入らない。"""
        document = Document("m.md", text)
        self.assertEqual(document.declarations.faults, ())
        headings = document.parsed.headings
        return {
            headings.index(declaration.heading): declaration.targets
            for declaration in document.declarations.declarations
        }

    def test_each_heading(self):
        seen = {"crlf": 0, "open": 0, "all": 0}
        for text in random_documents(400, seed=4):
            original = document_content_hash(text), section_content_hashes(text)
            for index in range(len(original[1])):
                with self.subTest(text=text, index=index):
                    added = written(text, {index: ONE})
                    self.assertEqual(added, insert_after_heading(text, index, ONE_TEXT))
                    self.assertEqual(self.targets_in(added), {index: ONE})
                    self.assert_same_hashes(added, original)

                    changed = written(added, {index: TWO})
                    self.assertEqual(changed, added.replace(ONE_TEXT, TWO_TEXT))
                    self.assertEqual(self.targets_in(changed), {index: TWO})
                    self.assert_same_hashes(changed, original)

                    self.assertEqual(written(changed, {index: ()}), text)
                seen["all"] += 1
                seen["crlf"] += "\r\n" in text
                seen["open"] += not text.endswith("\n")
        self.assertGreater(seen["all"], 300)
        self.assertGreater(min(seen.values()), 50)

    def test_every_heading_of_a_document_at_once(self):
        compared = 0
        for text in random_documents(500, seed=5):
            original = document_content_hash(text), section_content_hashes(text)
            count = len(original[1])
            if count < 2:
                continue
            with self.subTest(text=text):
                every = dict.fromkeys(range(count), ONE)
                added = written(text, every)
                expected = text
                for index in reversed(range(count)):
                    expected = insert_after_heading(expected, index, ONE_TEXT)
                self.assertEqual(added, expected)
                self.assertEqual(self.targets_in(added), every)
                self.assert_same_hashes(added, original)

                # 消すことと変えることを、1 回の書き込みに混ぜる
                odd = {index: TWO for index in range(1, count, 2)}
                mixed = written(added, dict.fromkeys(range(0, count, 2), ()) | odd)
                self.assertEqual(self.targets_in(mixed), odd)
                self.assert_same_hashes(mixed, original)
                # 加えることと消すことを混ぜる
                even = {index: ONE for index in range(0, count, 2)}
                swapped = written(mixed, even | dict.fromkeys(odd, ()))
                self.assertEqual(self.targets_in(swapped), even)
                self.assertEqual(written(swapped, dict.fromkeys(even, ())), text)
            compared += 1
        self.assertGreater(compared, 100)


class VerifyTest(unittest.TestCase):
    """書いた後の検証（§9.3 の 5 項目）。"""

    TEXT = (
        f"# A<!-- {D1} -->\n\n本文\n\n"
        f"# B<!-- {D2} -->\n\n{TWO_TEXT}\n\n本文 <!-- memo -->\n"
    )

    def problems(self, old, new):
        """作った内容そのものに、計画に無い違い（`old` → `new`）が入ったときの、検証の結果。"""
        plan = plan_of(self.TEXT, {0: ONE})
        data = writer.render(plan).decode("utf-8")
        self.assertEqual(data.count(old), 1)
        broken = data.replace(old, new).encode("utf-8")
        return writer.verify(plan, broken, broken)

    def causes(self, old, new):
        return "; ".join(cause for _location, cause in self.problems(old, new))

    def test_the_planned_content_passes(self):
        self.assertEqual(self.problems("memo", "memo"), [])

    def test_content_that_differs_from_the_built_one_is_located(self):
        plan = plan_of(self.TEXT, {0: ONE})
        data = writer.render(plan)
        for current, location in (
            (data.replace(b"memo", b"note"), "11 行目"),
            (data + b"x\n", writer.WHOLE_DOCUMENT),
        ):
            with self.subTest(location=location):
                self.assertEqual(
                    writer.verify(plan, data, current), [(location, "書いた内容と違う")]
                )

    def test_a_planned_declaration_that_cannot_be_read_is_found(self):
        for new in ("<!-- satisfies: dl-aaaaa1 -->", "<!-- memo2 -->", "", "x"):
            with self.subTest(new=new):
                self.assertIn("計画のとおりに読めない", self.causes(ONE_TEXT, new))
        self.assertIn(
            "計画のとおりに読めない", self.causes(ONE_TEXT, f"{ONE_TEXT}\n{ONE_TEXT}")
        )

    def test_a_cleared_declaration_that_remains_is_found(self):
        plan = plan_of(self.TEXT, {1: ()})
        ((location, cause),) = writer.verify(plan, plan.source_bytes, plan.source_bytes)
        self.assertEqual(location, "5 行目の節")
        self.assertIn("計画のとおりに読めない", cause)

    def test_any_other_byte_must_be_the_same(self):
        # コメントの違いは、内容ハッシュには現れない
        ((location, cause),) = self.problems("memo", "note")
        self.assertIn("行目", location)
        self.assertIn("ほかが、書く前と違う", cause)

    def test_the_headings_and_their_ids_must_be_the_same(self):
        for old, new in ((D2, D3), ("# B", "## B"), ("# B", "# C"), ("# B", "B")):
            with self.subTest(new=new):
                self.assertIn("見出し", self.causes(old, new))

    def test_the_declarations_of_the_other_sections_must_be_the_same(self):
        for new in (ONE_TEXT.replace("0a1b2c", "000000"), "<!-- satisfies: x -->"):
            with self.subTest(new=new):
                self.assertIn("計画にない節", self.causes(TWO_TEXT, new))

    def test_the_hashes_must_be_the_same(self):
        problems = self.problems("本文 ", "別の文 ")
        self.assertIn(
            (writer.WHOLE_DOCUMENT, "文書の内容ハッシュが、書く前と違う"), problems
        )
        self.assertIn(("7 行目の節", "節の内容ハッシュが、書く前と違う"), problems)


class ApplyTest(ProjectTestCase):
    TEXT = f"# A<!-- {D1} -->\n\n文\n\n# B<!-- {D2} -->\n{TWO_TEXT}\n"

    def apply(self, *plans):
        return writer.apply_plan(self.root, plans)

    def read(self, path="m.md"):
        return (self.root / path).read_bytes().decode("utf-8")

    def test_the_written_sections_are_returned_in_the_order_of_the_plan(self):
        self.write("m.md", self.TEXT)
        result = self.apply(plan_of(self.TEXT, {1: (), 0: ONE}))
        self.assertEqual(
            result,
            writer.WriteResult(
                (
                    writer.Written(D2, "m.md", None, TWO_TEXT, None),
                    writer.Written(D1, "m.md", 3, None, ONE_TEXT),
                ),
                (),
            ),
        )
        self.assertEqual(
            self.read(),
            f"# A<!-- {D1} -->\n\n{ONE_TEXT}\n\n文\n\n# B<!-- {D2} -->\n",
        )
        self.assertEqual(self.work_files(), [])

    def test_the_line_is_that_of_the_written_document(self):
        self.write("m.md", self.TEXT)
        result = self.apply(plan_of(self.TEXT, {0: TWO, 1: ONE}))
        self.assertEqual([item.line for item in result.written], [3, 8])
        self.assertEqual(
            [(item.before, item.after) for item in result.written],
            [(None, TWO_TEXT), (TWO_TEXT, ONE_TEXT)],
        )

    def test_the_permission_is_kept(self):
        self.write("m.md", self.TEXT)
        target = self.root / "m.md"
        target.chmod(0o640)
        self.apply(plan_of(self.TEXT, {0: ONE}))
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o640)

    def test_a_link_is_kept_and_the_document_is_written(self):
        self.write("docs/a.md", self.TEXT)
        (self.root / "m.md").symlink_to(self.root / "docs" / "a.md")
        self.assertEqual(self.apply(plan_of(self.TEXT, {0: ONE})).failed, ())
        self.assertTrue((self.root / "m.md").is_symlink())
        self.assertIn(ONE_TEXT, self.read("docs/a.md"))


class WriteFailureTest(ProjectTestCase):
    """`m.md` だけに失敗が起き、前後の文書は書ける（§9.3）。"""

    TEXT = f"# A<!-- {D1} -->\n\n文\n"

    def setUp(self):
        super().setUp()
        for name in ("l.md", "m.md", "n.md"):
            self.write(name, self.TEXT)

    def fail_m(self, reverted, content=None, plans=None):
        """書き込みの結果を確かめ、`m.md` の失敗の原因を返す。`content` は、残るはずの `m.md` の内容。"""
        plans = plans or [
            plan_of(self.TEXT, {0: ONE}, name) for name in ("l.md", "m.md", "n.md")
        ]
        result = writer.apply_plan(self.root, plans)
        self.assertEqual([item.path for item in result.written], ["l.md", "n.md"])
        for name in ("l.md", "n.md"):
            self.assertIn(ONE_TEXT, (self.root / name).read_text(encoding="utf-8"))
        (failure,) = result.failed
        self.assertEqual((failure.path, failure.reverted), ("m.md", reverted))
        self.assertEqual(
            (self.root / "m.md").read_bytes(), (content or self.TEXT).encode("utf-8")
        )
        self.assertEqual(self.work_files(), [])
        return failure.reason

    @contextlib.contextmanager
    def faulty_replace(self, before=None, after=None):
        """`m.md` の最初の置き換えの前後に、処理を挟む。取り消しの置き換えには挟まない。"""
        real = document_replace.replace_document
        done = []

        def replace_document(target, data, **options):
            first = target.name == "m.md" and not done
            if first:
                done.append(target)
                if before:
                    before(target)
            real(target, data, **options)
            if first and after:
                after(target)

        with mock.patch.object(document_replace, "replace_document", replace_document):
            yield

    def test_a_read_only_document(self):
        target = self.root / "m.md"
        target.chmod(0o444)
        real = document_replace.is_writable
        # 管理者の権限で動かすと、読み取り専用の文書にも書けると判定される
        with mock.patch.object(
            document_replace,
            "is_writable",
            lambda path: path.name != "m.md" and real(path),
        ):
            self.assertIn("読み取り専用", self.fail_m(None))
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o444)

    def test_a_document_edited_after_the_plan(self):
        edited = self.TEXT + "利用者の編集\n"
        self.write("m.md", edited)
        self.assertIn("変更された", self.fail_m(None, edited))

    def test_a_document_that_is_gone(self):
        plans = [plan_of(self.TEXT, {0: ONE}, "m.md")]
        (self.root / "m.md").unlink()
        (failure,) = writer.apply_plan(self.root, plans).failed
        self.assertIn("書き込めない", failure.reason)
        self.assertIsNone(failure.reverted)

    def test_a_write_that_fails(self):
        def refuse(_target):
            raise OSError("空きが無い")

        with self.faulty_replace(before=refuse):
            self.assertIn("空きが無い", self.fail_m(None))

    def test_content_that_does_not_pass_the_check_is_reverted(self):
        real = writer.render

        def render(plan):
            data = real(plan)
            return data.replace("文".encode(), b"x") if plan.path == "m.md" else data

        (self.root / "m.md").chmod(0o640)
        with mock.patch.object(writer, "render", render):
            reason = self.fail_m(True)
        self.assertIn("検証を通らない", reason)
        self.assertIn("行目", reason)
        self.assertIn("元に戻した", reason)
        mode = (self.root / "m.md").stat().st_mode
        self.assertEqual(stat.S_IMODE(mode), 0o640)

    def test_an_edit_after_the_write_is_kept(self):
        with self.faulty_replace(
            after=lambda target: target.write_text("編集\n", encoding="utf-8")
        ):
            reason = self.fail_m(False, "編集\n")
        self.assertIn("利用者の編集", reason)


if __name__ == "__main__":
    unittest.main()
