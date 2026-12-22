import ast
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

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import state_fixtures  # noqa: E402
import state_store  # noqa: E402
import target_spec  # noqa: E402
from content_hash import document_content_hash, section_content_hashes  # noqa: E402
from markdown_reader import read_document  # noqa: E402
from reference_check import (  # noqa: E402
    DirectoryScanner,
    ReferenceCheckError,
    check_document,
)

ID_A = "DLID-0123456789ab"
ID_B = "DLID-abcdefghjkmn"
ID_C = "DLID-pqrstvwxyz01"
S1 = "DLID-00000000s001"
S2 = "DLID-00000000s002"
S3 = "DLID-00000000s003"
WHEN = "2026-11-13T00:00:00+00:00"

A_TEXT = f"""---
doc_link_id: {ID_A}
---
# A {S1}

[to b][b] [sec][s3] [gone][g]

## Sub {S2}

[b]: b.md "{ID_B}"
[s3]: b.md "{S3}"
[g]: missing.md "{ID_C}"
"""

B_TEXT = f"""---
doc_link_id: {ID_B}
---
# B {S3}
"""

TOC_ONLY_MODULES = frozenset(
    {
        "toc_candidate",
        "toc_check",
        "update_plan",
        "search_prepare",
        "docdb_sync",
        "docdb_client",
        "docdb_search",
        "docdb_runtime",
        "docdb_contract",
        "docdb_identity",
        "backend_select",
        "backend_config",
    }
)


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.write("docs/a.md", A_TEXT)
        self.write("docs/b.md", B_TEXT)

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))

    def prepare(self, files=("docs/a.md", "docs/b.md"), scope=None):
        cs = dlid_change.build_dlid_change_set(self.root, list(files))
        current = {}
        for item in cs.confirmed_documents:
            text = (self.root / item.path).read_text(encoding="utf-8")
            current[item.doc_link_id] = (item.path, read_document(text), text)
        scanner = DirectoryScanner(self.root, list(files if scope is None else scope))
        results = {
            item.doc_link_id: check_document(
                self.root, item.path, checked_at=WHEN, scanner=scanner
            )
            for item in cs.confirmed_documents
        }
        return cs, current, results


class AssembleFactsTest(Base):
    def test_returns_only_sections_references_and_last_checks(self):
        cs, current, results = self.prepare()
        facts = dlid_index.assemble_facts(
            self.root, cs.confirmed_documents, current, results
        )
        self.assertEqual(set(facts), {"sections", "references", "last_checks"})

    def test_sections_use_heading_position_and_section_hash(self):
        cs, current, results = self.prepare()
        facts = dlid_index.assemble_facts(
            self.root, cs.confirmed_documents, current, results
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
        cs, current, results = self.prepare()
        facts = dlid_index.assemble_facts(
            self.root, cs.confirmed_documents, current, results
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
        cs, current, _ = self.prepare(files=("docs/a.md",))
        scanner = DirectoryScanner(self.root, ["docs/a.md", "docs/b.md"])
        results = {
            item.doc_link_id: check_document(
                self.root, item.path, checked_at=WHEN, scanner=scanner
            )
            for item in cs.confirmed_documents
        }
        facts = dlid_index.assemble_facts(
            self.root, cs.confirmed_documents, current, results
        )
        section_ref = next(r for r in facts["references"] if r["kind"] == "section")
        self.assertEqual(section_ref["target_doc_id"], ID_B)

    def test_a_document_without_a_check_result_fails(self):
        cs, current, results = self.prepare()
        del results[ID_B]
        with self.assertRaises(dlid_index.FactsFailure) as caught:
            dlid_index.assemble_facts(
                self.root, cs.confirmed_documents, current, results
            )
        problem = caught.exception.problems[0]
        self.assertEqual((problem.doc_link_id, problem.field), (ID_B, "references"))

    def test_a_result_for_another_path_fails(self):
        cs, current, results = self.prepare()
        results[ID_A] = [
            dataclasses.replace(result, source_path="docs/other.md")
            for result in results[ID_A]
        ]
        with self.assertRaises(dlid_index.FactsFailure) as caught:
            dlid_index.assemble_facts(
                self.root, cs.confirmed_documents, current, results
            )
        problem = caught.exception.problems[0]
        self.assertEqual((problem.doc_link_id, problem.field), (ID_A, "references"))
        self.assertIn("docs/other.md", problem.cause)

    def test_unreadable_recorded_state_fails_when_owners_outside_are_needed(self):
        documents = self.root / ".doc-link" / "documents"
        documents.mkdir(parents=True)
        (documents / "broken.json").write_text("{broken", encoding="utf-8")
        cs, current, results = self.prepare(
            files=("docs/a.md",), scope=("docs/a.md", "docs/b.md")
        )
        with self.assertRaises(dlid_index.FactsFailure) as caught:
            dlid_index.assemble_facts(
                self.root, cs.confirmed_documents, current, results
            )
        self.assertEqual(caught.exception.problems[0].field, "references")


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
        self.assertEqual(result.reference_summary, {"absent": 1, "match": 2})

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
        with unittest.mock.patch.object(
            dlid_index, "check_document", side_effect=ReferenceCheckError("読めない")
        ):
            with self.assertRaises(dlid_index.BuildFailure) as caught:
                self.build()
        self.assertEqual(caught.exception.stage, dlid_index.STAGE_REFERENCES)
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

    def test_documents_without_an_id_are_excluded_and_not_recorded(self):
        self.write("docs/c.md", "# C\n")
        result = self.build(("docs/a.md", "docs/b.md", "docs/c.md"))
        self.assertEqual(
            [(e.path, e.reason) for e in result.changes.excluded],
            [("docs/c.md", change_set.REASON_MISSING)],
        )
        self.assertEqual(len(state_store.list_dlid_ids(self.root)), 2)

    def test_reference_report_counts_by_status_and_lists_the_findings(self):
        result = self.build()
        self.assertEqual(len(result.reference_findings), 1)
        self.assertEqual(result.reference_findings[0]["status"], "absent")


class DependencyDirectionTest(unittest.TestCase):
    """[DLID 索引]は[ToC]に依存しない。依存は[ToC]→[DLID 索引]の一方向だけである。"""

    def imported_modules(self, name):
        tree = ast.parse((SCRIPTS_DIR / f"{name}.py").read_text(encoding="utf-8"))
        found = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                found.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                found.add(node.module.split(".")[0])
        return found

    def test_dlid_index_does_not_import_toc_modules(self):
        self.assertEqual(self.imported_modules("dlid_index") & TOC_ONLY_MODULES, set())

    def test_toc_candidate_depends_on_dlid_index(self):
        self.assertIn("dlid_index", self.imported_modules("toc_candidate"))


if __name__ == "__main__":
    unittest.main()
