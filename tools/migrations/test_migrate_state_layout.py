"""配布物外の一度限りの移行（管理状態の配置の分離）の試験。"""

import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

MIGRATIONS = Path(__file__).resolve().parent
ROOT = MIGRATIONS.parents[1]
sys.path.insert(0, str(MIGRATIONS))

import migrate_state_layout as migration  # noqa: E402

import state_store  # noqa: E402

HASH_A = "a" * 64
HASH_B = "b" * 64
TIME = "2026-01-01T00:00:00Z"


def old_document(doc_id, path, applied_hash=HASH_A, **overrides):
    """旧配置の文書ごとのファイル（パス・要約・確定した事実が同居する）。"""
    document = {
        "doc_link_id": doc_id,
        "path": path,
        "title": "題",
        "purpose": "目的",
        "summary": ["概要"],
        "tasks": ["作業"],
        "keywords": ["キー"],
        "content_hash": "0" * 64,
        "applied_hash": applied_hash,
        "sections": [],
        "references": [],
        "last_check": None if applied_hash is None else {"result": "success"},
    }
    document.update(overrides)
    return document


def reference(target, **overrides):
    entry = {
        "source_section_id": None,
        "position": 0,
        "target_doc_id": target,
        "target_section_id": None,
        "recorded_path": "b.md",
        "kind": "document",
        "check": {"scope": "docs", "result": "match", "found_path": None},
    }
    entry.update(overrides)
    return entry


def reverse(target, source):
    return {
        "target_doc_id": target,
        "target_section_id": None,
        "source_doc_id": source,
        "source_section_id": None,
    }


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def write_old(self, documents, tocs):
        for document in documents:
            path = state_store.dlid_record_path(self.root, document["doc_link_id"])
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(state_store.serialize(document))
        for toc in tocs:
            path = (
                self.root
                / ".doc-link"
                / "tocs"
                / (state_store.encode_name(toc["toc_key"]) + ".json")
            )
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(state_store.serialize(toc))

    def old_toc(self, key, ids, version=1, reverse_references=()):
        return {
            "toc_key": key,
            "version": version,
            "target_spec": {"dirs": ["docs"]},
            "documents": list(ids),
            "reverse_references": list(reverse_references),
        }

    def standard_state(self):
        self.write_old(
            [
                old_document(
                    "A",
                    "docs/a.md",
                    sections=[
                        {
                            "section_id": "S1",
                            "heading": "見出し",
                            "position": 0,
                            "content_hash": "c" * 64,
                        }
                    ],
                    references=[reference("B")],
                ),
                old_document("B", "docs/b.md", applied_hash=HASH_B),
                old_document("N", "docs/n.md", applied_hash=None),
            ],
            [
                self.old_toc("one", ["A", "B"], reverse_references=[reverse("B", "A")]),
                self.old_toc("two", ["B"], version=3),
            ],
        )

    def snapshot(self):
        return {
            str(p.relative_to(self.root)): p.read_bytes()
            for p in sorted(self.root.rglob("*"))
            if p.is_file()
        }

    def run_main(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            code = migration.main([str(self.root), *args])
        return code, json.loads(out.getvalue())


class DryRunTest(Base):
    def test_reports_the_counts_and_writes_nothing(self):
        self.standard_state()
        before = self.snapshot()
        code, result = self.run_main()
        self.assertEqual(code, 0)
        self.assertEqual(
            (result["status"], result["documents"], result["tocs"]),
            ("dry_run", 3, 2),
        )
        self.assertEqual(self.snapshot(), before)

    def test_without_a_state_directory_there_is_nothing_to_migrate(self):
        code, result = self.run_main("--apply")
        self.assertEqual((code, result["status"]), (0, "nothing_to_migrate"))
        self.assertFalse((self.root / ".doc-link").exists())


class ApplyTest(Base):
    def test_the_new_layout_is_read_back_as_the_same_logical_toc(self):
        self.standard_state()
        code, result = self.run_main("--apply")
        self.assertEqual((code, result["status"]), (0, "migrated"))
        self.assertEqual(result["warnings"], [])
        toc = state_store.load_confirmed_toc(self.root, "one")
        self.assertEqual(
            toc["documents"],
            [
                {"doc_link_id": "A", "applied_hash": HASH_A},
                {"doc_link_id": "B", "applied_hash": HASH_B},
            ],
        )
        self.assertEqual([s["section_id"] for s in toc["sections"]], ["S1"])
        self.assertEqual(toc["references"][0]["source_doc_id"], "A")
        self.assertEqual(toc["reverse_references"], [reverse("B", "A")])
        self.assertEqual(
            toc["last_checks"],
            [
                {"doc_link_id": "A", "result": "success"},
                {"doc_link_id": "B", "result": "success"},
            ],
        )
        two = state_store.load_confirmed_toc(self.root, "two")
        self.assertEqual(two["version"], 3)
        self.assertEqual([d["doc_link_id"] for d in two["documents"]], ["B"])

    def test_the_files_are_split_by_owner(self):
        self.standard_state()
        self.run_main("--apply")
        record = state_store.load_dlid_record(self.root, "A")
        self.assertEqual(
            sorted(record),
            sorted(
                [
                    "doc_link_id",
                    "path",
                    "indexed_hash",
                    "sections",
                    "references",
                    "last_check",
                ]
            ),
        )
        self.assertEqual(
            (record["path"], record["indexed_hash"]), ("docs/a.md", HASH_A)
        )
        info = state_store.load_toc_document(self.root, "A")
        self.assertEqual(info["applied_hash"], HASH_A)
        self.assertEqual(info["title"], "題")
        self.assertNotIn("path", info)
        toc_file = json.loads(
            state_store.confirmed_toc_path(self.root, "one").read_text("utf-8")
        )
        self.assertEqual(
            sorted(toc_file), ["documents", "target_spec", "toc_key", "version"]
        )
        self.assertFalse((self.root / ".doc-link" / "tocs").exists())

    def test_a_document_in_no_toc_has_no_confirmed_facts(self):
        self.standard_state()
        self.run_main("--apply")
        record = state_store.load_dlid_record(self.root, "N")
        self.assertIsNone(record["indexed_hash"])
        self.assertEqual((record["sections"], record["references"]), ([], []))
        self.assertIsNone(record["last_check"])
        self.assertIsNone(state_store.load_toc_document(self.root, "N")["applied_hash"])

    def test_a_second_run_changes_nothing(self):
        self.standard_state()
        self.run_main("--apply")
        after_first = self.snapshot()
        code, result = self.run_main("--apply")
        self.assertEqual((code, result["status"]), (0, "nothing_to_migrate"))
        self.assertEqual(self.snapshot(), after_first)

    def test_legacy_fields_are_dropped(self):
        self.write_old(
            [
                old_document(
                    "A",
                    "docs/a.md",
                    references=[
                        reference(
                            "B",
                            recorded_content_hash="e" * 12,
                            check={
                                "scope": "docs",
                                "checked_at": TIME,
                                "result": "match",
                                "found_path": None,
                            },
                        )
                    ],
                    last_check={"checked_at": TIME, "result": "success"},
                ),
                old_document("B", "docs/b.md", applied_hash=HASH_B),
            ],
            [self.old_toc("one", ["A", "B"], reverse_references=[reverse("B", "A")])],
        )
        code, _ = self.run_main("--apply")
        self.assertEqual(code, 0)
        text = state_store.dlid_record_path(self.root, "A").read_text("utf-8")
        self.assertNotIn("checked_at", text)
        self.assertNotIn("recorded_content_hash", text)
        self.assertEqual(
            state_store.load_dlid_record(self.root, "A")["last_check"],
            {"result": "success"},
        )

    def test_a_document_without_confirmed_facts_in_the_old_summary_only_form(self):
        document = old_document("N", "docs/n.md", applied_hash=None)
        for name in ("applied_hash", "sections", "references", "last_check"):
            del document[name]
        self.write_old([document], [])
        code, _ = self.run_main("--apply")
        self.assertEqual(code, 0)
        self.assertIsNone(state_store.load_dlid_record(self.root, "N")["indexed_hash"])

    def test_a_stored_reverse_reference_that_differs_is_a_warning(self):
        self.write_old(
            [
                old_document("A", "docs/a.md", references=[reference("B")]),
                old_document("B", "docs/b.md", applied_hash=HASH_B),
            ],
            [self.old_toc("one", ["A", "B"], reverse_references=[])],
        )
        code, result = self.run_main("--apply")
        self.assertEqual((code, result["status"]), (0, "migrated"))
        self.assertEqual(len(result["warnings"]), 1)
        loaded = state_store.load_confirmed_toc(self.root, "one")
        self.assertEqual(loaded["reverse_references"], [reverse("B", "A")])


class InterruptedRunTest(Base):
    def test_running_again_after_a_stop_in_the_middle_converges(self):
        self.standard_state()
        real = state_store.write_if_changed
        calls = []

        def stop_at_the_fifth_write(root, skill, target, data):
            if skill == migration.SKILL and Path(root) == self.root:
                calls.append(target)
                if len(calls) == 5:
                    raise state_store.StateStoreError("write", "止まった", target)
            return real(root, skill, target, data)

        with patch.object(state_store, "write_if_changed", stop_at_the_fifth_write):
            with self.assertRaises(state_store.StateStoreError):
                migration.migrate(self.root, True)
        # 途中の状態: 旧配置の確定 ToC が残り、記録は新旧が混在する
        self.assertTrue((self.root / ".doc-link" / "tocs").is_dir())
        code, result = self.run_main("--apply")
        self.assertEqual((code, result["status"]), (0, "migrated"))
        self.assertFalse((self.root / ".doc-link" / "tocs").exists())
        toc = state_store.load_confirmed_toc(self.root, "one")
        self.assertEqual([d["doc_link_id"] for d in toc["documents"]], ["A", "B"])
        self.assertEqual([s["section_id"] for s in toc["sections"]], ["S1"])
        self.assertEqual(
            state_store.load_dlid_record(self.root, "A")["indexed_hash"], HASH_A
        )


class BlockedTest(Base):
    def assert_blocked_without_writing(self):
        before = self.snapshot()
        code, result = self.run_main("--apply")
        self.assertEqual(code, 1)
        self.assertEqual(result["status"], "blocked")
        self.assertTrue(result["problems"])
        self.assertEqual(self.snapshot(), before)
        return result

    def test_a_member_without_a_document_file_blocks(self):
        self.write_old(
            [old_document("A", "docs/a.md")], [self.old_toc("one", ["A", "X"])]
        )
        result = self.assert_blocked_without_writing()
        self.assertIn("X", result["problems"][0])

    def test_a_broken_json_blocks(self):
        self.standard_state()
        state_store.dlid_record_path(self.root, "B").write_bytes(b"{broken")
        self.assert_blocked_without_writing()

    def test_an_unknown_field_blocks(self):
        self.write_old([old_document("A", "docs/a.md", extra="x")], [])
        self.assert_blocked_without_writing()

    def test_a_member_without_confirmed_facts_blocks(self):
        self.write_old(
            [old_document("A", "docs/a.md", applied_hash=None)],
            [self.old_toc("one", ["A"])],
        )
        self.assert_blocked_without_writing()

    def test_a_file_name_that_does_not_match_the_id_blocks(self):
        self.write_old([old_document("A", "docs/a.md")], [])
        path = state_store.dlid_record_path(self.root, "A")
        path.rename(state_store.dlid_record_path(self.root, "B"))
        self.assert_blocked_without_writing()


if __name__ == "__main__":
    unittest.main()
