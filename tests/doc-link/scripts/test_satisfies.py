import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from markdown_samples import insert_after_heading, random_documents  # noqa: E402
from project_support import ProjectTestCase  # noqa: E402

from content_hash import document_content_hash, title_value  # noqa: E402
from markdown_reader import read_document  # noqa: E402
from satisfies import (  # noqa: E402
    CONFIRMATION_LENGTH,
    FAULT_KINDS,
    INVALID_FORMAT,
    MISPLACED,
    MULTIPLE,
    NOT_SECTION,
    Satisfaction,
    SatisfiedTarget,
    confirmation_matches,
    confirmation_of,
    declaration_comment,
    read_declarations,
    satisfaction_of,
)
from section_lookup import (  # noqa: E402
    RESULT_DUPLICATED,
    RESULT_NOT_FOUND,
    SectionLookup,
)

A = "dl-7k2m9p"
B = "DLID-0123456789ab"
C = "dl-4w6t8z"
OK = f"<!-- satisfies: {A} -->"
BAD = "<!-- satisfies: x -->"


def read(text):
    """（宣言の[見出し、行、並び]、誤りの[種類、見出し、行]）を返す。"""
    found = read_declarations(read_document(text))
    return (
        [
            (
                d.heading.text_without_id,
                d.line,
                [(t.dlid, t.confirmation) for t in d.targets],
            )
            for d in found.declarations
        ],
        [
            (f.kind, None if f.heading is None else f.heading.text_without_id, f.line)
            for f in found.faults
        ],
    )


class FormatTest(unittest.TestCase):
    def targets(self, comment):
        declarations, faults = read(f"# A\n\n{comment}\n")
        self.assertEqual(faults, [])
        ((_heading, _line, targets),) = declarations
        return targets

    def test_items_with_and_without_a_confirmation(self):
        for body, targets in (
            (A, [(A, None)]),
            (f"{A}(72167b)", [(A, "72167b")]),
            (f"{A}(72167b) {B} {C}(962224)", [(A, "72167b"), (B, None), (C, "962224")]),
            (f"{B}(000000)\t {A}", [(B, "000000"), (A, None)]),
        ):
            with self.subTest(body=body):
                self.assertEqual(self.targets(f"<!-- satisfies: {body} -->"), targets)

    def test_spaces_around_the_content_do_not_matter(self):
        for comment in (f"<!--satisfies:{A}-->", f"<!-- \t satisfies:   {A} \t -->"):
            with self.subTest(comment=comment):
                self.assertEqual(self.targets(comment), [(A, None)])

    def test_the_first_of_the_same_dlid_is_used(self):
        self.assertEqual(
            self.targets(f"<!-- satisfies: {A} {C} {A}(72167b) {C}(962224) -->"),
            [(A, None), (C, None)],
        )
        self.assertEqual(
            self.targets(f"<!-- satisfies: {A}(72167b) {A}(962224) {A} -->"),
            [(A, "72167b")],
        )

    def test_invalid_formats(self):
        for comment in (
            "<!-- satisfies: -->",
            "<!-- satisfies:-->",
            "<!-- satisfies: x -->",
            f"<!-- satisfies: {A} x -->",
            f"<!-- satisfies: {A}, {C} -->",
            f"<!-- satisfies: {A}\u3000{C} -->",
            f"<!--\u3000satisfies: {A} -->",
            f"<!-- satisfies: {A.upper()} -->",
            f"<!-- satisfies: {A}(72167B) -->",
            f"<!-- satisfies: {A}(72167bc) -->",
            f"<!-- satisfies: {A}(72167) -->",
            f"<!-- satisfies: {A}(72167g) -->",
            f"<!-- satisfies: {A}() -->",
            f"<!-- satisfies: {A} (72167b) -->",
            f"<!-- satisfies: {A}(72167b -->",
            f"<!-- satisfies: {A}(72167b)) -->",
            f"<!-- satisfies: {A}(72167b)x -->",
            f"<!-- satisfies: {A}(72167b){C} -->",
            f"<!-- satisfies: {A} --->",
            f"<!-- satisfies: {A}\n-->",
            f"<!--\nsatisfies: {A} -->",
            f"<!-- satisfies: {A}\n\n{C} -->",
            f"<!-- satisfies: {A}",
            f"<!-- satisfies: {A}\n\n本文",
        ):
            for line_end in ("\n", "\r\n", "\r"):
                text = f"# A\n\n{comment}\n".replace("\n", line_end)
                with self.subTest(text=text):
                    self.assertEqual(read(text), ([], [(INVALID_FORMAT, "A", 2)]))

    def test_a_multiline_candidate_in_a_quote(self):
        self.assertEqual(
            read(f"> # A\n>\n> <!--\n> satisfies: {A} -->\n"),
            ([], [(INVALID_FORMAT, "A", 2)]),
        )

    def test_other_comments_are_not_candidates(self):
        for comment in (
            "<!-- memo -->",
            f"<!-- {A} -->",
            f"<!-- satisfies {A} -->",
            f"<!-- Satisfies: {A} -->",
            f"<!-- memo satisfies: {A} -->",
            f"<!-- memo\nsatisfies: {A} -->",
        ):
            with self.subTest(comment=comment):
                self.assertEqual(read(f"# A\n\n{comment}\n"), ([], []))


class PlaceTest(unittest.TestCase):
    def test_right_after_the_heading(self):
        for text, line in (
            (f"# A\n{OK}\n本文\n", 1),
            (f"# A\n\n \t\n\n{OK}\n", 4),
            (f"# A\n\n{OK}", 2),
            (f"A\n===\n\n{OK}\n", 3),
            (f"# A<!-- {B} -->\n\n   {OK}  \n", 2),
            (f"---\ndoc_link_id: {B}\n---\n\n# A\n\n{OK}\n", 6),
            (f"> # A\n>\n> {OK}\n>\n> 本文\n", 2),
            (f"> A\n> ---\n> {OK}\n", 2),
            (f"- # A\n\n  {OK}\n", 2),
            (f"1. A\n   ===\n   {OK}\n", 2),
            (f"> - # A\n>\n>   {OK}\n", 2),
        ):
            for source in (text, text.replace("\n", "\r\n")):
                with self.subTest(text=source):
                    self.assertEqual(read(source), ([("A", line, [(A, None)])], []))

    def test_misplaced(self):
        for text, heading, line in (
            (f"{OK}\n\n# A\n", None, 0),  # 最初の見出しより前
            (f"{OK}\n", None, 0),
            (f"# A {OK}\n", "A " + OK, 0),  # 見出しの行
            (f"A {OK}\n===\n", "A " + OK, 0),
            (f"# A\n\n{OK} 文\n", "A", 2),  # 同じ行のほかの文字
            (f"# A\n\n文 {OK}\n", "A", 2),
            (f"# A\n\n{OK} <!-- memo -->\n", "A", 2),  # 同じ行のほかのコメント
            (f"# A\n\n<!-- memo --> {OK}\n", "A", 2),
            (f"# A\n\n<!-- memo\nmemo --> {OK}\n", "A", 3),
            (f"# A\n\n![a {OK}](b.png)\n", "A", 2),
            (f"# A\n\n本文\n\n{OK}\n", "A", 4),  # 見出しとの間に空行のほかがある
            (f"# A\n\n[r]: b.md\n{OK}\n", "A", 3),
            (f"# A\n\n<!-- memo -->\n{OK}\n", "A", 3),
            (f"# A\n\n<div>\n{OK}\n</div>\n", "A", 3),
            (f"# A\n\n- {OK}\n", "A", 2),  # リストの記号の後ろ
        ):
            with self.subTest(text=text):
                self.assertEqual(read(text), ([], [(MISPLACED, heading, line)]))

    def test_two_candidates_in_a_line_are_both_misplaced(self):
        self.assertEqual(
            read(f"# A\n\n{OK} {OK}\n"),
            ([], [(MISPLACED, "A", 2), (MISPLACED, "A", 2)]),
        )

    def test_a_declaration_belongs_only_to_the_innermost_section(self):
        self.assertEqual(
            read(f"# A\n\n{OK}\n\n## B\n\n{OK}\n\n## C\n"),
            ([("A", 2, [(A, None)]), ("B", 6, [(A, None)])], []),
        )

    def test_examples_in_code_are_not_candidates(self):
        for body in (
            f"```markdown\n{OK}\n```",
            f"    {OK}",
            f"`{OK}`",
            f"~~~\n## B\n\n{BAD}\n~~~",
        ):
            with self.subTest(body=body):
                self.assertEqual(read(f"# A\n\n{body}\n"), ([], []))


class FaultOrderTest(unittest.TestCase):
    """複数の種類に当たるときは、`multiple`・`misplaced`・`invalid_format` の順で最初のものになる。"""

    def test_the_order_of_the_kinds(self):
        self.assertEqual(FAULT_KINDS, (MULTIPLE, MISPLACED, INVALID_FORMAT))

    def test_multiple_comes_first(self):
        declared = [("A", 2, [(A, None)])]
        for second in (OK, f"文 {OK}", BAD, f"文 {BAD}"):
            with self.subTest(second=second):
                self.assertEqual(
                    read(f"# A\n\n{OK}\n\n{second}\n"),
                    (declared, [(MULTIPLE, "A", 4)]),
                )

    def test_misplaced_comes_before_invalid_format(self):
        for text, heading, line in (
            (f"{BAD}\n", None, 0),
            (f"# A\n\n本文\n\n{BAD}\n", "A", 4),
            (f"# A\n\n文 <!-- satisfies:\n{A} -->\n", "A", 2),
        ):
            with self.subTest(text=text):
                self.assertEqual(read(text), ([], [(MISPLACED, heading, line)]))

    def test_a_fault_is_not_a_declaration_that_makes_the_next_one_multiple(self):
        self.assertEqual(
            read(f"# A\n\n{BAD}\n\n{OK}\n"),
            ([], [(INVALID_FORMAT, "A", 2), (MISPLACED, "A", 4)]),
        )

    def test_a_declaration_in_another_section_is_not_multiple(self):
        self.assertEqual(
            read(f"# A\n\n{OK}\n\n## B\n\n{BAD}\n")[1],
            [(INVALID_FORMAT, "B", 6)],
        )

    def test_a_fault_has_the_text_of_the_candidate(self):
        text = f"# A\n\n<!-- satisfies: {A}\nx -->\n"
        (fault,) = read_declarations(read_document(text)).faults
        self.assertEqual(fault.text, f"<!-- satisfies: {A}\nx -->")


class OfSectionTest(unittest.TestCase):
    """解析済みの文書と見出しから、その節だけの宣言と誤りを得る。"""

    def test_only_the_ones_of_the_section_are_returned(self):
        document = read_document(
            f"{BAD}\n\n# A\n\n{OK}\n\n{BAD}\n\n## B\n\n{BAD}\n\n## C\n\n{OK}\n\n## D\n"
        )
        found = read_declarations(document)
        self.assertEqual(
            [
                (
                    None if declaration is None else declaration.line,
                    [(fault.kind, fault.line) for fault in faults],
                )
                for declaration, faults in map(found.of_section, document.headings)
            ],
            [
                (4, [(MULTIPLE, 6)]),
                (None, [(INVALID_FORMAT, 10)]),
                (14, []),
                (None, []),
            ],
        )


class SatisfactionTest(ProjectTestCase):
    """節の[満たす先]か、決められない理由。"""

    SECTION = "dl-000001"

    def satisfaction(self, body, dlid=SECTION):
        self.write(
            "a.md", f"---\ndoc_link_id: {C}\n---\n# A<!-- {self.SECTION} -->\n\n{body}"
        )
        lookup = SectionLookup(self.root, follow_outside=False)
        return satisfaction_of(dlid, lookup.find(dlid))

    def test_the_targets_in_the_written_order(self):
        found = self.satisfaction(f"<!-- satisfies: {B}(72167b) {A} -->\n")
        self.assertEqual(
            found.targets, (SatisfiedTarget(B, "72167b"), SatisfiedTarget(A))
        )
        self.assertEqual(found.declaration.line, 5)
        self.assertEqual((found.reason, found.message), (None, None))

    def test_no_declaration_is_an_empty_result(self):
        self.assertEqual(self.satisfaction("本文\n"), Satisfaction(targets=()))
        self.assertEqual(
            self.satisfaction(f"## 子\n\n{BAD}\n"), Satisfaction(targets=())
        )

    def assertUndecided(self, found, reason, *needles):
        self.assertEqual(
            (found.targets, found.declaration, found.reason), (None, None, reason)
        )
        for needle in needles:
            self.assertIn(needle, found.message)

    def test_every_kind_of_fault(self):
        for body, reason, needles in (
            (f"{OK}\n\n{OK}\n", MULTIPLE, ["a.md", "8 行目", OK]),
            (f"本文\n\n{OK}\n", MISPLACED, ["a.md", "8 行目", OK]),
            (f"{BAD}\n", INVALID_FORMAT, ["a.md", "6 行目", BAD]),
        ):
            with self.subTest(reason=reason):
                self.assertUndecided(self.satisfaction(body), reason, *needles)

    def test_the_first_fault_is_the_reason_and_all_are_described(self):
        self.assertUndecided(
            self.satisfaction(f"{BAD}\n\n{OK}\n"), INVALID_FORMAT, BAD, OK
        )

    def test_a_section_that_is_not_decided_or_is_a_document(self):
        self.assertUndecided(self.satisfaction("", A), RESULT_NOT_FOUND, A)
        self.assertUndecided(self.satisfaction("", C), NOT_SECTION, C, "a.md")
        self.assertUndecided(
            self.satisfaction(f"## 子<!-- {self.SECTION} -->\n"),
            RESULT_DUPLICATED,
            "a.md:4",
            "a.md:6",
        )


class ConfirmationTest(unittest.TestCase):
    def test_the_head_of_the_hash_is_recorded_and_compared(self):
        full = document_content_hash("# T\n")
        other = document_content_hash("# U\n")
        self.assertEqual(confirmation_of(full), full[:6])
        self.assertEqual(CONFIRMATION_LENGTH, 6)
        self.assertTrue(confirmation_matches(confirmation_of(full), full))
        self.assertFalse(confirmation_matches(confirmation_of(other), full))
        self.assertFalse(confirmation_matches(None, full))

    def test_the_record_of_a_title_is_not_a_confirmation(self):
        full = document_content_hash("# T\n")
        self.assertFalse(confirmation_matches(title_value(full), full))


class WrittenDeclarationTest(unittest.TestCase):
    TARGETS = (
        SatisfiedTarget(A, "72167b"),
        SatisfiedTarget(B),
        SatisfiedTarget(C, "962224"),
    )

    def test_the_form_of_the_line(self):
        self.assertEqual(
            declaration_comment(self.TARGETS),
            f"<!-- satisfies: {A}(72167b) {B} {C}(962224) -->",
        )

    def test_a_written_line_is_read_as_written(self):
        """無作為な文書のどの見出しに加えても、その節の宣言として、同じ並びで読める。"""
        line = declaration_comment(self.TARGETS)
        compared = 0
        for text in random_documents(1200, seed=3):
            original = read_document(text)
            with self.subTest(text=text):
                self.assertEqual(read(text), ([], []))
            for index in range(len(original.headings)):
                document = read_document(insert_after_heading(text, index, line))
                found = read_declarations(document)
                with self.subTest(text=text, index=index):
                    self.assertEqual(found.faults, ())
                    (declaration,) = found.declarations
                    self.assertEqual(declaration.targets, self.TARGETS)
                    self.assertEqual(declaration.heading, document.headings[index])
                    self.assertIn(line, document.lines[declaration.line])
                compared += 1
        self.assertGreater(compared, 1000)


if __name__ == "__main__":
    unittest.main()
