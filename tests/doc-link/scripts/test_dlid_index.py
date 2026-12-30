import dataclasses
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS_DIR = PROJECT_ROOT / "plugins" / "doc-link" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import change_set  # noqa: E402
import dlid_change  # noqa: E402
import dlid_index  # noqa: E402
import link_check  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_support import ProjectTestCase, unreadable_reference_source  # noqa: E402
import state_fixtures  # noqa: E402
import state_store  # noqa: E402
import target_spec  # noqa: E402
from content_hash import document_content_hash, section_content_hashes  # noqa: E402
from markdown_reader import read_document  # noqa: E402

ID_A = "DLID-0123456789ab"
ID_B = "DLID-abcdefghjkmn"
ID_C = "DLID-pqrstvwxyz01"
S1 = "DLID-00000000s001"
S2 = "DLID-00000000s002"
S3 = "DLID-00000000s003"

A_TEXT = f"""---
doc_link_id: {ID_A}
---
# A {S1}

[to b][b] [sec][s3] [gone][g]

## Sub {S2}

[b]: b.md "{ID_B}"
[s3]: b.md#b-{S3.lower()} "{S3}"
[g]: missing.md "{ID_C}"
"""

B_TEXT = f"""---
doc_link_id: {ID_B}
---
# B {S3}
"""


class Base(ProjectTestCase):
    def setUp(self):
        super().setUp()
        self.write("docs/a.md", A_TEXT)
        self.write("docs/b.md", B_TEXT)

    def prepare(self, files=("docs/a.md", "docs/b.md")):
        cs = dlid_change.build_dlid_change_set(self.root, list(files))
        current = {}
        for item in cs.confirmed_documents:
            text = (self.root / item.path).read_text(encoding="utf-8")
            current[item.doc_link_id] = (item.path, read_document(text), text)
        check = dlid_index.check_references(self.root, cs.confirmed_documents)
        return cs, current, check


class AssembleFactsTest(Base):
    def test_returns_only_sections_references_and_last_checks(self):
        cs, current, check = self.prepare()
        facts = dlid_index.assemble_facts(
            self.root, cs.confirmed_documents, current, check
        )
        self.assertEqual(set(facts), {"sections", "references", "last_checks"})

    def test_sections_use_heading_position_and_section_hash(self):
        cs, current, check = self.prepare()
        facts = dlid_index.assemble_facts(
            self.root, cs.confirmed_documents, current, check
        )
        hashes = section_content_hashes(A_TEXT)
        self.assertEqual(
            facts["sections"][:2],
            [
                {
                    "doc_link_id": ID_A,
                    "section_id": S1,
                    "heading": "A",
                    "position": 0,
                    "content_hash": hashes[0],
                },
                {
                    "doc_link_id": ID_A,
                    "section_id": S2,
                    "heading": "Sub",
                    "position": 1,
                    "content_hash": hashes[1],
                },
            ],
        )
        self.assertEqual(
            [entry["section_id"] for entry in facts["sections"]], [S1, S2, S3]
        )

    def test_references_record_the_check_results_and_the_section_owner(self):
        cs, current, check = self.prepare()
        facts = dlid_index.assemble_facts(
            self.root, cs.confirmed_documents, current, check
        )
        refs = {r["position"]: r for r in facts["references"]}
        self.assertEqual(sorted(refs), [0, 1, 2])
        self.assertEqual(refs[0]["kind"], "document")
        self.assertEqual(refs[0]["target_doc_id"], ID_B)
        self.assertEqual(refs[0]["check"]["result"], "match")
        self.assertEqual(refs[1]["kind"], "section")
        self.assertEqual(refs[1]["target_section_id"], S3)
        self.assertEqual(refs[1]["target_doc_id"], ID_B)
        self.assertEqual(refs[2]["kind"], dlid_index.KIND_UNKNOWN)
        self.assertEqual(refs[2]["check"]["result"], "absent")
        self.assertEqual(
            facts["last_checks"],
            [
                {"doc_link_id": ID_A, "result": dlid_index.RESULT_SUCCESS},
                {"doc_link_id": ID_B, "result": dlid_index.RESULT_SUCCESS},
            ],
        )

    def test_section_owner_outside_the_targets_comes_from_recorded_facts(self):
        # b.md は今回の対象に入らない。その節の所属は、確定した事実として記録された値から引く
        state_fixtures.save_document(
            self.root,
            "test",
            {
                "doc_link_id": ID_B,
                "path": "docs/b.md",
                "title": "t",
                "purpose": "p",
                "summary": [],
                "tasks": [],
                "keywords": [],
                "content_hash": document_content_hash(B_TEXT),
                "applied_hash": document_content_hash(B_TEXT),
                "sections": [
                    {
                        "section_id": S3,
                        "heading": "B",
                        "position": 0,
                        "content_hash": section_content_hashes(B_TEXT)[0],
                    }
                ],
                "references": [],
                "last_check": None,
            },
        )
        cs, current, check = self.prepare(files=("docs/a.md",))
        facts = dlid_index.assemble_facts(
            self.root, cs.confirmed_documents, current, check
        )
        section_ref = next(r for r in facts["references"] if r["kind"] == "section")
        self.assertEqual(section_ref["target_doc_id"], ID_B)

    def test_a_result_for_another_path_fails(self):
        cs, current, check = self.prepare()
        for name in ("matched", "findings"):
            with self.subTest(name=name):
                other = [
                    {**found, "source_path": "docs/other.md"}
                    for found in getattr(check, name)
                ]
                with self.assertRaises(dlid_index.FactsFailure) as caught:
                    dlid_index.assemble_facts(
                        self.root,
                        cs.confirmed_documents,
                        current,
                        dataclasses.replace(check, **{name: other}),
                    )
                (problem,) = caught.exception.problems
                self.assertEqual(
                    (problem.path, problem.field), ("docs/other.md", "references")
                )

    def test_unreadable_recorded_state_fails_when_owners_outside_are_needed(self):
        documents = self.root / ".doc-link" / "documents"
        documents.mkdir(parents=True)
        (documents / "broken.json").write_text("{broken", encoding="utf-8")
        cs, current, check = self.prepare(files=("docs/a.md",))
        with self.assertRaises(dlid_index.FactsFailure) as caught:
            dlid_index.assemble_facts(self.root, cs.confirmed_documents, current, check)
        self.assertEqual(caught.exception.problems[0].field, "references")


class RecordedReferenceTest(ProjectTestCase):
    """[DLID 記録]の参照に書く値（DES-016 §7.3）。"""

    TEXT = f"---\ndoc_link_id: {ID_A}\n---\n# A {S1}\n\n"

    def entries(self, *definitions):
        """定義の並び（リンク先、title の[DLID]）を持つ文書の、[DLID 記録]の参照と最終検査状態。"""
        self.write(
            "docs/a.md",
            self.TEXT
            + "\n".join(
                f'[r{index}]: {target} "{dlid}"'
                for index, (target, dlid) in enumerate(definitions)
            )
            + "\n",
        )
        dlid_index.build(
            self.root,
            "t",
            target_spec.TargetSpec(key="k", paths=("docs/a.md",)),
            ["docs/a.md"],
        )
        record = state_store.load_dlid_record(self.root, ID_A)
        return sorted(record["references"], key=lambda e: e["position"]), record[
            "last_check"
        ]

    def assert_recorded(self, target, dlid, kind, scope, result, found_path):
        with self.subTest(target=target, dlid=dlid):
            (entry,), last_check = self.entries((target, dlid))
            section = kind == "section"
            self.assertEqual(
                entry,
                {
                    "source_section_id": None,
                    "position": 0,
                    "target_doc_id": dlid,
                    "target_section_id": dlid if section else None,
                    "recorded_path": target,
                    "kind": kind,
                    "check": {
                        "scope": scope,
                        "result": result,
                        "found_path": found_path,
                    },
                },
            )
            self.assertEqual(last_check, {"result": "success"})

    def test_match_and_fragment_mismatch_record_the_linked_path(self):
        self.write("sub/b.md", B_TEXT)
        self.write("top.md", f"# T {S2}\n")
        anchor = f"b-{S3.lower()}"
        for case in (
            ("../sub/b.md", ID_B, "document", "sub", "match", "sub/b.md"),
            ("../sub/b.md#", ID_B, "document", "sub", "match", "sub/b.md"),
            (f"../sub/b.md#{anchor}", S3, "section", "sub", "match", "sub/b.md"),
            ("../sub/b.md#x", ID_B, "document", "sub", "fragment_mismatch", "sub/b.md"),
            ("../sub/b.md", S3, "section", "sub", "fragment_mismatch", "sub/b.md"),
            ("../top.md#x", S2, "section", ".", "fragment_mismatch", "top.md"),
        ):
            self.assert_recorded(*case)

    def test_path_mismatch_records_the_current_path(self):
        self.write("new/b.md", B_TEXT)
        for target, dlid, kind, scope in (
            ("../old/b.md", ID_B, "document", "old"),
            ("../old/b.md#x", S3, "section", "old"),
            ("../b.html", ID_B, "document", "."),
            ("../../b.md", ID_B, "document", ""),
        ):
            self.assert_recorded(target, dlid, kind, scope, "path_mismatch", "new/b.md")

    def test_a_current_path_that_is_not_determined_is_null(self):
        self.write("new/b.md", B_TEXT)
        (self.root / "new/c.md").symlink_to(self.root / "new/b.md")
        self.assert_recorded(
            "../old/b.md", ID_B, "document", "old", "path_mismatch", None
        )

    def test_the_other_categories_record_neither_the_path_nor_the_kind(self):
        self.write("sub/b.md", B_TEXT)
        self.write("sub/x.html", "<p>")
        self.write("one/d.md", f"# D {S2}\n")
        self.write("two/d.md", f"# D {S2}\n")
        for target, dlid, scope, result in (
            ("../one/d.md", S2, "one", "duplicate"),
            ("../sub/b.md#x", ID_C, "sub", "absent"),  # missing_section
            ("../sub/none.md", ID_C, "sub", "absent"),
            ("../none/x.md", ID_C, "none", "absent"),
            ("../sub/x.html", ID_C, "sub", "unresolved"),
            ("../../x.md", ID_C, "", "unresolved"),
        ):
            self.assert_recorded(target, dlid, "unknown", scope, result, None)

    def test_positions_follow_the_lines_whatever_the_category(self):
        self.write("sub/b.md", B_TEXT)
        definitions = (
            ("../none/x.md", ID_C),
            ("../sub/b.md", ID_B),
            ("../old/b.md", ID_B),
            ("../sub/b.md#", ID_B),
            ("../../x.md", ID_C),
        )
        entries, last_check = self.entries(*definitions)
        self.assertEqual([e["position"] for e in entries], [0, 1, 2, 3, 4])
        self.assertEqual(
            [(e["recorded_path"], e["target_doc_id"]) for e in entries],
            list(definitions),
        )
        self.assertEqual(last_check, {"result": "success"})
        # 記録した参照は、現物の参照記述と同じ値で比べられる
        (change,) = dlid_change.build_dlid_change_set(
            self.root, ["docs/a.md"]
        ).documents
        self.assertTrue(change.unchanged)


class CheckReferencesTest(Base):
    def test_an_unreadable_source_fails_with_its_id_path_and_cause(self):
        confirmed = self.prepare()[0].confirmed_documents
        with unreadable_reference_source("docs/b.md"):
            with self.assertRaises(dlid_index.ReferenceFailure) as caught:
                dlid_index.check_references(self.root, confirmed)
        (problem,) = caught.exception.problems
        self.assertEqual(
            (problem.doc_link_id, problem.path, problem.field),
            (ID_B, "docs/b.md", "references"),
        )
        self.assertIn("読めない", problem.cause)

    def test_an_invalid_symlinks_setting_fails(self):
        confirmed = self.prepare()[0].confirmed_documents
        self.write(".doc-link/config.json", '{"symlinks": "maybe"}')
        with self.assertRaises(dlid_index.ReferenceFailure) as caught:
            dlid_index.check_references(self.root, confirmed)
        self.assertIn("symlinks", caught.exception.problems[0].cause)

    def test_the_symlinks_setting_is_passed_to_the_check(self):
        confirmed = self.prepare()[0].confirmed_documents
        for setting, follow in (("skip", False), ("follow", True)):
            with self.subTest(setting=setting):
                self.write(".doc-link/config.json", '{"symlinks": "%s"}' % setting)
                with unittest.mock.patch.object(
                    link_check, "check", wraps=link_check.check
                ) as check:
                    dlid_index.check_references(self.root, confirmed)
                check.assert_called_once()
                self.assertEqual(check.call_args.args[1], ["docs/a.md", "docs/b.md"])
                self.assertEqual(check.call_args.kwargs["follow_outside"], follow)


class IndexProblemTest(unittest.TestCase):
    def test_to_dict(self):
        problem = dlid_index.IndexProblem("id", "p.md", "f", "原因")
        self.assertEqual(
            problem.to_dict(),
            {"doc_link_id": "id", "path": "p.md", "field": "f", "cause": "原因"},
        )


class RecordsTest(unittest.TestCase):
    """[DLID 索引]の記録の書き込み（パスの記録と、確定した事実の公開）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def facts(self):
        return {
            "sections": [
                {
                    "doc_link_id": ID_A,
                    "section_id": S1,
                    "heading": "A",
                    "position": 0,
                    "content_hash": "c" * 64,
                }
            ],
            "references": [
                {
                    "source_doc_id": ID_A,
                    "source_section_id": None,
                    "position": 0,
                    "target_doc_id": ID_B,
                    "target_section_id": None,
                    "recorded_path": "b.md",
                    "kind": "document",
                    "check": {"scope": "docs", "result": "match", "found_path": None},
                }
            ],
            "last_checks": [{"doc_link_id": ID_A, "result": "success"}],
        }

    def confirmed(self):
        return (
            change_set.ConfirmedDocument(ID_A, "docs/a.md"),
            change_set.ConfirmedDocument(ID_B, "docs/b.md"),
        )

    def test_the_path_of_an_unknown_document_makes_a_record_without_facts(self):
        self.assertIsNone(dlid_index.recorded_path(self.root, ID_A))
        self.assertTrue(dlid_index.record_path(self.root, "t", ID_A, "docs/a.md"))
        record = state_store.load_dlid_record(self.root, ID_A)
        self.assertEqual(
            record,
            {
                "doc_link_id": ID_A,
                "path": "docs/a.md",
                "indexed_hash": None,
                "sections": [],
                "references": [],
                "last_check": None,
            },
        )
        self.assertEqual(dlid_index.recorded_path(self.root, ID_A), "docs/a.md")

    def test_recording_the_path_keeps_the_confirmed_facts(self):
        dlid_index.publish_records(
            self.root,
            "t",
            self.confirmed(),
            {ID_A: "a" * 64, ID_B: "b" * 64},
            self.facts(),
        )
        self.assertTrue(dlid_index.record_path(self.root, "t", ID_A, "moved/a.md"))
        record = state_store.load_dlid_record(self.root, ID_A)
        self.assertEqual(record["path"], "moved/a.md")
        self.assertEqual(record["indexed_hash"], "a" * 64)
        self.assertEqual(len(record["sections"]), 1)
        self.assertFalse(dlid_index.record_path(self.root, "t", ID_A, "moved/a.md"))

    def test_a_broken_record_is_not_replaced_by_the_path(self):
        dlid_index.record_path(self.root, "t", ID_A, "docs/a.md")
        state_store.dlid_record_path(self.root, ID_A).write_bytes(b"{broken")
        with self.assertRaises(state_store.StateStoreError) as caught:
            dlid_index.record_path(self.root, "t", ID_A, "docs/a.md")
        self.assertEqual(caught.exception.kind, state_store.KIND_CORRUPT)
        with self.assertRaises(state_store.StateStoreError):
            dlid_index.recorded_path(self.root, ID_A)

    def test_publishing_writes_each_documents_facts_and_the_indexed_hash(self):
        self.assertTrue(
            dlid_index.publish_records(
                self.root,
                "t",
                self.confirmed(),
                {ID_A: "a" * 64, ID_B: "b" * 64},
                self.facts(),
            )
        )
        a = state_store.load_dlid_record(self.root, ID_A)
        self.assertEqual((a["path"], a["indexed_hash"]), ("docs/a.md", "a" * 64))
        self.assertEqual([s["section_id"] for s in a["sections"]], [S1])
        self.assertEqual(a["references"][0]["target_doc_id"], ID_B)
        self.assertNotIn("source_doc_id", a["references"][0])
        self.assertEqual(a["last_check"], {"result": "success"})
        b = state_store.load_dlid_record(self.root, ID_B)
        self.assertEqual((b["sections"], b["references"]), ([], []))
        self.assertIsNone(b["last_check"])
        self.assertFalse(
            dlid_index.publish_records(
                self.root,
                "t",
                self.confirmed(),
                {ID_A: "a" * 64, ID_B: "b" * 64},
                self.facts(),
            )
        )

    def test_publishing_needs_no_toc(self):
        dlid_index.publish_records(
            self.root,
            "t",
            self.confirmed(),
            {ID_A: "a" * 64, ID_B: "b" * 64},
            self.facts(),
        )
        self.assertFalse((self.root / ".doc-link" / "toc").exists())
        self.assertEqual(state_store.list_toc_keys(self.root), [])

    def test_a_write_failure_is_a_facts_failure_for_that_document(self):
        with unittest.mock.patch("state_store.os.replace", side_effect=OSError("boom")):
            with self.assertRaises(dlid_index.FactsFailure) as caught:
                dlid_index.publish_records(
                    self.root,
                    "t",
                    self.confirmed(),
                    {ID_A: "a" * 64, ID_B: "b" * 64},
                    self.facts(),
                )
        (problem,) = caught.exception.problems
        self.assertEqual((problem.doc_link_id, problem.path), (ID_A, "docs/a.md"))
        self.assertEqual(problem.field, "record")


class BuildTest(Base):
    """[DLID 索引]の構築。[ToC]なしで、記録の公開と文書スコープの記録までを行う。"""

    def spec(self):
        return target_spec.TargetSpec(key="k", dirs=("docs",))

    def build(self, files=("docs/a.md", "docs/b.md")):
        return dlid_index.build(self.root, "t", self.spec(), list(files))

    def test_publishes_every_record_and_the_scope_without_a_toc(self):
        result = self.build()
        self.assertTrue(result.written)
        self.assertEqual(
            sorted(state_store.list_dlid_ids(self.root)), sorted([ID_A, ID_B])
        )
        record = state_store.load_dlid_record(self.root, ID_A)
        self.assertEqual(record["indexed_hash"], document_content_hash(A_TEXT))
        self.assertEqual({e["section_id"] for e in record["sections"]}, {S1, S2})
        self.assertTrue(state_store.document_scope_path(self.root, "k").is_file())
        self.assertFalse((self.root / ".doc-link" / "toc").exists())
        self.assertEqual(state_store.list_toc_keys(self.root), [])

    def test_the_first_result_is_the_difference_from_nothing(self):
        result = self.build()
        self.assertTrue(result.changes.first_build)
        self.assertEqual(
            result.changes.summary()["documents"][change_set.CHANGE_NEW], 2
        )
        self.assertEqual(
            result.reference_check,
            {
                "summary": {"absent": 1, "match": 2},
                "unverified_links": 0,
                "duplicate_definitions": 0,
                "unsearched_documents": 0,
                "unreadable_scopes": 0,
            },
        )

    def test_a_second_build_changes_nothing(self):
        self.build()
        before = {
            p: p.read_bytes()
            for p in (self.root / ".doc-link").rglob("*")
            if p.is_file()
        }
        result = self.build()
        self.assertFalse(result.written)
        self.assertFalse(result.changes.first_build)
        self.assertEqual(result.changes.summary()["documents"]["unchanged"], 2)
        after = {
            p: p.read_bytes()
            for p in (self.root / ".doc-link").rglob("*")
            if p.is_file()
        }
        self.assertEqual(before, after)

    def test_a_change_is_reported_against_the_previous_index(self):
        self.build()
        self.write("docs/b.md", B_TEXT + "\n追記\n")
        result = self.build()
        self.assertTrue(result.written)
        self.assertEqual(
            result.changes.summary()["documents"][change_set.CHANGE_CONTENT], 1
        )
        self.assertEqual(
            state_store.load_dlid_record(self.root, ID_B)["indexed_hash"],
            document_content_hash(B_TEXT + "\n追記\n"),
        )

    def test_an_unreadable_reference_source_fails_before_any_record_is_written(self):
        with unreadable_reference_source("docs/a.md"):
            with self.assertRaises(dlid_index.BuildFailure) as caught:
                self.build()
        self.assertEqual(caught.exception.stage, dlid_index.STAGE_REFERENCES)
        self.assertEqual(state_store.list_dlid_ids(self.root), [])
        self.assertFalse(state_store.document_scope_path(self.root, "k").exists())

    def test_a_failure_to_assemble_fails_before_any_record_is_written(self):
        problem = dlid_index.IndexProblem(ID_A, "docs/a.md", "references", "組めない")
        with unittest.mock.patch.object(
            dlid_index,
            "assemble_facts",
            side_effect=dlid_index.FactsFailure([problem]),
        ):
            with self.assertRaises(dlid_index.BuildFailure) as caught:
                self.build()
        self.assertEqual(caught.exception.stage, dlid_index.STAGE_ASSEMBLY)
        self.assertEqual(state_store.list_dlid_ids(self.root), [])
        self.assertFalse(state_store.document_scope_path(self.root, "k").exists())

    def test_a_write_failure_is_a_publish_failure_and_records_no_scope(self):
        with unittest.mock.patch("state_store.os.replace", side_effect=OSError("boom")):
            with self.assertRaises(dlid_index.BuildFailure) as caught:
                self.build()
        self.assertEqual(caught.exception.stage, dlid_index.STAGE_PUBLISH)
        self.assertFalse(state_store.document_scope_path(self.root, "k").exists())

    def test_a_broken_record_fails_in_the_change_stage(self):
        self.build()
        state_store.dlid_record_path(self.root, ID_A).write_bytes(b"{broken")
        with self.assertRaises(dlid_index.BuildFailure) as caught:
            self.build()
        self.assertEqual(caught.exception.stage, dlid_index.STAGE_CHANGES)

    def test_an_unreadable_target_fails_before_any_record_is_written(self):
        (self.root / "docs/b.md").write_bytes(b"\xff\xfe")
        with self.assertRaises(dlid_index.BuildFailure) as caught:
            self.build()
        self.assertEqual(caught.exception.stage, dlid_index.STAGE_CHANGES)
        self.assertEqual([p.path for p in caught.exception.problems], ["docs/b.md"])
        self.assertEqual(state_store.list_dlid_ids(self.root), [])
        self.assertFalse(state_store.document_scope_path(self.root, "k").exists())

    def test_documents_without_an_id_are_excluded_and_not_recorded(self):
        self.write("docs/c.md", "# C\n")
        result = self.build(("docs/a.md", "docs/b.md", "docs/c.md"))
        self.assertEqual(
            [(e.path, e.reason) for e in result.changes.excluded],
            [("docs/c.md", change_set.REASON_MISSING)],
        )
        self.assertEqual(len(state_store.list_dlid_ids(self.root)), 2)

    def test_what_cannot_be_read_and_document_errors_do_not_stop_the_build(self):
        self.write("other/bad.md", b"\xff\xfe")
        self.write(".doc-link/scopes/broken.json", "{")
        self.write("docs/a.md", A_TEXT + f'[p]: ../other/bad.md\n[B]: b.md "{ID_B}"\n')
        result = self.build()
        self.assertEqual(
            {k: v for k, v in result.reference_check.items() if k != "summary"},
            {name: 1 for name in dlid_index.REPORTED_ITEMS},
        )
        self.assertEqual(len(result.warnings), 3)

    def test_the_report_has_only_formal_references(self):
        self.write("docs/a.md", A_TEXT + f'[plain]: b.md\n\n[x](b.md "{ID_B}")\n')
        result = self.build()
        self.assertEqual(
            [f["category"] for f in result.reference_detail["reference_findings"]],
            ["absent"],
        )
        self.assertEqual(result.reference_check["summary"], {"absent": 1, "match": 2})
        self.assertEqual(
            len(state_store.load_dlid_record(self.root, ID_A)["references"]), 3
        )

    def test_a_missing_section_is_counted_apart_from_an_absent_target(self):
        self.write("docs/a.md", A_TEXT + f'[m]: b.md#x "{ID_C}"\n')
        self.assertEqual(
            self.build().reference_check["summary"],
            {"absent": 1, "match": 2, "missing_section": 1},
        )


if __name__ == "__main__":
    unittest.main()
