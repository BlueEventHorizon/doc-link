"""`link_rewrite_plan`（書く値と返す理由の判定）のテスト。

入力は、一時ディレクトリの文書を実際に照合した結果を使う。クラスは、DES-016 §5.1、§5.2、§10「判定」、§8 の順に並べる。
"""

import builtins
import io
import os
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_support import ProjectTestCase  # noqa: E402

import link_check  # noqa: E402
import link_rewrite_plan as lrp  # noqa: E402
import state_store  # noqa: E402
from content_hash import (  # noqa: E402
    document_content_hash,
    section_content_hashes,
    title_value,
)

DOC_M = "dl-00000m"
DOC_A = "dl-00000a"
DOC_B = "dl-00000b"
SEC_1 = "dl-000001"
SEC_2 = "dl-000002"
GONE = "dl-zzzzzz"
HASH = "a" * 12


def doc(dlid, body="# 題\n"):
    return f"---\ndoc_link_id: {dlid}\n---\n{body}"


def section(dlid, name="節"):
    return f"# {name}<!-- {dlid} -->\n"


A = doc(DOC_A, section(SEC_1) + "\n本文\n")
A_TITLE = f"{title_value(document_content_hash(A))} {DOC_A}"


class PlanTestCase(ProjectTestCase):
    def main(self, body, path="src/m.md"):
        self.write(path, doc(DOC_M, body))

    def link(self, path, target):
        location = self.root / path
        location.parent.mkdir(parents=True, exist_ok=True)
        location.symlink_to(self.root / target)

    def check(self, *sources):
        return link_check.check(
            self.root, sources or ("src/m.md",), follow_outside=False
        )

    def decide(self, *sources):
        result = self.check(*sources)
        return lrp.decide(result.findings, result.evidence)

    def planned(self, *sources):
        """書き直しが 1 件だけの計画の、その 1 件。返す参照は無い。"""
        plan = self.decide(*sources)
        self.assertEqual(plan.returned, ())
        self.assertEqual(plan.rewrite_count, 1)
        return plan.documents[0].rewrites[0]

    def returned(self, reason, *sources):
        """返す参照が 1 件だけの、その 1 件。計画は無い。"""
        plan = self.decide(*sources)
        self.assertEqual(plan.documents, ())
        self.assertEqual(len(plan.returned), 1)
        self.assertEqual(plan.returned[0]["reason"], reason)
        return plan.returned[0]

    def assert_values(self, rewrite, title=None, path=None, fragment=None):
        self.assertEqual(
            (rewrite.title, rewrite.path, rewrite.fragment), (title, path, fragment)
        )


class ValuesTest(PlanTestCase):
    """§5.1 の表の各行。"""

    def test_a_definition_without_a_title_gets_the_title(self):
        self.write("docs/a.md", A)
        self.main("[r]: ../docs/a.md\n")
        rewrite = self.planned()
        self.assert_values(rewrite, title=A_TITLE)
        self.assertEqual(rewrite.definition.line, 4)
        self.assertEqual(rewrite.source_doc_id, DOC_M)
        self.assertEqual(rewrite.target_before, "../docs/a.md")
        self.assertEqual(rewrite.resolved_path, "docs/a.md")
        self.assertEqual(rewrite.dlid, DOC_A)

    def test_the_title_comes_with_the_current_anchor(self):
        text = doc(DOC_A, f"# 節 {SEC_1}\n")
        self.write("docs/a.md", text)
        self.main("[r]: ../docs/a.md#節\n")
        rewrite = self.planned()
        self.assert_values(
            rewrite,
            title=f"{title_value(section_content_hashes(text)[0])} {SEC_1}",
            fragment=f"節-{SEC_1}",
        )
        self.assertEqual(rewrite.dlid, SEC_1)

    def test_the_title_comes_with_the_path_of_the_actual_names(self):
        self.write("docs/Sub/A.md", A)
        self.main("[r]: ../docs/sub/a.md\n")
        rewrite = self.planned()
        self.assert_values(rewrite, title=A_TITLE, path="../docs/Sub/A.md")
        self.assertEqual(rewrite.resolved_path, "docs/Sub/A.md")

    def test_a_fragment_mismatch_changes_only_the_fragment(self):
        self.write("docs/a.md", A)
        self.main(f'[r]: ../docs/a.md#古い "{HASH} {SEC_1}"\n')
        rewrite = self.planned()
        self.assert_values(rewrite, fragment="節")
        self.assertEqual(rewrite.resolved_path, "docs/a.md")

    def test_a_path_mismatch_keeps_a_fragment_that_matches(self):
        self.write("new/a.md", A)
        self.main(f'[r]: ../docs/a.md#節 "{HASH} {SEC_1}"\n')
        rewrite = self.planned()
        self.assert_values(rewrite, path="../new/a.md")
        self.assertEqual(rewrite.resolved_path, "new/a.md")

    def test_a_path_mismatch_changes_a_fragment_that_does_not_match(self):
        self.write("new/a.md", A)
        self.main(f'[r]: ../docs/a.md#古い "{HASH} {SEC_1}"\n')
        self.assert_values(self.planned(), path="../new/a.md", fragment="節")

    def test_the_documents_keep_their_order_and_the_original_bytes(self):
        self.write("docs/a.md", A)
        self.main("[r]: ../docs/a.md\n[s]: ../docs/a.md#節\n")
        self.main("[r]: ../docs/a.md\n", "src/n.md")
        plan = self.decide("src/m.md", "src/n.md")
        self.assertEqual(
            [(item.source_path, len(item.rewrites)) for item in plan.documents],
            [("src/m.md", 2), ("src/n.md", 1)],
        )
        for item in plan.documents:
            self.assertEqual(
                item.source_bytes, (self.root / item.source_path).read_bytes()
            )


class ReasonsTest(PlanTestCase):
    """§5.2 の各理由と、返す候補。"""

    def test_target_not_found(self):
        self.write("docs/a.md", A)
        for target in ("../docs/a.md", "../docs/none.md", "../../x.md"):
            with self.subTest(target=target):
                self.main(f'[r]: {target} "{HASH} {GONE}"\n')
                self.returned(lrp.REASON_TARGET_NOT_FOUND)

    def test_an_unresolved_path_is_null(self):
        self.main(f'[r]: ../../x.md "{HASH} {GONE}"\n')
        self.assertEqual(
            self.returned(lrp.REASON_TARGET_NOT_FOUND),
            {
                "source_path": "src/m.md",
                "source_doc_id": DOC_M,
                "resolved_path": None,
                "line": 4,
                "label": "r",
                "kind": "definition",
                "target": "../../x.md",
                "reason": "target_not_found",
            },
        )

    def test_inline_link(self):
        self.write("docs/a.md", A)
        self.main("[r](../docs/a.md)\n")
        self.assertEqual(
            self.returned(lrp.REASON_INLINE_LINK),
            {
                "source_path": "src/m.md",
                "source_doc_id": DOC_M,
                "resolved_path": "docs/a.md",
                "line": 4,
                "label": None,
                "kind": "inline",
                "target": "../docs/a.md",
                "reason": "inline_link",
                "suggested_title": A_TITLE,
            },
        )

    def test_an_inline_link_with_a_dlid(self):
        self.write("docs/a.md", A)
        for target in ("../docs/a.md", "#題"):
            with self.subTest(target=target):
                self.main(f'# 題\n\n[r]({target} "{HASH} {DOC_A}")\n')
                self.returned(lrp.REASON_INLINE_LINK)

    def test_title_without_dlid(self):
        self.write("docs/a.md", A)
        for title in ("説明", ""):
            with self.subTest(title=title):
                self.main(f'[r]: ../docs/a.md "{title}"\n')
                item = self.returned(lrp.REASON_TITLE_WITHOUT_DLID)
                self.assertEqual(item["suggested_title"], A_TITLE)

    def test_fragment_unresolved(self):
        self.write("docs/a.md", A)
        self.main("[r]: ../docs/a.md#無い\n")
        self.assertNotIn(
            "suggested_title", self.returned(lrp.REASON_FRAGMENT_UNRESOLVED)
        )

    def test_heading_without_dlid(self):
        self.write("docs/a.md", doc(DOC_A, "# 節\n"))
        self.main("[r]: ../docs/a.md#節\n")
        self.returned(lrp.REASON_HEADING_WITHOUT_DLID)

    def test_same_name_headings(self):
        self.write("docs/a.md", doc(DOC_A, section(SEC_1) + section(SEC_2)))
        self.main("[r]: ../docs/a.md#節\n")
        item = self.returned(lrp.REASON_SAME_NAME_HEADINGS)
        self.assertEqual(
            item["candidate_headings"],
            [{"line": 5, "anchor": "節-1", "section_id": SEC_2}],
        )

    def test_label_mismatch(self):
        self.write("docs/a.md", A)
        self.main(f"[{DOC_B}]: ../docs/a.md\n")
        item = self.returned(lrp.REASON_LABEL_MISMATCH)
        self.assertEqual(item["label"], DOC_B)

    def test_a_label_that_is_the_dlid_or_a_word_does_not_stop_the_title(self):
        self.write("docs/a.md", A)
        for label in (DOC_A, "説明"):
            with self.subTest(label=label):
                self.main(f"[{label}]: ../docs/a.md\n")
                self.assert_values(self.planned(), title=A_TITLE)

    def test_target_duplicated_never_enters_the_plan(self):
        self.write("docs/a.md", A)
        self.write("docs/b.md", A)
        for title in ("", f' "{HASH} {DOC_A}"'):
            with self.subTest(title=title):
                self.main(f"[r]: ../docs/a.md{title}\n")
                item = self.returned(lrp.REASON_TARGET_DUPLICATED)
                self.assertEqual(
                    item["duplicate_locations"],
                    [
                        {"path": path, "kind": "document", "line": None}
                        for path in ("docs/a.md", "docs/b.md")
                    ],
                )

    def test_path_ambiguous_target_with_several_paths(self):
        self.write("real/a.md", A)
        self.link("one/a.md", "real/a.md")
        self.main(f'[r]: ../old/a.md "{HASH} {DOC_A}"\n')
        item = self.returned(lrp.REASON_PATH_AMBIGUOUS)
        self.assertEqual(item["candidate_paths"], ["one/a.md", "real/a.md"])
        self.assertNotIn("current_path", item)

    def test_position_unknown(self):
        self.write("docs/a.md", A)
        self.main("[r]: ../docs/a.md\n")
        result = self.check()
        unknown = replace(result.evidence[0].definition, title_position=None)
        plan = lrp.decide(
            result.findings, [replace(result.evidence[0], definition=unknown)]
        )
        self.assertEqual(plan.documents, ())
        self.assertEqual(plan.returned[0]["reason"], lrp.REASON_POSITION_UNKNOWN)
        self.assertEqual(plan.returned[0]["suggested_title"], A_TITLE)

    def test_only_the_positions_of_the_written_values_matter(self):
        self.write("docs/a.md", A)
        self.write("new/b.md", doc(DOC_B))
        self.main(
            "[t]: ../docs/a.md\n"
            f'[f]: ../docs/a.md#古い "{HASH} {SEC_1}"\n'
            f'[p]: ../docs/b.md "{HASH} {DOC_B}"\n'
        )
        result = self.check()
        # 行ごとの、書かない値の位置
        unused = {
            4: ("path", "fragment"),
            5: ("title_position", "path"),
            6: ("title_position", "fragment"),
        }
        evidence = [
            replace(
                material,
                definition=replace(
                    material.definition,
                    **dict.fromkeys(unused[material.definition.line], None),
                ),
            )
            for material in result.evidence
        ]
        plan = lrp.decide(result.findings, evidence)
        self.assertEqual((plan.rewrite_count, plan.returned), (3, ()))

    def test_anchor_undetermined_of_a_fragment_mismatch(self):
        self.write("docs/a.md", A)
        self.main(f'[r]: ../docs/a.md#無い "{HASH} {DOC_A}"\n')
        item = self.returned(lrp.REASON_ANCHOR_UNDETERMINED)
        self.assertNotIn("current_anchor", item)
        self.assertNotIn("current_path", item)

    def test_an_empty_current_anchor_is_undetermined(self):
        self.write("docs/a.md", doc(DOC_A, f"# <!-- {SEC_1} -->\n"))
        self.main(f'[r]: ../docs/a.md#古い "{HASH} {SEC_1}"\n')
        self.returned(lrp.REASON_ANCHOR_UNDETERMINED)

    def test_anchor_undetermined_of_a_path_mismatch_is_planned_and_returned(self):
        self.write("new/a.md", A)
        self.main(f'[r]: ../docs/a.md#無い "{HASH} {DOC_A}"\n')
        plan = self.decide()
        self.assertEqual(plan.rewrite_count, 1)
        self.assert_values(plan.documents[0].rewrites[0], path="../new/a.md")
        self.assertEqual(
            [
                (item["reason"], item["current_path"], item["target"])
                for item in plan.returned
            ],
            [("anchor_undetermined", "new/a.md", "../docs/a.md#無い")],
        )


class PriorityTest(PlanTestCase):
    """複数の理由に当たるときは、§5.2 の表の上の理由になる。"""

    def setUp(self):
        super().setUp()
        self.same = section(SEC_1) + section(SEC_2)

    def assert_reason(self, body, reason):
        self.main(body)
        self.returned(reason)

    def test_not_found_is_before_a_duplicate_or_a_position(self):
        self.write("docs/a.md", A)
        self.assert_reason(
            f'[r]: ../docs/a.md#無い "{HASH} {GONE}"\n', lrp.REASON_TARGET_NOT_FOUND
        )

    def test_inline_link_is_before_the_others(self):
        self.write("docs/a.md", doc(DOC_A, self.same))
        self.write("docs/b.md", A)
        for body in (
            '[r](../docs/a.md "説明")\n',
            "[r](../docs/a.md#無い)\n",
            "[r](../docs/a.md#節)\n",
        ):
            with self.subTest(body=body):
                self.assert_reason(body, lrp.REASON_INLINE_LINK)

    def test_an_existing_title_is_before_the_fragment_and_the_duplicate(self):
        self.write("docs/a.md", doc(DOC_A, self.same + "# 番号なし\n"))
        self.write("docs/b.md", A)
        for fragment in ("", "#無い", "#番号なし", "#節"):
            with self.subTest(fragment=fragment):
                self.assert_reason(
                    f'[{DOC_B}]: ../docs/a.md{fragment} "説明"\n',
                    lrp.REASON_TITLE_WITHOUT_DLID,
                )

    def test_an_unavailable_title_is_before_the_label_and_the_duplicate(self):
        self.write("docs/a.md", doc(DOC_A, "# 節\n# 節\n"))
        self.write("docs/b.md", A)
        self.assert_reason(
            f"[{DOC_B}]: ../docs/a.md#無い\n", lrp.REASON_FRAGMENT_UNRESOLVED
        )
        self.assert_reason(
            f"[{DOC_B}]: ../docs/a.md#節\n", lrp.REASON_HEADING_WITHOUT_DLID
        )

    def test_same_name_headings_are_before_the_label_and_the_duplicate(self):
        self.write("docs/a.md", doc(DOC_A, self.same))
        self.write("docs/b.md", doc(DOC_B, section(SEC_1)))
        self.assert_reason(
            f"[{GONE}]: ../docs/a.md#節\n", lrp.REASON_SAME_NAME_HEADINGS
        )

    def test_the_label_is_before_the_duplicate(self):
        self.write("docs/a.md", A)
        self.write("docs/b.md", A)
        self.assert_reason(f"[{DOC_B}]: ../docs/a.md\n", lrp.REASON_LABEL_MISMATCH)

    def test_the_duplicate_is_before_the_path_and_the_anchor(self):
        self.write("real/a.md", A)
        self.link("one/a.md", "real/a.md")
        self.write("docs/b.md", A)
        self.assert_reason(
            f'[r]: ../old/a.md#無い "{HASH} {DOC_A}"\n', lrp.REASON_TARGET_DUPLICATED
        )

    def test_the_path_is_before_the_position_and_the_anchor(self):
        self.write("real/a.md", A)
        self.link("one/a.md", "real/a.md")
        self.main(f'[r]: ../old/a.md#無い "{HASH} {DOC_A}"\n')
        result = self.check()
        unknown = replace(result.evidence[0].definition, path=None, fragment=None)
        plan = lrp.decide(
            result.findings, [replace(result.evidence[0], definition=unknown)]
        )
        self.assertEqual(
            [item["reason"] for item in plan.returned], [lrp.REASON_PATH_AMBIGUOUS]
        )

    def test_the_position_is_before_the_anchor_and_keeps_the_path_out(self):
        self.write("new/a.md", A)
        self.main(f'[r]: ../docs/a.md#無い "{HASH} {DOC_A}"\n')
        result = self.check()
        unknown = replace(result.evidence[0].definition, path=None)
        plan = lrp.decide(
            result.findings, [replace(result.evidence[0], definition=unknown)]
        )
        self.assertEqual(plan.documents, ())
        self.assertEqual(
            [item["reason"] for item in plan.returned], [lrp.REASON_POSITION_UNKNOWN]
        )


class SameDocumentTest(PlanTestCase):
    """同じ文書の中を指すリンク定義。"""

    def test_an_empty_path_and_the_own_file_name_get_the_title_without_a_path(self):
        for target in ("#節", "m.md#節"):
            with self.subTest(target=target):
                body = section(SEC_1) + f"\n[r]: {target}\n"
                self.main(body)
                record = section_content_hashes(doc(DOC_M, body))[0]
                title = f"{title_value(record)} {SEC_1}"
                self.assert_values(self.planned(), title=title)

    def test_an_empty_path_gets_only_the_fragment(self):
        self.main(section(SEC_1) + f'\n[r]: #古い "{HASH} {SEC_1}"\n')
        self.assert_values(self.planned(), fragment="節")

    def test_an_empty_path_gets_a_path_when_the_section_moved(self):
        self.write("src/b.md", doc(DOC_B, section(SEC_1)))
        self.main(f'[r]: #節 "{HASH} {SEC_1}"\n')
        self.assert_values(self.planned(), path="b.md")


class FragmentFormsTest(PlanTestCase):
    """フラグメントの形と、[セクション ID]・[文書 ID]の参照。"""

    def setUp(self):
        super().setUp()
        self.write("docs/a.md", doc(DOC_A, section(SEC_1) + '\n<a id="manual"></a>\n'))

    def test_a_section_reference_without_its_anchor_gets_the_anchor(self):
        for fragment in ("", "#manual"):
            with self.subTest(fragment=fragment):
                self.main(f'[r]: ../docs/a.md{fragment} "{HASH} {SEC_1}"\n')
                self.assert_values(self.planned(), fragment="節")

    def test_a_document_reference_to_a_heading_is_not_rewritten(self):
        self.main(f'[r]: ../docs/a.md#節 "{HASH} {DOC_A}"\n')
        self.assertEqual(self.decide(), lrp.RewritePlan((), ()))


class SeveralSourcePathsTest(PlanTestCase):
    """参照元の文書に、複数のパスで届くとき。"""

    def test_paths_that_reach_different_documents_are_returned(self):
        self.write("a.md", A)
        self.write("x/a.md", doc(DOC_B))
        self.main("[r]: ../a.md\n", "src/m.md")
        self.link("x/y/m.md", "src/m.md")
        item = self.returned(lrp.REASON_PATH_AMBIGUOUS)
        self.assertEqual(item["candidate_paths"], ["a.md", "x/a.md"])
        self.assertIsNone(item["resolved_path"])
        self.assertNotIn("suggested_title", item)

    def test_a_relative_path_that_depends_on_the_source_path_is_returned(self):
        self.write("new/a.md", A)
        self.main(f'[r]: ../old/a.md "{HASH} {DOC_A}"\n', "src/m.md")
        self.link("x/y/m.md", "src/m.md")
        item = self.returned(lrp.REASON_PATH_AMBIGUOUS)
        self.assertEqual(item["current_path"], "new/a.md")


class WholePlanTest(PlanTestCase):
    """すべての検出事項を通した決まり。"""

    def setUp(self):
        super().setUp()
        self.write("docs/a.md", A)
        self.write("docs/dup1.md", doc(DOC_B))
        self.write("docs/dup2.md", doc(DOC_B))
        self.write("new/c.md", doc("dl-00000c", section(SEC_2, "移動")))
        self.main(
            "[i](../docs/a.md)\n\n"
            "[t]: ../docs/a.md\n"
            '[u]: ../docs/a.md "説明"\n'
            '[v]: ../docs/a.md ""\n'
            "[w]: ../docs/a.md#無い\n"
            f'[f]: ../docs/a.md#古い "{HASH} {SEC_1}"\n'
            f'[g]: ../docs/a.md#無い "{HASH} {DOC_A}"\n'
            f'[p]: ../old/c.md#移動 "{HASH} {SEC_2}"\n'
            f'[q]: ../old/c.md#無い "{HASH} dl-00000c"\n'
            f'[d]: ../docs/dup1.md "{HASH} {DOC_B}"\n'
            f'[n]: ../docs/a.md "{HASH} {GONE}"\n'
        )
        self.result = self.check()
        self.plan = lrp.decide(self.result.findings, self.result.evidence)

    def test_every_finding_is_planned_or_returned_and_only_one_kind_is_both(self):
        planned = {
            rewrite.definition.line
            for document in self.plan.documents
            for rewrite in document.rewrites
        }
        returned = {item["line"]: item["reason"] for item in self.plan.returned}
        self.assertEqual(len(self.result.findings), 11)
        self.assertEqual(
            planned | returned.keys(), {item["line"] for item in self.result.findings}
        )
        self.assertEqual(
            {line: returned[line] for line in planned & returned.keys()},
            {13: "anchor_undetermined"},
        )
        self.assertEqual(
            {f["line"]: f["category"] for f in self.result.findings}[13],
            "path_mismatch",
        )

    def test_no_title_is_planned_for_a_definition_that_has_one(self):
        rewrites = [
            rewrite for document in self.plan.documents for rewrite in document.rewrites
        ]
        self.assertTrue(any(rewrite.title for rewrite in rewrites))
        self.assertFalse(
            [r for r in rewrites if r.title is not None and r.definition.has_title]
        )

    def test_no_file_is_opened(self):
        def refuse(*_args, **_kwargs):
            raise AssertionError("ファイルを開いた")

        with (
            mock.patch.object(builtins, "open", refuse),
            mock.patch.object(io, "open", refuse),
            mock.patch.object(os, "open", refuse),
            mock.patch.object(os, "stat", refuse),
        ):
            plan = lrp.decide(self.result.findings, self.result.evidence)
        self.assertEqual(plan, self.plan)


class ReturnedGuidanceTest(unittest.TestCase):
    """§8 の、返された参照の案内。"""

    UNSEARCHED = [{"path": "x.md", "reason": "読めない"}]

    def guidance(self, *reasons, unsearched=()):
        return lrp.returned_guidance([{"reason": r} for r in reasons], unsearched)

    def test_nothing_returned_gives_nothing(self):
        self.assertEqual(self.guidance(unsearched=self.UNSEARCHED), [])

    def test_returned_references_are_shown_to_the_user_before_the_fix(self):
        (line,) = self.guidance("inline_link", "label_mismatch")
        for words in ("2 件", "承認された分だけ", "利用者に確認できない文脈"):
            self.assertIn(words, line)

    def test_duplicates_have_their_own_line(self):
        lines = self.guidance("target_duplicated", "inline_link")
        self.assertEqual(len(lines), 2)
        for words in ("1 件", "原本", "issue-dlid", "検査し直す"):
            self.assertIn(words, lines[1])

    def test_an_oversight_needs_both_conditions(self):
        both = self.guidance("target_not_found", unsearched=self.UNSEARCHED)
        self.assertEqual(len(both), 2)
        self.assertIn("参照を消さない", both[1])
        self.assertEqual(len(self.guidance("target_not_found")), 1)
        self.assertEqual(
            len(self.guidance("inline_link", unsearched=self.UNSEARCHED)), 1
        )


class RecordedScopeTest(PlanTestCase):
    """体系の中のパスが 1 つに決まれば、複数のパスで届く参照先も計画に入る。"""

    def test_the_path_in_the_recorded_scope_is_written(self):
        self.write("real/a.md", A)
        self.link("one/a.md", "real/a.md")
        self.main(f'[r]: ../old/a.md "{HASH} {DOC_A}"\n')
        state_store.save_document_scope(
            self.root,
            "test",
            {"key": "k", "paths": [], "dirs": ["src", "one"], "exclude": []},
        )
        self.assert_values(self.planned(), path="../one/a.md")


if __name__ == "__main__":
    unittest.main()
