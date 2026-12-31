"""`satisfies_trace`（[充足の宣言]による節どうしの対応の集計）のテスト。REQ-009「対応の照会」、DES-019 §10.5。"""

import sys
import unittest
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parents[3] / "plugins" / "doc-link"
sys.path.insert(0, str(PLUGIN / "skills" / "check-satisfies" / "scripts"))
sys.path.insert(0, str(PLUGIN / "scripts"))

import content_hash  # noqa: E402
import document_reading  # noqa: E402
import satisfies_trace  # noqa: E402
from satisfies import confirmation_of  # noqa: E402
from section_lookup import SectionLookup  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_support import ProjectTestCase  # noqa: E402

REQ = "dl-00000a"
R0, R1, R11, R2 = "dl-aaaaa0", "dl-aaaaa1", "dl-aaaa11", "dl-aaaaa2"
D0, D1, D2, D3 = "dl-ddddd0", "dl-ddddd1", "dl-ddddd2", "dl-ddddd3"
GONE = "dl-zzzzzz"

REQUIREMENT = f"""---
doc_link_id: {REQ}
---

# 要件<!-- {R0} -->

## 一<!-- {R1} -->

一の本文

### 一の子<!-- {R11} -->

子の本文

## 二<!-- {R2} -->

二の本文
"""


class Base(ProjectTestCase):
    def setUp(self):
        super().setUp()
        self.root = self.root.resolve()
        self.write("req.md", REQUIREMENT)

    def lookup(self):
        return SectionLookup(self.root, follow_outside=False)

    def locate(self, *values):
        lookup = self.lookup()
        named, unexamined = satisfies_trace.locate_documents(
            self.root, values, False, lookup
        )
        return named, unexamined, lookup

    def trace(self, *values):
        named, unexamined, lookup = self.locate(*values)
        self.assertEqual(unexamined, [])
        return satisfies_trace.trace(named, lookup)

    def record(self, dlid):
        """今の内容に対する確認の記録。"""
        return confirmation_of(self.lookup().find(dlid).located.content_hash())

    def relations(self, result):
        """見出しから、（satisfies、satisfied_by）への対応。"""
        return {
            section["heading"]: (section["satisfies"], section["satisfied_by"])
            for document in result.documents
            for section in document["sections"]
        }

    def errors(self, result):
        return [
            (e["section_id"], e["line"], e["kind"], e["dlid"]) for e in result.errors
        ]


class RelationTest(Base):
    def test_every_section_has_both_directions(self):
        self.write(
            "design.md",
            f"# 設計<!-- {D0} -->\n\n"
            f"## 甲<!-- {D1} -->\n\n<!-- satisfies: {R2} {R1} -->\n\n"
            f"### 乙<!-- {D2} -->\n\n<!-- satisfies: {R1} -->\n\n"
            "## 丙\n\n本文\n",
        )
        result = self.trace("req.md", "design.md")
        self.assertEqual(
            self.relations(result),
            {
                "要件": ([], []),
                "一": ([], [D1, D2]),
                "一の子": ([], []),  # 親の節のものとみなさない
                "二": ([], [D1]),
                "設計": ([], []),  # 子の節のものとみなさない
                "甲": ([R2, R1], []),  # 書かれた順
                "乙": ([R1], []),
                "丙": ([], []),
            },
        )
        self.assertEqual(result.errors, [])

    def test_the_section_has_its_place(self):
        (document,) = self.trace(REQ).documents
        self.assertEqual(
            (document["path"], document["doc_link_id"], document["requested"]),
            ("req.md", REQ, [REQ]),
        )
        self.assertEqual(
            document["sections"][1],
            {
                "section_id": R1,
                "heading": "一",
                "level": 2,
                "start_line": 7,
                "end_line": 14,
                "is_leaf": False,
                "satisfies": [],
                "satisfied_by": [],
            },
        )

    def test_only_the_given_documents_are_counted(self):
        self.write("design.md", f"# 甲<!-- {D1} -->\n<!-- satisfies: {R1} -->\n")
        self.assertEqual(self.relations(self.trace("req.md"))["一"], ([], []))
        self.assertEqual(self.relations(self.trace("design.md"))["甲"], ([R1], []))

    def test_the_satisfying_sections_follow_the_given_order(self):
        for name, dlid in (("a", D1), ("b", D2)):
            self.write(
                f"{name}.md", f"# {name}<!-- {dlid} -->\n<!-- satisfies: {R1} -->\n"
            )
        for values, expected in (
            (("a.md", "b.md", "req.md"), [D1, D2]),
            (("b.md", "req.md", "a.md"), [D2, D1]),
        ):
            with self.subTest(values=values):
                self.assertEqual(self.relations(self.trace(*values))["一"][1], expected)

    def test_a_section_of_the_same_document_can_be_satisfied(self):
        self.write(
            "a.md",
            f"# 甲<!-- {D1} -->\n<!-- satisfies: {D2} -->\n\n# 乙<!-- {D2} -->\n",
        )
        self.assertEqual(
            self.relations(self.trace("a.md")), {"甲": ([D2], []), "乙": ([], [D1])}
        )

    def test_a_section_without_an_id_is_shown_as_null(self):
        self.write("a.md", f"# 甲\n<!-- satisfies: {R1} -->\n")
        result = self.trace("req.md", "a.md")
        self.assertEqual(self.relations(result)["一"], ([], [None]))
        self.assertEqual(self.relations(result)["甲"], ([R1], []))

    def test_a_document_without_headings(self):
        self.write("a.md", "本文\n")
        self.assertEqual(self.trace("a.md").documents[0]["sections"], [])


class ConfirmationTest(Base):
    def declare(self, *items, newline="\n"):
        text = f"# 甲<!-- {D1} -->\n\n<!-- satisfies: {' '.join(items)} -->\n"
        self.write("design.md", text.replace("\n", newline))

    def test_the_same_the_changed_and_the_unconfirmed_are_distinguished(self):
        same, old = self.record(R2), self.record(R1)
        self.declare(f"{R2}({same})", f"{R1}({old})", R0)
        result = self.trace("design.md")
        self.assertEqual(result.changed, [])
        place = {"section_id": D1, "path": "design.md", "line": 3}
        self.assertEqual(result.unconfirmed, [place | {"target": R0}])

        # 満たす先の文書は、渡していない
        self.write("req.md", REQUIREMENT.replace("一の本文", "一の新しい本文"))
        result = self.trace("design.md")
        current = self.record(R1)
        self.assertNotEqual(current, old)
        self.assertEqual(
            result.changed,
            [place | {"target": R1, "record": old, "current": current}],
        )
        self.assertEqual(result.unconfirmed, [place | {"target": R0}])
        self.assertEqual(result.errors, [])

    def test_a_change_of_the_child_changes_the_parent(self):
        self.declare(f"{R1}({self.record(R1)})", f"{R2}({self.record(R2)})")
        self.write("req.md", REQUIREMENT.replace("子の本文", "子の新しい本文"))
        self.assertEqual([c["target"] for c in self.trace("design.md").changed], [R1])

    def test_a_declaration_in_the_target_is_not_a_change(self):
        self.declare(f"{R1}({self.record(R1)})")
        for heading in (f"## 一<!-- {R1} -->\n\n", f"### 一の子<!-- {R11} -->\n\n"):
            with self.subTest(heading=heading):
                self.write(
                    "req.md",
                    REQUIREMENT.replace(
                        heading, f"{heading}<!-- satisfies: {R2} -->\n\n"
                    ),
                )
                self.assertEqual(self.trace("req.md", "design.md").changed, [])

    def test_crlf(self):
        self.write("req.md", REQUIREMENT.replace("\n", "\r\n"))
        self.declare(f"{R1}({self.record(R1)})", R2, newline="\r\n")
        result = self.trace("req.md", "design.md")
        self.assertEqual((result.changed, result.errors), ([], []))
        self.assertEqual([u["target"] for u in result.unconfirmed], [R2])
        self.assertEqual(self.relations(result)["甲"], ([R1, R2], []))
        self.assertEqual(self.relations(result)["二"], ([], [D1]))

    def test_only_the_recorded_targets_are_calculated_once(self):
        record = self.record(R1)
        self.write(
            "design.md",
            f"# 甲<!-- {D1} -->\n<!-- satisfies: {R1}({record}) {R2} -->\n\n"
            f"# 乙<!-- {D2} -->\n<!-- satisfies: {R1}(000000) -->\n",
        )
        with mock.patch.object(
            content_hash, "hash_bytes", wraps=content_hash.hash_bytes
        ) as calculated:
            result = self.trace("req.md", "design.md")
        self.assertEqual(calculated.call_count, 1)
        self.assertEqual([c["section_id"] for c in result.changed], [D2])


class ErrorTest(Base):
    def assertError(self, text, *expected, satisfies=()):
        """`text` の文書の誤りが `expected` で、誤りに当たる満たす先がほかの結果に入らないこと。"""
        self.write("design.md", text)
        result = self.trace("req.md", "design.md")
        self.assertEqual(self.errors(result), list(expected))
        self.assertEqual((result.changed, result.unconfirmed), ([], []))
        relations = self.relations(result)
        self.assertEqual(relations["甲"][0], list(satisfies))
        self.assertEqual([by for _to, by in relations.values() if by], [])
        for error in result.errors:
            self.assertEqual(error["path"], "design.md")
            self.assertTrue(error["message"])
        return result

    def test_every_kind_has_an_example(self):
        head = f"# 甲<!-- {D1} -->\n"
        twice = f"\n# 乙<!-- {D2} -->\n\n# 丙<!-- {D2} -->\n"
        seen = set()
        for kind, text, line, dlid, satisfies in (
            ("misplaced", f"{head}本文\n\n<!-- satisfies: {R1} -->\n", 4, None, []),
            ("invalid_format", f"{head}<!-- satisfies: 要件 -->\n", 2, None, []),
            ("not_found", f"{head}<!-- satisfies: {GONE} -->\n", 2, GONE, [GONE]),
            (
                "duplicated",
                f"{head}<!-- satisfies: {D2}(000000) -->\n{twice}",
                2,
                D2,
                [D2],
            ),
            (
                "document_id",
                f"{head}<!-- satisfies: {REQ}(000000) -->\n",
                2,
                REQ,
                [REQ],
            ),
            ("self", f"{head}<!-- satisfies: {D1}(000000) -->\n", 2, D1, [D1]),
        ):
            with self.subTest(kind=kind):
                self.assertError(text, (D1, line, kind, dlid), satisfies=satisfies)
                seen.add(kind)
        # `multiple` は、先にある宣言が有効なので、別のテストで確かめる
        self.assertEqual(seen | {"multiple"}, set(satisfies_trace.ERROR_KINDS))

    def test_the_first_declaration_is_used_when_there_are_several(self):
        self.write(
            "design.md",
            f"# 甲<!-- {D1} -->\n<!-- satisfies: {R1} -->\n\n"
            f"<!-- satisfies: {R2} -->\n\n<!-- satisfies: {R0} -->\n",
        )
        result = self.trace("req.md", "design.md")
        self.assertEqual(
            self.errors(result), [(D1, 4, "multiple", None), (D1, 6, "multiple", None)]
        )
        self.assertEqual([u["target"] for u in result.unconfirmed], [R1])
        relations = self.relations(result)
        self.assertEqual(relations["甲"], ([R1], []))
        self.assertEqual((relations["一"], relations["二"]), (([], [D1]), ([], [])))

    def test_a_candidate_before_the_first_heading(self):
        self.assertError(
            f"<!-- satisfies: {R1} -->\n\n# 甲<!-- {D1} -->\n",
            (None, 1, "misplaced", None),
        )

    def test_every_error_of_a_section_is_returned_in_the_order_of_the_lines(self):
        self.assertError(
            f"# 甲<!-- {D1} -->\n<!-- satisfies: {GONE} {REQ} -->\n\n"
            f"<!-- satisfies: 要件 -->\n\n# 乙<!-- {D2} -->\n<!-- satisfies: {D2} -->\n",
            (D1, 2, "not_found", GONE),
            (D1, 2, "document_id", REQ),
            (D1, 4, "multiple", None),
            (D2, 7, "self", D2),
            satisfies=[GONE, REQ],
        )

    def test_the_section_itself_that_is_also_duplicated(self):
        self.assertError(
            f"# 甲<!-- {D1} -->\n<!-- satisfies: {D1} -->\n\n# 乙<!-- {D1} -->\n",
            (D1, 2, "self", D1),
            (D1, 2, "duplicated", D1),
            satisfies=[D1],
        )

    def test_the_other_targets_are_compared(self):
        self.write(
            "design.md",
            f"# 甲<!-- {D1} -->\n<!-- satisfies: {GONE} {R1}(000000) {R2} -->\n",
        )
        result = self.trace("design.md")
        self.assertEqual(self.errors(result), [(D1, 2, "not_found", GONE)])
        self.assertEqual([c["target"] for c in result.changed], [R1])
        self.assertEqual([u["target"] for u in result.unconfirmed], [R2])

    def test_an_example_in_code_is_not_a_declaration(self):
        result = self.assertError(
            f"# 甲<!-- {D1} -->\n\n```\n<!-- satisfies: {R1} -->\n```\n"
        )
        self.assertEqual(result.errors, [])


class LocateTest(Base):
    def test_an_id_is_resolved_from_the_documents(self):
        named, unexamined, _lookup = self.locate(REQ, "req.md", "./req.md")
        self.assertEqual(unexamined, [])
        (item,) = named
        self.assertEqual(
            (item.path, item.requested), ("req.md", [REQ, "req.md", "./req.md"])
        )

    def test_every_failure_of_an_id_is_explained(self):
        self.write("a.md", f"---\ndoc_link_id: {D3}\n---\n")
        self.write("b.md", f"---\ndoc_link_id: {D3}\n---\n")
        named, unexamined, _lookup = self.locate(GONE, D3, R1)
        self.assertEqual(named, [])
        self.assertEqual({item["reason"] for item in unexamined}, {"unresolved_id"})
        for item, needles in zip(
            unexamined,
            (
                ["どこにも無い"],
                ["2 か所以上", "a.md", "b.md"],
                ["セクション ID", "req.md:7"],
            ),
            strict=True,
        ):
            for needle in needles:
                with self.subTest(requested=item["requested"], needle=needle):
                    self.assertIn(needle, item["message"])

    def test_no_document_is_read_twice(self):
        self.write(
            "design.md", f"# 甲<!-- {D1} -->\n<!-- satisfies: {R1}(000000) -->\n"
        )
        with mock.patch.object(
            document_reading, "read_text", wraps=document_reading.read_text
        ) as read:
            self.trace("design.md", REQ, "req.md")
        self.assertEqual(read.call_count, 2)


if __name__ == "__main__":
    unittest.main()
