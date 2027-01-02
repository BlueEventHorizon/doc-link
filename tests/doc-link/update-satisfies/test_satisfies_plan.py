"""`satisfies_plan`（[充足の宣言]の書き込みの計画）のテスト。REQ-009「宣言の書き込み」、DES-019 §9.1。"""

import sys
import unittest
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parents[3] / "plugins" / "doc-link"
sys.path.insert(0, str(PLUGIN / "skills" / "update-satisfies" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_support import ProjectTestCase  # noqa: E402

import content_hash  # noqa: E402
import document_reading  # noqa: E402
import scope_registry  # noqa: E402
import state_store  # noqa: E402
import target_spec  # noqa: E402
from satisfies import SatisfiedTarget, confirmation_of  # noqa: E402
from satisfies_plan import (  # noqa: E402
    Kind,
    PlanRejected,
    RecordedScopes,
    Request,
    UnchangedSection,
    make_plan,
)
from section_lookup import SectionLookup  # noqa: E402

REQ = "dl-00000a"
R1, R2, R3 = "dl-aaaaa1", "dl-aaaaa2", "dl-aaaaa3"
D1, D2, D3 = "dl-ddddd1", "dl-ddddd2", "dl-ddddd3"
TWICE = "dl-eeeee1"
GONE = "dl-zzzzzz"
OLD = "000000"

REQUIREMENT = (
    f"---\ndoc_link_id: {REQ}\n---\n\n"
    f"# 一<!-- {R1} -->\n\n一の本文\n\n"
    f"# 二<!-- {R2} -->\n\n二の本文\n\n"
    f"# 三<!-- {R3} -->\n\n三の本文\n"
)


def section(dlid, declaration=None, name="節"):
    line = "" if declaration is None else f"<!-- satisfies: {declaration} -->\n\n"
    return f"# {name}<!-- {dlid} -->\n\n{line}本文\n\n"


def replace(dlid, *targets):
    return Request(dlid, targets)


def confirm(dlid, *targets):
    return Request(dlid, targets, Kind.CONFIRM)


class PlanTestCase(ProjectTestCase):
    """`design/` を[文書スコープ]とし、`req.md` をその外に置く。"""

    def setUp(self):
        super().setUp()
        self.root = self.root.resolve()
        self.write("req.md", REQUIREMENT)
        self.record(dirs=["design"])

    def record(self, key="k", **spec):
        scope_registry.record(
            self.root,
            "test",
            target_spec.TargetSpec(
                key=key, **{name: tuple(value) for name, value in spec.items()}
            ),
        )

    def design(self, *sections, path="design/a.md"):
        self.write(path, "".join(sections))

    def plan(self, *requests):
        lookup = SectionLookup(self.root, follow_outside=False)
        return make_plan(requests, lookup, RecordedScopes(self.root).contains)

    def rejected(self, *requests):
        """（[DLID]、理由）の並び。何も書かないことと、説明があることも確かめる。"""
        before = self.snapshot()
        with self.assertRaises(PlanRejected) as caught:
            self.plan(*requests)
        self.assertEqual(self.snapshot(), before)
        errors = caught.exception.errors
        for error in errors:
            self.assertTrue(error.message)
            self.assertIn(error.message, str(caught.exception))
        return [(error.dlid, error.reason) for error in errors]

    def current(self, dlid):
        """今の内容に対する確認の記録が付いた[満たす先]。"""
        located = SectionLookup(self.root, follow_outside=False).find(dlid).located
        return SatisfiedTarget(dlid, confirmation_of(located.content_hash()))

    def planned(self, *requests):
        """計画した節が 1 つのときの、その計画。"""
        plan = self.plan(*requests)
        self.assertEqual(plan.unchanged, ())
        ((only,),) = (document.sections for document in plan.documents)
        return only


class ReplaceTest(PlanTestCase):
    def test_a_new_declaration_has_the_current_records_in_the_given_order(self):
        self.design(section(D1))
        planned = self.planned(replace(D1, R2, R1, R2))
        self.assertIsNone(planned.before)
        self.assertIsNone(planned.before_text)
        self.assertEqual(planned.targets, (self.current(R2), self.current(R1)))
        first, second = planned.targets
        self.assertEqual(
            planned.after_text,
            f"<!-- satisfies: {R2}({first.confirmation}) {R1}({second.confirmation}) -->",
        )

    def test_an_existing_record_is_kept_even_if_the_target_has_changed(self):
        self.design(section(D1, f"{R1}({OLD}) {R2}"))
        planned = self.planned(replace(D1, R3, R2, R1))
        self.assertNotEqual(self.current(R1).confirmation, OLD)
        self.assertEqual(
            planned.targets,
            (self.current(R3), self.current(R2), SatisfiedTarget(R1, OLD)),
        )
        self.assertEqual(planned.before_text, f"<!-- satisfies: {R1}({OLD}) {R2} -->")

    def test_an_empty_list_clears_the_declaration(self):
        self.design(section(D1, R1))
        planned = self.planned(replace(D1))
        self.assertEqual(planned.targets, ())
        self.assertIsNone(planned.after_text)
        self.assertIsNotNone(planned.before)

    def test_removing_and_reordering_are_changes(self):
        self.design(section(D1, f"{R1}({OLD}) {R2}({OLD})"))
        for targets in ((R1,), (R2, R1)):
            with self.subTest(targets=targets):
                self.assertEqual(
                    self.planned(replace(D1, *targets)).targets,
                    tuple(SatisfiedTarget(dlid, OLD) for dlid in targets),
                )

    def test_the_wrong_targets_of_the_present_declaration_can_be_replaced(self):
        self.design(section(D1, f"{GONE} {REQ} {D1}"))
        self.assertEqual(self.planned(replace(D1, R1)).targets, (self.current(R1),))

    def test_a_target_in_the_same_document(self):
        self.design(section(D1), section(D2))
        self.assertEqual(self.planned(replace(D1, D2)).targets, (self.current(D2),))


class ReplaceUnconfirmedTest(PlanTestCase):
    def test_no_record_is_added_and_an_existing_one_is_kept(self):
        self.design(section(D1, f"{R1}({OLD}) {R2}"))
        planned = self.planned(Request(D1, (R3, R2, R1, R3), Kind.SET_UNCONFIRMED))
        self.assertEqual(
            planned.targets,
            (SatisfiedTarget(R3), SatisfiedTarget(R2), SatisfiedTarget(R1, OLD)),
        )
        self.assertEqual(
            planned.after_text, f"<!-- satisfies: {R3} {R2} {R1}({OLD}) -->"
        )


class ConfirmTest(PlanTestCase):
    def test_only_the_given_targets_are_updated(self):
        self.design(section(D1, f"{R1}({OLD}) {R2}({OLD}) {R3}"))
        self.assertEqual(
            self.planned(confirm(D1, R2)).targets,
            (SatisfiedTarget(R1, OLD), self.current(R2), SatisfiedTarget(R3)),
        )

    def test_a_target_without_a_record_gets_one_and_the_order_is_kept(self):
        self.design(section(D1, f"{R1} {R2}({OLD})"))
        self.assertEqual(
            self.planned(confirm(D1, R2, R1)).targets,
            (self.current(R1), self.current(R2)),
        )

    def test_the_wrong_targets_that_are_not_given_are_left(self):
        self.design(section(D1, f"{GONE} {R1}({OLD})"))
        self.assertEqual(
            self.planned(confirm(D1, R1)).targets,
            (SatisfiedTarget(GONE), self.current(R1)),
        )


class PlanContentTest(PlanTestCase):
    def test_sections_are_gathered_by_document_with_the_text_that_was_read(self):
        a = section(D1) + section(D2, R1)
        b = section(D3)
        self.design(a)
        self.design(b, path="design/b.md")
        plan = self.plan(replace(D2), replace(D3, R1), replace(D1, R1))
        self.assertEqual(
            [
                (
                    document.path,
                    document.source_bytes,
                    [item.heading.section_id for item in document.sections],
                )
                for document in plan.documents
            ],
            [
                ("design/a.md", a.encode(), [D2, D1]),
                ("design/b.md", b.encode(), [D3]),
            ],
        )

    def test_what_is_the_same_is_not_planned(self):
        record = self.current(R1).confirmation
        self.design(
            section(D1, f"  {R1}({record})\t{R2}({OLD})  "), section(D2), section(D3)
        )
        text = f"<!-- satisfies:   {R1}({record})\t{R2}({OLD})   -->"
        same = UnchangedSection(D1, "design/a.md", 3, text)
        for request in (replace(D1, R1, R2), confirm(D1, R1)):
            with self.subTest(request=request):
                plan = self.plan(request, replace(D2))
                self.assertEqual(plan.documents, ())
                self.assertEqual(
                    plan.unchanged,
                    (same, UnchangedSection(D2, "design/a.md", None, None)),
                )
        plan = self.plan(replace(D1, R1, R2), replace(D3, R1))
        self.assertEqual(plan.unchanged, (same,))
        self.assertEqual(len(plan.documents[0].sections), 1)

    def test_no_request_is_an_empty_plan(self):
        plan = self.plan()
        self.assertEqual((plan.documents, plan.unchanged), ((), ()))

    def test_only_the_hashes_to_be_written_are_calculated_once(self):
        self.design(section(D1, f"{R1}({OLD})"), section(D2))
        with mock.patch.object(
            content_hash, "hash_bytes", wraps=content_hash.hash_bytes
        ) as calculated:
            self.plan(replace(D1, R1, R2), replace(D2, R2))
        self.assertEqual(calculated.call_count, 1)

    def test_no_document_is_read_twice(self):
        self.design(section(D1))
        with mock.patch.object(
            document_reading, "read_text", wraps=document_reading.read_text
        ) as read:
            self.plan(replace(D1, R1))
        self.assertEqual(read.call_count, 2)


class RejectionTest(PlanTestCase):
    """REQ-009「宣言の書き込み」の失敗の条件。"""

    def setUp(self):
        super().setUp()
        self.write("twice.md", section(TWICE) * 2)

    def test_a_section_that_cannot_be_decided(self):
        self.record(dirs=["design"], paths=["req.md"])
        for dlid, reason in (
            (GONE, "not_found"),
            (TWICE, "duplicated"),
            (REQ, "not_section"),
            ("要件", "invalid_dlid"),
            ("", "invalid_dlid"),
            (R1.upper(), "invalid_dlid"),
        ):
            for request in (replace(dlid, R1), replace(dlid), confirm(dlid, R1)):
                with self.subTest(request=request):
                    self.assertEqual(self.rejected(request), [(dlid, reason)])

    def test_a_target_that_cannot_be_decided(self):
        self.design(section(D1, f"{GONE} {TWICE} {REQ}"))
        for dlid, reason in (
            (GONE, "not_found"),
            (TWICE, "duplicated"),
            (REQ, "document_id"),
            ("要件", "invalid_dlid"),
        ):
            for request in (replace(D1, R1, dlid), confirm(D1, dlid)):
                with self.subTest(request=request):
                    self.assertEqual(self.rejected(request), [(dlid, reason)])

    def test_the_section_itself(self):
        self.design(section(D1, D1))
        self.assertEqual(self.rejected(replace(D1, R1, D1)), [(D1, "self")])
        self.assertEqual(self.rejected(confirm(D1, D1)), [(D1, "self")])

    def test_several_requests_for_a_section(self):
        self.design(section(D1, R1))
        for requests in (
            (replace(D1, R1), replace(D1, R1)),
            (replace(D1, R1), confirm(D1, R1)),
            (replace(D1), confirm(D1, R1), replace(D1, R2)),
        ):
            with self.subTest(requests=requests):
                self.assertEqual(self.rejected(*requests), [(D1, "repeated_section")])

    def test_confirming_what_is_not_declared(self):
        self.design(section(D1, R1), section(D2))
        self.assertEqual(self.rejected(confirm(D1, R1, R2)), [(R2, "not_declared")])
        self.assertEqual(self.rejected(confirm(D2, R1)), [(R1, "not_declared")])
        self.assertEqual(
            self.rejected(confirm(D1, GONE)),
            [(GONE, "not_found"), (GONE, "not_declared")],
        )

    def test_a_fault_in_the_section(self):
        for reason, text in (
            ("multiple", section(D1, R1) + f"<!-- satisfies: {R2} -->\n"),
            ("misplaced", section(D1) + f"<!-- satisfies: {R2} -->\n"),
            ("invalid_format", section(D1, "要件")),
        ):
            self.design(text)
            for request in (replace(D1, R1), replace(D1), confirm(D1, R1)):
                with self.subTest(reason=reason, request=request):
                    self.assertEqual(self.rejected(request), [(D1, reason)])

    def test_a_fault_in_another_section_does_not_matter(self):
        self.design(section(D1), section(D2, "要件"))
        self.assertEqual(self.planned(replace(D1, D2)).targets, (self.current(D2),))

    def test_every_error_is_returned_at_once(self):
        self.design(section(D1, R1), section(D2, "要件"))
        self.assertEqual(
            self.rejected(
                replace(D1, GONE, D1),
                replace(D2, GONE, "x"),
                confirm(D1, R2),
                replace(R1, R3),
                replace(D1),
            ),
            [
                (D1, "repeated_section"),
                (GONE, "not_found"),
                (D1, "self"),
                (D2, "invalid_format"),
                ("x", "invalid_dlid"),
                (R2, "not_declared"),
                (R1, "out_of_scope"),
            ],
        )

    def test_the_section_with_a_fault_that_is_also_out_of_scope(self):
        self.write("outside.md", section(D1, "要件"))
        self.assertEqual(
            self.rejected(replace(D1, R1)),
            [(D1, "invalid_format"), (D1, "out_of_scope")],
        )


class ScopeTest(PlanTestCase):
    def test_outside_every_scope(self):
        self.write("outside.md", section(D1))
        self.assertEqual(self.rejected(replace(D1, R1)), [(D1, "out_of_scope")])
        # 満たす先の文書（`req.md`）は、入っていなくてよい
        self.record(key="other", paths=["outside.md"])
        self.assertEqual(self.planned(replace(D1, R1)).targets, (self.current(R1),))

    def test_an_excluded_document_is_outside(self):
        self.design(section(D1), path="design/old/a.md")
        self.record(dirs=["design"], exclude=["old"])
        self.assertEqual(self.rejected(replace(D1, R1)), [(D1, "out_of_scope")])

    def test_a_link_to_a_document_in_a_scope(self):
        # 一覧で最初のパス（リンク）は[文書スコープ]に当たらないが、実体が入っている
        self.write(".doc-link/config.json", '{"symlinks": "follow"}')
        self.design(section(D1))
        (self.root / "alias.md").symlink_to(self.root / "design" / "a.md")
        lookup = SectionLookup(self.root, follow_outside=True)
        self.assertEqual(lookup.find(D1).located.path, "alias.md")
        plan = make_plan([replace(D1, R1)], lookup, RecordedScopes(self.root).contains)
        self.assertEqual([item.path for item in plan.documents], ["alias.md"])

    def test_a_missing_or_broken_record_is_not_an_empty_scope(self):
        self.design(section(D1))
        record = state_store.document_scope_path(self.root, "k")
        record.write_text("{", encoding="utf-8")
        with self.assertRaises(target_spec.TargetSpecError):
            RecordedScopes(self.root)
        record.unlink()
        with self.assertRaises(target_spec.TargetSpecError):
            RecordedScopes(self.root)


if __name__ == "__main__":
    unittest.main()
