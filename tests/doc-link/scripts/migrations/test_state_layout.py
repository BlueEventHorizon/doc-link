"""移行ステップ `state-layout`（管理状態の配置の分離）の試験。"""

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS_DIR = Path(__file__).resolve().parents[4] / "plugins" / "doc-link" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from migrations import state_layout as migration  # noqa: E402

import state_store  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from project_support import ProjectTestCase  # noqa: E402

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


def old_spec(key, dirs=("docs",), exclude=()):
    """旧[確定 ToC]に保存されていた、完全な[Index 対象指定]。"""
    return {
        "mode": "targets",
        "key": key,
        "paths": [],
        "dirs": list(dirs),
        "exclude": list(exclude),
    }


def reverse(target, source):
    return {
        "target_doc_id": target,
        "target_section_id": None,
        "source_doc_id": source,
        "source_section_id": None,
    }


class Base(ProjectTestCase):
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
            "target_spec": old_spec(key),
            "documents": list(ids),
            "reverse_references": list(reverse_references),
        }

    def scope_path(self, key):
        return state_store.document_scope_path(self.root, key)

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

    def run_main(self, *args, project=None):
        """`--apply` を渡したときだけ書く。移行できないときは、（1, blocked の結果）を返す。"""
        try:
            return 0, migration.migrate(project or self.root, "--apply" in args)
        except migration.MigrationProblem as exc:
            return 1, {
                "status": "blocked",
                "documents": 0,
                "tocs": 0,
                "scopes": 0,
                "warnings": [],
                "problems": [str(exc)],
            }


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
        self.assertEqual(result["scopes"], 2)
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
        # [確定 ToC]は対象指定を持たない（対象範囲の唯一の定義は[文書スコープ]）
        self.assertEqual(sorted(toc_file), ["documents", "toc_key", "version"])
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


class ScopeTest(Base):
    """旧[確定 ToC]の対象指定から、記録の無いキーの[文書スコープ]を作る（AC-065）。"""

    def test_a_scope_is_created_from_the_old_target_spec(self):
        self.standard_state()
        code, result = self.run_main("--apply")
        self.assertEqual((code, result["scopes"]), (0, 2))
        self.assertEqual(
            state_store.load_document_scope(self.root, "one"),
            {"key": "one", "paths": [], "dirs": ["docs"], "exclude": []},
        )
        self.assertEqual(state_store.list_scope_keys(self.root), ["one", "two"])

    def test_the_converted_toc_is_checked_with_the_created_scope(self):
        self.standard_state()
        self.run_main("--apply")
        import scope_registry

        spec = scope_registry.recorded_spec(self.root, "one")
        self.assertEqual((spec.key, spec.dirs), ("one", ("docs",)))

    def test_an_existing_scope_is_never_overwritten(self):
        self.standard_state()
        existing = {"key": "one", "paths": ["docs/a.md"], "dirs": [], "exclude": []}
        state_store.save_document_scope(self.root, "test", existing)
        code, result = self.run_main("--apply")
        self.assertEqual((code, result["scopes"]), (0, 1))
        self.assertEqual(state_store.load_document_scope(self.root, "one"), existing)
        # 既にある記録と、旧 ToC の指定が違うことは、利用者へ知らせる
        self.assertEqual(len(result["warnings"]), 1)
        self.assertIn("one", result["warnings"][0])

    def test_an_existing_scope_with_the_same_content_is_silent(self):
        self.standard_state()
        state_store.save_document_scope(
            self.root,
            "test",
            {"key": "one", "paths": [], "dirs": ["docs"], "exclude": []},
        )
        code, result = self.run_main("--apply")
        self.assertEqual((code, result["warnings"]), (0, []))

    def test_an_uninterpretable_old_spec_is_a_warning_and_no_scope(self):
        self.write_old(
            [old_document("A", "docs/a.md")],
            [{**self.old_toc("one", ["A"]), "target_spec": {"dirs": ["docs"]}}],
        )
        code, result = self.run_main("--apply")
        self.assertEqual((code, result["status"], result["scopes"]), (0, "migrated", 0))
        self.assertFalse(self.scope_path("one").exists())
        self.assertEqual(len(result["warnings"]), 1)
        self.assertIn("one", result["warnings"][0])
        toc_file = json.loads(
            state_store.confirmed_toc_path(self.root, "one").read_text("utf-8")
        )
        self.assertNotIn("target_spec", toc_file)

    def test_a_spec_of_another_key_is_a_warning_and_no_scope(self):
        self.write_old(
            [old_document("A", "docs/a.md")],
            [{**self.old_toc("one", ["A"]), "target_spec": old_spec("other")}],
        )
        code, result = self.run_main("--apply")
        self.assertEqual((code, result["scopes"]), (0, 0))
        self.assertFalse(self.scope_path("one").exists())
        self.assertEqual(len(result["warnings"]), 1)

    def test_a_toc_file_of_the_interim_layout_loses_its_spec_and_gives_a_scope(self):
        # `toc/<キー>.json` が、まだ対象指定を持つ配置（`tocs/` は無い）
        self.standard_state()
        self.run_main("--apply")
        for key in ("one", "two"):
            path = state_store.confirmed_toc_path(self.root, key)
            toc_file = json.loads(path.read_text("utf-8"))
            path.write_bytes(
                state_store.serialize({**toc_file, "target_spec": old_spec(key)})
            )
            self.scope_path(key).unlink()
        code, result = self.run_main("--apply")
        self.assertEqual((code, result["status"], result["scopes"]), (0, "migrated", 2))
        toc_file = json.loads(
            state_store.confirmed_toc_path(self.root, "one").read_text("utf-8")
        )
        self.assertEqual(sorted(toc_file), ["documents", "toc_key", "version"])
        self.assertEqual(
            state_store.load_document_scope(self.root, "two")["dirs"], ["docs"]
        )
        self.assertEqual(self.run_main("--apply")[1]["status"], "nothing_to_migrate")

    def test_the_scope_is_written_before_the_toc_loses_its_spec(self):
        self.standard_state()
        order = []
        real = state_store.write_if_changed

        def record(root, skill, target, data):
            order.append(Path(target))
            return real(root, skill, target, data)

        with patch.object(state_store, "write_if_changed", record):
            migration.migrate(self.root, True)
        project_writes = [p for p in order if str(p).startswith(str(self.root))]
        first_scope = min(
            i for i, p in enumerate(project_writes) if "scopes" in p.parts
        )
        first_toc = min(
            i
            for i, p in enumerate(project_writes)
            if p.parent.name == "toc" and "documents" not in p.parts
        )
        self.assertLess(first_scope, first_toc)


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
        self.assertEqual(state_store.list_scope_keys(self.root), ["one", "two"])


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

    def test_a_toc_without_a_version_or_a_spec_blocks_with_a_message(self):
        for missing in ("version", "target_spec"):
            with self.subTest(missing=missing):
                toc = self.old_toc("one", ["A"])
                del toc[missing]
                self.write_old([old_document("A", "docs/a.md")], [toc])
                result = self.assert_blocked_without_writing()
                self.assertIn(missing, result["problems"][0])
                self.assertNotIn("Traceback", json.dumps(result))

    def test_a_document_that_is_not_an_object_blocks(self):
        self.standard_state()
        state_store.dlid_record_path(self.root, "B").write_bytes(b"[]")
        result = self.assert_blocked_without_writing()
        self.assertIn("オブジェクトでない", result["problems"][0])

    def test_a_toc_whose_members_are_not_ids_blocks(self):
        for documents in ("A", [1]):
            with self.subTest(documents=documents):
                toc = {**self.old_toc("one", ["A"]), "documents": documents}
                self.write_old([old_document("A", "docs/a.md")], [toc])
                result = self.assert_blocked_without_writing()
                self.assertIn("移行の対象外", result["problems"][0])

    def test_a_project_that_does_not_exist_blocks(self):
        code, result = self.run_main("--apply", project=self.root / "no-such-dir")
        self.assertEqual((code, result["status"]), (1, "blocked"))
        self.assertTrue(result["problems"])

    def test_a_file_name_that_does_not_match_the_id_blocks(self):
        self.write_old([old_document("A", "docs/a.md")], [])
        path = state_store.dlid_record_path(self.root, "A")
        path.rename(state_store.dlid_record_path(self.root, "B"))
        self.assert_blocked_without_writing()


class LeftoverTest(Base):
    """旧配置のディレクトリに残っているもの、既にある記録の扱い。"""

    def old_directory(self):
        return self.root / ".doc-link" / "tocs"

    def test_a_finder_file_does_not_keep_the_old_directory(self):
        self.standard_state()
        (self.old_directory() / ".DS_Store").write_bytes(b"x")
        code, result = self.run_main("--apply")
        self.assertEqual((code, result["warnings"]), (0, []))
        self.assertFalse(self.old_directory().exists())

    def test_another_file_is_kept_with_a_warning(self):
        self.standard_state()
        kept = self.old_directory() / "memo.txt"
        kept.write_text("memo", encoding="utf-8")
        code, result = self.run_main("--apply")
        self.assertEqual((code, result["status"]), (0, "migrated"))
        self.assertIn("移行の対象でないファイル", "".join(result["warnings"]))
        self.assertEqual(kept.read_text("utf-8"), "memo")

    def test_an_unreadable_scope_is_kept_with_a_warning(self):
        self.standard_state()
        path = self.scope_path("one")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"{broken")
        code, result = self.run_main("--apply")
        self.assertEqual((code, result["status"]), (0, "migrated"))
        self.assertIn("文書スコープを読めない", "".join(result["warnings"]))
        self.assertEqual(path.read_bytes(), b"{broken")


if __name__ == "__main__":
    unittest.main()
